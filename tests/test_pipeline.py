from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyotp
import time

from src.angel.angel_client import (
    AngelAPIError,
    AngelClient,
    ReadOnlyMarketDataAPI,
)
from src.angel.derivatives_data import (
    DerivativesDataError,
    _persist_rows,
    _parse_quote_timestamp,
    ensure_futures_availability_timestamps,
    ensure_options_availability_timestamp,
    validate_snapshot_timestamps,
)
from src.angel.derivatives_scheduler import DerivativesCollectionScheduler
from src.angel.historical_data import (
    HistoricalDataError,
    HistoricalDataFetcher,
    merge_historical_candles,
    remove_duplicate_candles,
    save_historical_dataset,
    trading_windows_complete,
)
from src.angel.instrument_master import InstrumentMaster, InstrumentMasterError
from src.angel.index_data import (
    ProspectiveIndexCandleCollector,
    ProspectiveIndexDataError,
    _collection_failure_result,
    load_prospective_index_candles,
)
from src.backtesting.backtest import backtest
from src.features.feature_builder import FeatureBuilder
from src.features.derivatives_features import (
    align_options_features,
    build_futures_features,
)
from src.features.market_structure import build_market_structure_features
from src.labeling.target_generator import CLASS_ORDER, DOWN, SIDEWAYS, UP, TargetGenerator
from src.preprocessing.dataset_builder import audit_missing_intervals, prepare_ml_dataset
from src.prediction.predict import predict_latest
from src.preprocessing.data_cleaner import DataCleaner, DataQualityError
from src.training.model_manager import ModelManager
from src.training.train import chronological_split
from src.training.evaluate import evaluate_numeric_predictions
from src.diagnostics.model_diagnostics import (
    feature_category,
    probability_diagnostics,
)
from src.experiments.controlled_experiments import (
    _OneVsRestCalibrator,
    _chronological_partitions,
    _labels_from_closes,
    _validation_baselines,
)
from src.experiments.derivatives_experiments import (
    _read_development_rows,
    _saved_source_quality,
)
from tests.test_trading_calendar import wide_synthetic_calendar

IST = ZoneInfo("Asia/Kolkata")


def sample_candles(rows: int = 120) -> pd.DataFrame:
    timestamps = pd.date_range(
        datetime(2025, 1, 2, 9, 15, tzinfo=IST), periods=rows, freq="5min"
    )
    close = pd.Series(100 + np.arange(rows) * 0.1, dtype=float)
    return pd.DataFrame(
        {
            "open": (close - 0.03).to_numpy(),
            "high": (close + 0.1).to_numpy(),
            "low": (close - 0.1).to_numpy(),
            "close": close.to_numpy(),
            "volume": np.arange(rows, dtype=float) + 100,
        },
        index=pd.DatetimeIndex(timestamps, name="timestamp"),
    )


class FakeClassifier:
    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return np.full(len(features), 2, dtype=int)

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        return np.tile(np.array([[0.1, 0.2, 0.7]]), (len(features), 1))


class DummyBundleModel:
    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return np.array([2])

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        return np.array([[0.1, 0.2, 0.7]])


class FakeCandleAPI:
    def __init__(self, rows: list[list[object]]) -> None:
        self.rows = rows
        self.params: dict[str, str] | None = None
        self.client = SimpleNamespace(getCandleData=self.get_candles)

    def request(self, operation: object, params: dict[str, str]) -> dict[str, object]:
        return operation(params)

    def get_candles(self, _: dict[str, str]) -> dict[str, object]:
        self.params = _
        return {"status": True, "data": self.rows}


class FakeAngelSDK:
    def __init__(self) -> None:
        self.login_args: tuple[str, str, str] | None = None
        self.terminated_client: str | None = None
        self.market_data_calls: list[tuple[object, ...]] = []

    def generateSession(self, client_code: str, pin: str, totp: str) -> dict[str, object]:
        self.login_args = (client_code, pin, totp)
        return {"status": True, "data": {"jwtToken": "test-jwt"}}

    def getfeedToken(self) -> str:
        return "test-feed"

    def getMarketData(self, *args: object) -> dict[str, object]:
        self.market_data_calls.append(args)
        return {"status": True, "data": {"fetched": [], "unfetched": []}}

    def terminateSession(self, client_code: str) -> None:
        self.terminated_client = client_code


class AngelClientTests(unittest.TestCase):
    @staticmethod
    def _client_for_fake_sdk(sdk: object, max_retries: int) -> AngelClient:
        client = AngelClient(max_retries=max_retries)
        client._client = sdk
        client._market_data_api = ReadOnlyMarketDataAPI(sdk)
        return client

    def test_retry_limit_is_bounded(self) -> None:
        with self.assertRaisesRegex(ValueError, "between 0 and 5"):
            AngelClient(max_retries=6)

    def test_login_generates_totp_and_closes_session(self) -> None:
        secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
        sdk = FakeAngelSDK()
        fake_settings = SimpleNamespace(
            api_key="test-api-key",
            client_code="test-client",
            pin="test-pin",
            totp_secret=secret,
        )
        with patch("src.angel.angel_client.settings", fake_settings):
            client = AngelClient(client_factory=lambda **_: sdk)
            client.login()
            self.assertIsInstance(client.client, ReadOnlyMarketDataAPI)
            self.assertIsNot(client.client, sdk)
            for name in ("placeOrder", "modifyOrder", "cancelOrder"):
                self.assertFalse(hasattr(client.client, name))
            result = client.request(
                client.client.getMarketData,
                "FULL",
                {"NSE": ["26000"]},
            )
            self.assertTrue(result["status"])
            self.assertEqual(len(sdk.market_data_calls), 1)
            self.assertIsNotNone(sdk.login_args)
            self.assertEqual(sdk.login_args[0:2], ("test-client", "test-pin"))
            self.assertTrue(pyotp.TOTP(secret).verify(sdk.login_args[2], valid_window=1))
            client.close()
        self.assertEqual(sdk.terminated_client, "test-client")

    def test_login_rejects_invalid_totp_seed_before_sdk_call(self) -> None:
        fake_settings = SimpleNamespace(
            api_key="test-api-key",
            client_code="test-client",
            pin="test-pin",
            totp_secret="invalid-seed",
        )
        factory_called = False

        def factory(**_: object) -> FakeAngelSDK:
            nonlocal factory_called
            factory_called = True
            return FakeAngelSDK()

        with patch("src.angel.angel_client.settings", fake_settings):
            with self.assertRaisesRegex(AngelAPIError, "Base32"):
                AngelClient(client_factory=factory).login()
        self.assertFalse(factory_called)

    def test_request_throttling_and_retryable_status(self) -> None:
        fake_settings = SimpleNamespace(
            api_key="test",
            client_code="test",
            pin="test",
            totp_secret="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
        )
        with patch("src.angel.angel_client.settings", fake_settings):
            client = AngelClient(
                client_factory=lambda **_: sdk,
                min_interval_seconds=1.0,
                max_retries=1,
            )
            attempts = {"count": 0}

            class RetryableReadOnlySDK(FakeAngelSDK):
                def getMarketData(self) -> dict[str, object]:
                    attempts["count"] += 1
                    if attempts["count"] == 1:
                        return {"status": False, "message": "temporary rate limit"}
                    return {"status": True, "data": []}

            sdk = RetryableReadOnlySDK()
            client.login()

            with patch("src.angel.angel_client.time.sleep") as sleep_mock:
                result = client.request(client.client.getMarketData)
            self.assertTrue(result["status"])
            self.assertEqual(attempts["count"], 2)
            self.assertTrue(sleep_mock.called)
            client.close()

    def test_candle_api_failure_has_safe_structured_diagnostics(self) -> None:
        import requests

        class TimeoutSDK:
            attempts = 0

            def getCandleData(self, params: dict[str, str]) -> None:
                del params
                self.attempts += 1
                raise requests.Timeout(
                    "api_key=local-test-secret Authorization: Bearer fake.jwt.token"
                )

        sdk = TimeoutSDK()
        client = self._client_for_fake_sdk(sdk, max_retries=1)
        params = {
            "exchange": "NSE",
            "symboltoken": "99926000",
            "interval": "FIVE_MINUTE",
            "fromdate": "2026-12-10 09:15",
            "todate": "2026-12-10 15:30",
            "headers": {"Authorization": "must-not-be-recorded"},
        }
        with (
            patch.dict(os.environ, {"ANGEL_API_KEY": "local-test-secret"}),
            patch("src.angel.angel_client.time.sleep"),
            self.assertLogs("src.angel.angel_client", level="WARNING") as captured,
        ):
            with self.assertRaises(AngelAPIError) as raised:
                client.request(client.client.getCandleData, params)

        diagnostic = raised.exception.diagnostic
        self.assertIsInstance(raised.exception.__cause__, requests.Timeout)
        self.assertEqual(sdk.attempts, 2)
        self.assertEqual(diagnostic["exception_type"], "Timeout")
        self.assertTrue(diagnostic["retryable"])
        self.assertEqual(diagnostic["retry_reason"], "transient_transport_exception")
        self.assertEqual(
            diagnostic["request_parameters"],
            {
                "exchange": "NSE",
                "symboltoken": "99926000",
                "interval": "FIVE_MINUTE",
                "fromdate": "2026-12-10 09:15",
                "todate": "2026-12-10 15:30",
            },
        )
        log_text = "\n".join(captured.output)
        self.assertIn("smartapi_request_failure", log_text)
        self.assertIn("request_parameters", log_text)
        for secret in (
            "local-test-secret",
            "fake.jwt.token",
            "must-not-be-recorded",
        ):
            self.assertNotIn(secret, log_text)
            self.assertNotIn(secret, json.dumps(diagnostic))

    def test_non_retryable_http_error_stops_without_retrying(self) -> None:
        import requests

        class ClientErrorSDK:
            attempts = 0

            def getCandleData(self, params: dict[str, str]) -> None:
                del params
                self.attempts += 1
                error = requests.HTTPError("bad request")
                error.response = SimpleNamespace(status_code=400)
                raise error

        sdk = ClientErrorSDK()
        client = self._client_for_fake_sdk(sdk, max_retries=3)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError) as raised:
                client.request(
                    client.client.getCandleData,
                    {
                        "exchange": "NSE",
                        "symboltoken": "99926000",
                        "interval": "FIVE_MINUTE",
                    },
                )
        self.assertEqual(sdk.attempts, 1)
        self.assertFalse(raised.exception.retryable)
        self.assertFalse(raised.exception.diagnostic["retryable"])
        self.assertEqual(
            raised.exception.diagnostic["retry_reason"],
            "non_retryable_http_status",
        )
        self.assertEqual(raised.exception.diagnostic["http_status"], 400)

    def test_provider_error_response_classification_is_conservative(self) -> None:
        class ErrorResponseSDK:
            def __init__(self, responses: list[dict[str, object]]) -> None:
                self.responses = responses
                self.attempts = 0

            def getCandleData(self, params: dict[str, str]) -> dict[str, object]:
                del params
                self.attempts += 1
                return self.responses.pop(0)

        retryable_sdk = ErrorResponseSDK(
            [
                {"status": False, "message": "temporary rate limit"},
                {"status": True, "data": []},
            ]
        )
        retryable_client = self._client_for_fake_sdk(retryable_sdk, max_retries=1)
        with patch("src.angel.angel_client.time.sleep"):
            result = retryable_client.request(
                retryable_client.client.getCandleData,
                {"exchange": "NSE", "symboltoken": "99926000"},
            )
        self.assertTrue(result["status"])
        self.assertEqual(retryable_sdk.attempts, 2)

        permanent_sdk = ErrorResponseSDK(
            [{"status": False, "message": "invalid token"}]
        )
        permanent_client = self._client_for_fake_sdk(permanent_sdk, max_retries=2)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError) as raised:
                permanent_client.request(
                    permanent_client.client.getCandleData,
                    {"exchange": "NSE", "symboltoken": "99926000"},
                )
        self.assertEqual(permanent_sdk.attempts, 1)
        self.assertEqual(
            raised.exception.diagnostic["retry_reason"],
            "authentication_or_validation_error",
        )
        self.assertFalse(raised.exception.retryable)

    def test_request_blocks_all_order_mutation_methods(self) -> None:
        called: list[str] = []

        class FakeOrderSDK:
            def getMarketData(self) -> None:
                called.append("getMarketData")

            def placeOrder(self) -> None:
                called.append("placeOrder")

            def modifyOrder(self) -> None:
                called.append("modifyOrder")

            def cancelOrder(self) -> None:
                called.append("cancelOrder")

        client = AngelClient(client_factory=lambda **_: FakeOrderSDK())
        sdk = FakeOrderSDK()
        api = ReadOnlyMarketDataAPI(sdk)
        with self.assertRaisesRegex(AngelAPIError, "read-only market-data"):
            client.request(sdk.getMarketData)
        for method_name in ("placeOrder", "modifyOrder", "cancelOrder"):
            with self.subTest(method=method_name):
                self.assertFalse(hasattr(api, method_name))
                with self.assertRaisesRegex(AngelAPIError, "read-only market-data"):
                    client.request(getattr(sdk, method_name))
        self.assertEqual(called, [])


class TargetTests(unittest.TestCase):
    def test_labels_use_next_close_and_leave_final_row_unlabeled(self) -> None:
        candles = pd.DataFrame({"close": [100.0, 101.0, 101.0, 99.0]})
        labels = TargetGenerator(sideways_threshold=0.001).build(candles)
        self.assertEqual(labels.iloc[0], UP)
        self.assertEqual(labels.iloc[1], SIDEWAYS)
        self.assertEqual(labels.iloc[2], DOWN)
        self.assertTrue(pd.isna(labels.iloc[-1]))

    def test_timestamp_column_alignment(self) -> None:
        timestamps = pd.date_range("2025-01-02", periods=3, freq="5min", tz=IST)
        candles = pd.DataFrame(
            {"timestamp": timestamps, "close": [1.0, 2.0, 1.0]}
        )
        self.assertEqual(TargetGenerator(0.0).build(candles).index[0], timestamps[0])

    def test_missing_or_overnight_next_interval_has_no_target(self) -> None:
        timestamps = pd.DatetimeIndex(
            [
                pd.Timestamp("2025-01-02 15:25", tz=IST),
                pd.Timestamp("2025-01-03 09:15", tz=IST),
                pd.Timestamp("2025-01-03 09:20", tz=IST),
            ]
        )
        candles = pd.DataFrame(
            {"close": [100.0, 102.0, 101.0]},
            index=timestamps,
        )
        labels = TargetGenerator(sideways_threshold=0.0).build(candles)
        self.assertTrue(pd.isna(labels.iloc[0]))
        self.assertEqual(labels.iloc[1], DOWN)
        self.assertTrue(pd.isna(labels.iloc[2]))

    def test_numeric_target_mapping_is_stable(self) -> None:
        candles = pd.DataFrame({"close": [100.0, 99.0, 99.1, 100.0]})
        labels = TargetGenerator(sideways_threshold=0.002).build_numeric(candles)
        self.assertEqual(labels.iloc[0], 0)
        self.assertEqual(labels.iloc[1], 1)
        self.assertEqual(labels.iloc[2], 2)


class FeatureTests(unittest.TestCase):
    def test_expected_indicators_and_causal_features(self) -> None:
        candles = sample_candles()
        builder = FeatureBuilder()
        baseline = builder.build(candles, drop_warmup=False)
        changed_future = candles.copy()
        changed_future.iloc[-1, changed_future.columns.get_loc("close")] *= 5
        changed = builder.build(changed_future, drop_warmup=False)
        self.assertTrue({"ema_5", "ema_9", "ema_20", "ema_50", "rsi_7", "rsi_14", "macd", "atr_14", "adx_14"}.issubset(baseline.columns))
        pd.testing.assert_series_equal(
            baseline.iloc[-2], changed.iloc[-2], check_names=False
        )
        self.assertFalse(baseline.empty)

    def test_indicator_values_and_market_structure_events(self) -> None:
        candles = sample_candles(80)
        features = FeatureBuilder().build(candles, drop_warmup=False)
        self.assertAlmostEqual(float(features["rsi_14"].iloc[-1]), 100.0)
        self.assertTrue(0 <= float(features["adx_14"].iloc[-1]) <= 100)
        self.assertTrue(np.isfinite(features["macd"].iloc[-1]))
        self.assertTrue(np.isfinite(features["atr_14"].iloc[-1]))
        flat = candles.copy()
        flat["close"] = 100.0
        self.assertAlmostEqual(
            float(FeatureBuilder().build(flat, drop_warmup=False)["rsi_14"].iloc[-1]),
            50.0,
        )

        closes = [10, 11, 12, 11, 10, 9, 10.8, 10.5]
        structure = pd.DataFrame(
            {
                "open": closes,
                "high": [10.5, 11.5, 12.5, 11.6, 11.0, 10.5, 11.5, 12.0],
                "low": [9.5, 10.5, 11.5, 10.5, 9.5, 8.5, 10.7, 8.0],
                "close": closes,
                "volume": [1] * len(closes),
            },
            index=pd.date_range("2025-01-02 09:15", periods=len(closes), freq="5min", tz=IST),
        )
        events = build_market_structure_features(structure, structure_window=2)
        self.assertEqual(events["bullish_bos"].iloc[2], 1)
        self.assertEqual(events["bearish_choch"].iloc[4], 1)
        self.assertEqual(events["liquidity_sweep_high"].iloc[6], 1)
        self.assertEqual(events["liquidity_sweep_low"].iloc[7], 1)

    def test_zero_index_volume_does_not_remove_all_features(self) -> None:
        candles = sample_candles(80)
        candles["volume"] = 0.0
        features = FeatureBuilder().build(candles)
        self.assertFalse(features.empty)
        self.assertNotIn("volume", features.columns)
        self.assertNotIn("volume_ratio_20", features.columns)

    def test_features_exclude_target_and_volume(self) -> None:
        candles = sample_candles(100)
        features = FeatureBuilder().build(candles)
        self.assertNotIn("target", features.columns)
        self.assertFalse(any("volume" in column.lower() for column in features.columns))
        self.assertFalse(any("vwap" in column.lower() for column in features.columns))


class DataValidationTests(unittest.TestCase):
    def test_cleaner_rejects_out_of_order_and_bad_ohlc(self) -> None:
        candles = sample_candles(4)
        shuffled = candles.iloc[[1, 0, 2, 3]]
        with self.assertRaises(DataQualityError):
            DataCleaner().clean(shuffled)
        invalid = candles.copy()
        invalid.iloc[0, invalid.columns.get_loc("high")] = 1
        with self.assertRaises(DataQualityError):
            DataCleaner().clean(invalid)

    def test_cleaner_rejects_missing_ohlcv_and_duplicate_timestamps(self) -> None:
        candles = sample_candles(4)
        with self.assertRaises(ValueError):
            DataCleaner().clean(candles.drop(columns=["volume"]))
        missing_ohlc = candles.copy()
        missing_ohlc.iloc[0, missing_ohlc.columns.get_loc("open")] = np.nan
        with self.assertRaises(DataQualityError):
            DataCleaner().clean(missing_ohlc)
        missing_volume = candles.copy()
        missing_volume.iloc[1, missing_volume.columns.get_loc("volume")] = np.nan
        with self.assertRaises(DataQualityError):
            DataCleaner().clean(missing_volume)
        duplicate = pd.concat([candles, candles.iloc[[0]]]).sort_index()
        with self.assertRaises(DataQualityError):
            DataCleaner().clean(duplicate)

    def test_coverage_reports_missing_weekday_sessions(self) -> None:
        candles = sample_candles(2)
        candles.index = pd.DatetimeIndex(
            [
                datetime(2025, 1, 1, 9, 15, tzinfo=IST),
                datetime(2025, 1, 3, 9, 15, tzinfo=IST),
            ],
            name="timestamp",
        )
        with patch.dict(os.environ, {"NSE_HOLIDAYS": ""}):
            report = DataCleaner().validate_coverage(candles)
        self.assertIn(date(2025, 1, 2), report.missing_weekday_sessions)

    def test_api_windows_are_non_overlapping_and_bounded(self) -> None:
        windows = HistoricalDataFetcher._date_windows(
            date(2025, 1, 1), date(2025, 1, 17), 7
        )
        self.assertEqual(windows, [
            (date(2025, 1, 1), date(2025, 1, 7)),
            (date(2025, 1, 8), date(2025, 1, 14)),
            (date(2025, 1, 15), date(2025, 1, 17)),
        ])
        with self.assertRaisesRegex(ValueError, "may not exceed"):
            HistoricalDataFetcher._date_windows(
                date(2025, 1, 1), date(2025, 1, 31), 8
            )

    def test_historical_parser_converts_timestamp_and_rejects_bad_rows(self) -> None:
        row = ["2025-01-02T03:45:00Z", 100, 102, 99, 101, 1000]
        api = FakeCandleAPI([row])
        fetcher = HistoricalDataFetcher(api)
        candles = fetcher.fetch("12345", date(2025, 1, 2), date(2025, 1, 2))
        self.assertEqual(str(candles["timestamp"].dt.tz), "Asia/Kolkata")
        self.assertEqual(candles["timestamp"].iloc[0].hour, 9)
        self.assertEqual(api.params["interval"], "FIVE_MINUTE")
        self.assertEqual(api.params["symboltoken"], "12345")
        self.assertEqual(api.params["fromdate"], "2025-01-02 09:15")
        malformed = HistoricalDataFetcher(FakeCandleAPI([row + ["extra"]]))
        with self.assertRaises(HistoricalDataError):
            malformed.fetch("12345", date(2025, 1, 2), date(2025, 1, 2))

    def test_instrument_lookup_filters_current_master_record(self) -> None:
        with TemporaryDirectory() as directory:
            cache = Path(directory) / "master.json"
            cache.write_text(
                '[{"token":"26000","symbol":"NIFTY","name":"NIFTY",'
                '"exch_seg":"NSE","instrumenttype":"AMXIDX"},'
                '{"token":"26001","symbol":"NIFTY26FUT","name":"NIFTY",'
                '"exch_seg":"NFO","instrumenttype":"FUTIDX"}]',
                encoding="utf-8",
            )
            fake_settings = SimpleNamespace(exchange="NSE", index_name="NIFTY")
            with patch("src.angel.instrument_master.settings", fake_settings):
                result = InstrumentMaster(cache).resolve_nifty_index()
        self.assertEqual(result["exchange"], "NSE")
        self.assertEqual(result["instrument_type"], "AMXIDX")
        self.assertEqual(result["token"], "26000")

    def test_duplicate_removal_and_conflict_rejection(self) -> None:
        candles = sample_candles(4)
        merged, duplicate_count = remove_duplicate_candles(
            pd.concat([candles, candles.iloc[[0]]])
        )
        self.assertEqual(len(merged), 4)
        self.assertEqual(duplicate_count, 1)

        conflict = candles.copy()
        conflict.iloc[0, conflict.columns.get_loc("close")] += 10
        with self.assertRaises(DataQualityError):
            remove_duplicate_candles(pd.concat([candles, conflict.iloc[[0]]]))

    def test_csv_merge_and_backup(self) -> None:
        existing = sample_candles(4)
        downloaded = sample_candles(4)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nifty_5min.csv"
            existing.to_csv(path, index_label="timestamp")
            report = save_historical_dataset(path, downloaded)
            self.assertTrue(path.exists())
            self.assertIsNotNone(report["backup_path"])
            backup = Path(report["backup_path"])
            self.assertTrue(backup.exists())
            saved = pd.read_csv(path, parse_dates=["timestamp"])
            self.assertEqual(len(saved), 4)
            self.assertEqual(saved["timestamp"].nunique(), 4)

    def test_resume_skips_complete_window_and_missing_window_is_not_skipped(self) -> None:
        complete = sample_candles(75)
        start = date(2025, 1, 2)
        end = date(2025, 1, 2)
        complete_windows, incomplete_windows = trading_windows_complete(
            complete, start, end
        )
        self.assertEqual(len(complete_windows), 1)
        self.assertEqual(incomplete_windows, [])

        partial = complete.iloc[:10]
        complete_windows, incomplete_windows = trading_windows_complete(
            partial, start, end
        )
        self.assertEqual(complete_windows, [])
        self.assertEqual(len(incomplete_windows), 1)


class ProspectiveIndexCollectionTests(unittest.TestCase):
    class FakeMaster:
        def resolve_nifty_index(self) -> dict[str, str]:
            return {
                "token": "26000",
                "symbol": "NIFTY",
                "exchange": "NSE",
                "instrument_type": "AMXIDX",
            }

    class FakeFetcher:
        def __init__(
            self,
            frame: pd.DataFrame | None = None,
            error: Exception | None = None,
        ) -> None:
            self.frame = frame if frame is not None else pd.DataFrame()
            self.error = error
            self.calls: list[tuple[object, ...]] = []

        def fetch(self, *args: object, **kwargs: object) -> pd.DataFrame:
            self.calls.append((*args, kwargs))
            if self.error is not None:
                raise self.error
            return self.frame.copy()

    @staticmethod
    def _frame(timestamps: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "timestamp": [pd.Timestamp(value, tz=IST) for value in timestamps],
                "open": [26000.0] * len(timestamps),
                "high": [26010.0] * len(timestamps),
                "low": [25990.0] * len(timestamps),
                "close": [26005.0] * len(timestamps),
                "volume": [0.0] * len(timestamps),
            }
        )

    @staticmethod
    def _collector(
        directory: str,
        frame: pd.DataFrame | None = None,
        *,
        fetcher: object | None = None,
        clock: object | None = None,
    ) -> ProspectiveIndexCandleCollector:
        return ProspectiveIndexCandleCollector(
            client=object(),
            master=ProspectiveIndexCollectionTests.FakeMaster(),
            fetcher=fetcher
            or ProspectiveIndexCollectionTests.FakeFetcher(frame),
            storage_path=Path(directory) / "index" / "nifty_5min_prospective.csv",
            quality_path=Path(directory) / "reports" / "quality.json",
            clock=clock
            or (lambda: datetime(2025, 1, 2, 9, 20, 1, tzinfo=IST)),
        )

    def test_api_failure_quality_result_preserves_safe_diagnostic(self) -> None:
        diagnostic = {
            "operation": "getCandleData",
            "exception_type": "Timeout",
            "diagnostic_message": "request timed out",
            "request_parameters": {"exchange": "NSE"},
            "traceback": "Traceback (most recent call last): ...",
        }
        error = AngelAPIError(
            "SmartAPI request failed after retries.",
            diagnostic=diagnostic,
        )
        result = _collection_failure_result(
            error,
            "fetch_index_candles",
            pd.Timestamp("2026-12-10 09:34:30", tz=IST),
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failure_stage"], "fetch_index_candles")
        self.assertEqual(result["error_type"], "AngelAPIError")
        self.assertEqual(result["api_diagnostic"], diagnostic)
        self.assertEqual(
            result["recorded_at"],
            "2026-12-10T09:34:30+05:30",
        )

    def test_completed_candle_is_persisted_with_actual_availability(self) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(["2025-01-02 09:15:00"]),
            )
            result = collector.collect()
            saved = pd.read_csv(collector.storage_path)
        self.assertEqual(result["rows_saved"], 1)
        available = pd.Timestamp(saved["data_available_at"].iloc[0])
        completed = pd.Timestamp(saved["timestamp"].iloc[0]) + pd.Timedelta(
            minutes=5
        )
        self.assertGreaterEqual(available, completed)
        self.assertEqual(
            saved["data_available_at"].iloc[0],
            saved["retrieved_at"].iloc[0],
        )

    def test_forming_candle_is_rejected_without_persistence(self) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(
                    ["2025-01-02 09:15:00", "2025-01-02 09:20:00"]
                ),
            )
            result = collector.collect()
            saved = pd.read_csv(collector.storage_path)
        self.assertEqual(result["completed_candles_received"], 1)
        self.assertEqual(result["incomplete_candles_rejected"], 1)
        self.assertEqual(len(saved), 1)
        self.assertEqual(
            pd.Timestamp(saved["timestamp"].iloc[0]),
            pd.Timestamp("2025-01-02 09:15:00", tz=IST),
        )

    def test_incoming_duplicate_timestamps_are_rejected(self) -> None:
        frame = self._frame(
            ["2025-01-02 09:15:00", "2025-01-02 09:15:00"]
        )
        with TemporaryDirectory() as directory:
            collector = self._collector(directory, frame)
            with self.assertRaisesRegex(
                ProspectiveIndexDataError, "duplicate timestamps"
            ):
                collector.collect()
            self.assertFalse(collector.storage_path.exists())
            quality = json.loads(collector.quality_path.read_text(encoding="utf-8"))
        self.assertEqual(
            quality["latest_collection"]["failure_stage"],
            "validate_index_candles",
        )

    def test_repeated_collection_is_idempotent_and_preserves_first_availability(
        self,
    ) -> None:
        times = iter(
            [
                datetime(2025, 1, 2, 9, 20, 1, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 2, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 2, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 3, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 4, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 4, tzinfo=IST),
            ]
        )
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(["2025-01-02 09:15:00"]),
                clock=lambda: next(times),
            )
            first = collector.collect()
            first_availability = pd.read_csv(collector.storage_path)[
                "data_available_at"
            ].iloc[0]
            second = collector.collect()
            saved = pd.read_csv(collector.storage_path)
        self.assertEqual(first["rows_saved"], 1)
        self.assertEqual(second["rows_saved"], 0)
        # The checkpoint already holds the latest closed candle, so no request is made.
        self.assertEqual(second["request_mode"], "skipped_checkpoint_current")
        self.assertEqual(second["overlaps"], 0)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved["data_available_at"].iloc[0], first_availability)

    def test_missing_candle_is_reported_not_fabricated(self) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(
                    ["2025-01-02 09:15:00", "2025-01-02 09:25:00"]
                ),
                clock=lambda: datetime(2025, 1, 2, 9, 30, 1, tzinfo=IST),
            )
            result = collector.collect()
            saved = pd.read_csv(collector.storage_path)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing_interval_count"], 1)
        self.assertIn("2025-01-02T09:20:00+05:30", result["missing_intervals"])
        self.assertEqual(len(saved), 2)
        self.assertNotIn("2025-01-02T09:20:00+05:30", saved["timestamp"].tolist())

    def test_missing_trailing_candles_are_reported(self) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(["2025-01-02 09:15:00"]),
                clock=lambda: datetime(2025, 1, 2, 9, 30, 1, tzinfo=IST),
            )
            result = collector.collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing_interval_count"], 2)
        self.assertEqual(
            result["missing_intervals"],
            [
                "2025-01-02T09:20:00+05:30",
                "2025-01-02T09:25:00+05:30",
            ],
        )

    def test_empty_response_reports_expected_intervals_without_writing_candles(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                pd.DataFrame(
                    columns=[
                        "timestamp",
                        "open",
                        "high",
                        "low",
                        "close",
                        "volume",
                    ]
                ),
                clock=lambda: datetime(2025, 1, 2, 9, 30, 1, tzinfo=IST),
            )
            result = collector.collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["rows_saved"], 0)
        self.assertEqual(result["missing_interval_count"], 3)
        self.assertFalse(collector.storage_path.exists())

    def test_historical_csv_without_availability_is_left_unchanged(self) -> None:
        with TemporaryDirectory() as directory:
            historical = Path(directory) / "nifty_5min.csv"
            historical.write_text(
                "timestamp,open,high,low,close,volume\n"
                "2024-12-09T09:15:00+05:30,1,2,0,1,0\n",
                encoding="utf-8",
            )
            original = historical.read_bytes()
            collector = self._collector(
                directory,
                self._frame(["2025-01-02 09:15:00"]),
            )
            collector.collect()
            self.assertEqual(historical.read_bytes(), original)
            self.assertNotIn("data_available_at", historical.read_text(encoding="utf-8"))
            self.assertTrue(collector.storage_path.exists())

    def test_prospective_index_records_align_with_available_futures(self) -> None:
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(
                    ["2025-01-02 09:15:00", "2025-01-02 09:20:00"]
                ),
                clock=lambda: datetime(2025, 1, 2, 9, 25, 1, tzinfo=IST),
            )
            collector.collect()
            index_candles = load_prospective_index_candles(collector.storage_path)
        futures = pd.DataFrame(
            {
                "timestamp": [pd.Timestamp("2025-01-02 09:15", tz=IST)],
                "open": [26000.0],
                "high": [26010.0],
                "low": [25990.0],
                "close": [26005.0],
                "volume": [100.0],
                "contract_token": ["token-1"],
                "data_available_at": [
                    pd.Timestamp("2025-01-02 09:20:01", tz=IST)
                ],
            }
        )
        aligned = build_futures_features(index_candles, futures)
        self.assertTrue(
            np.isfinite(
                aligned.loc[
                    pd.Timestamp("2025-01-02 09:20", tz=IST),
                    "futures_range_pct",
                ]
            )
        )

    def test_invalid_completed_ohlc_is_rejected(self) -> None:
        frame = self._frame(["2025-01-02 09:15:00"])
        frame.loc[0, "low"] = 26006.0
        with TemporaryDirectory() as directory:
            collector = self._collector(directory, frame)
            with self.assertRaisesRegex(
                ProspectiveIndexDataError, "invalid OHLC"
            ):
                collector.collect()
            self.assertFalse(collector.storage_path.exists())

    def test_retrieval_cannot_precede_request_time(self) -> None:
        times = iter(
            [
                datetime(2025, 1, 2, 9, 20, 2, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 1, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 3, tzinfo=IST),
                datetime(2025, 1, 2, 9, 20, 4, tzinfo=IST),
            ]
        )
        with TemporaryDirectory() as directory:
            collector = self._collector(
                directory,
                self._frame(["2025-01-02 09:15:00"]),
                clock=lambda: next(times),
            )
            with self.assertRaisesRegex(
                ProspectiveIndexDataError, "precedes the collection request"
            ):
                collector.collect()
            self.assertFalse(collector.storage_path.exists())

    def test_smartapi_request_retries_using_existing_client_policy(self) -> None:
        class RetryCandleSDK(FakeAngelSDK):
            def __init__(self) -> None:
                super().__init__()
                self.candle_attempts = 0

            def getCandleData(self, params: dict[str, str]) -> dict[str, object]:
                del params
                self.candle_attempts += 1
                if self.candle_attempts == 1:
                    return {"status": False, "message": "temporary rate limit"}
                return {
                    "status": True,
                    "data": [
                        [
                            "2025-01-02T03:45:00Z",
                            26000,
                            26010,
                            25990,
                            26005,
                            0,
                        ]
                    ],
                }

        fake_settings = SimpleNamespace(
            api_key="offline-key",
            client_code="offline-client",
            pin="offline-pin",
            totp_secret="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
        )
        sdk = RetryCandleSDK()
        with TemporaryDirectory() as directory:
            with (
                patch("src.angel.angel_client.settings", fake_settings),
                patch("src.angel.angel_client.time.sleep"),
            ):
                client = AngelClient(
                    client_factory=lambda **_: sdk,
                    min_interval_seconds=1.0,
                    max_retries=1,
                )
                client.login()
                try:
                    collector = ProspectiveIndexCandleCollector(
                        client,
                        master=self.FakeMaster(),
                        storage_path=Path(directory) / "index.csv",
                        quality_path=Path(directory) / "quality.json",
                        clock=lambda: datetime(
                            2025, 1, 2, 9, 20, 1, tzinfo=IST
                        ),
                    )
                    result = collector.collect()
                finally:
                    client.close()
        self.assertEqual(sdk.candle_attempts, 2)
        self.assertEqual(result["rows_saved"], 1)

    def test_api_failure_is_recorded_and_not_retried_outside_client(self) -> None:
        fetcher = self.FakeFetcher(error=HistoricalDataError("offline failure"))
        with TemporaryDirectory() as directory:
            collector = self._collector(directory, fetcher=fetcher)
            with self.assertRaisesRegex(HistoricalDataError, "offline failure"):
                collector.collect()
            quality = json.loads(collector.quality_path.read_text(encoding="utf-8"))
        self.assertEqual(len(fetcher.calls), 1)
        self.assertEqual(quality["latest_collection"]["status"], "failed")
        self.assertEqual(
            quality["latest_collection"]["failure_stage"],
            "fetch_index_candles",
        )
        self.assertEqual(
            quality["latest_collection"]["error_type"],
            "HistoricalDataError",
        )


class TrainingTests(unittest.TestCase):
    def test_chronological_split_is_ordered_and_purged(self) -> None:
        timestamps = pd.date_range(
            "2025-01-02 09:15", periods=300, freq="5min", tz=IST
        )
        rows = {
            f"feature_{index}": np.arange(300, dtype=float) + index
            for index in range(75)
        }
        rows["target"] = np.arange(300) % 3
        dataset = pd.DataFrame(rows, index=timestamps)
        train, validation, test, split_info = chronological_split(dataset)
        self.assertTrue(train.index.is_monotonic_increasing)
        self.assertTrue(validation.index.is_monotonic_increasing)
        self.assertTrue(test.index.is_monotonic_increasing)
        self.assertLess(train.index.max(), validation.index.min())
        self.assertLess(validation.index.max(), test.index.min())
        self.assertGreater(split_info["purged_samples"], 0)
        self.assertEqual(
            len(train) + len(validation) + len(test) + split_info["purged_samples"],
            300,
        )

    def test_numeric_metrics_and_class_mapping(self) -> None:
        y_true = np.array([0, 1, 2, 0, 1, 2])
        y_pred = np.array([0, 2, 2, 0, 1, 1])
        probabilities = np.full((6, 3), 1 / 3)
        metrics = evaluate_numeric_predictions(y_true, y_pred, probabilities)
        self.assertEqual(metrics["class_labels"], [0, 1, 2])
        self.assertEqual(len(metrics["confusion_matrix"]), 3)
        self.assertIn("macro_f1", metrics)

    def test_model_bundle_round_trip_and_probability_schema(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nifty.joblib"
            manager = ModelManager(path)
            manager.save(DummyBundleModel(), ["feature_a", "feature_b"], [0, 1, 2])
            bundle = manager.load()
            self.assertEqual(bundle["classes"], [0, 1, 2])
            self.assertEqual(bundle["feature_names"], ["feature_a", "feature_b"])

    def test_numeric_prediction_probability_mapping(self) -> None:
        candles = sample_candles(60)
        features = FeatureBuilder().build(candles)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nifty.joblib"
            manager = ModelManager(path)
            manager.save(
                DummyBundleModel(),
                list(features.columns),
                [0, 1, 2],
            )
            result = predict_latest(
                candles,
                path,
                current_time=candles.index[-1] + pd.Timedelta(minutes=5),
            )
            self.assertEqual(result["prediction"], UP)
            self.assertEqual(set(result["probabilities"]), {"DOWN", "SIDEWAYS", "UP"})
            self.assertAlmostEqual(result["probabilities_sum"], 1.0)

    def test_feature_category_and_probability_buckets(self) -> None:
        self.assertEqual(feature_category("rsi_14"), "technical_indicators")
        self.assertEqual(feature_category("rolling_support_12"), "market_structure")
        self.assertEqual(feature_category("candle_body"), "price_action")
        y_true = np.array([0, 1, 2, 1])
        probabilities = np.array(
            [
                [0.70, 0.20, 0.10],
                [0.20, 0.60, 0.20],
                [0.10, 0.30, 0.60],
                [0.25, 0.50, 0.25],
            ]
        )
        diagnostics = probability_diagnostics(y_true, probabilities)
        self.assertGreater(diagnostics["confidence_distribution"]["mean"], 0.5)
        self.assertTrue(diagnostics["confidence_buckets"])


class ControlledExperimentTests(unittest.TestCase):
    def test_experiment_labels_observe_only_exact_next_five_minute_close(self) -> None:
        timestamps = pd.DatetimeIndex(
            [
                pd.Timestamp("2025-01-02 09:15", tz=IST),
                pd.Timestamp("2025-01-02 09:20", tz=IST),
                pd.Timestamp("2025-01-02 09:30", tz=IST),
            ]
        )
        candles = pd.DataFrame(
            {"close": [100.0, 100.1, 100.0]},
            index=timestamps,
        )
        labels = _labels_from_closes(candles, 0.0002)
        self.assertEqual(int(labels.iloc[0]), 2)
        self.assertTrue(pd.isna(labels.iloc[1]))
        self.assertTrue(pd.isna(labels.iloc[2]))

    def test_experiment_partitions_are_chronological_and_purged(self) -> None:
        timestamps = pd.date_range(
            "2025-01-02 09:15", periods=1000, freq="5min", tz=IST
        )
        dataset = pd.DataFrame(
            {"timestamp": timestamps, "target": np.arange(1000) % 3}
        )
        train, validation, test_start = _chronological_partitions(dataset)
        self.assertLess(train["timestamp"].max(), validation["timestamp"].min())
        self.assertEqual(len(train), int(1000 * 0.70) - 1)
        self.assertEqual(len(validation), int(1000 * 0.85) - int(1000 * 0.70) - 2)
        self.assertGreater(dataset["timestamp"].iloc[test_start], validation["timestamp"].max())

    def test_sigmoid_calibration_preserves_probability_rows(self) -> None:
        probabilities = np.tile(
            np.array([[0.55, 0.30, 0.15], [0.20, 0.35, 0.45]]), (30, 1)
        )
        labels = np.tile(np.array([0, 1, 2]), 20)
        calibrator = _OneVsRestCalibrator("sigmoid").fit(probabilities, labels)
        calibrated = calibrator.predict_proba(probabilities)
        self.assertEqual(calibrated.shape, probabilities.shape)
        np.testing.assert_allclose(calibrated.sum(axis=1), 1.0, atol=1e-12)
        self.assertTrue(np.isfinite(calibrated).all())

    def test_validation_baselines_use_training_majority_and_current_prior_return(self) -> None:
        train = pd.DataFrame({"target": [0, 0, 1, 2]})
        validation = pd.DataFrame(
            {
                "target": [2, 0, 1],
                "previous_candle_return": [0.001, -0.001, 0.0],
            }
        )
        baselines = _validation_baselines(train, validation, 0.0002)
        self.assertEqual(
            baselines["majority_class"]["confusion_matrix"],
            [[1, 0, 0], [1, 0, 0], [1, 0, 0]],
        )
        self.assertEqual(
            baselines["previous_candle_direction"]["confusion_matrix"],
            [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        )


class PredictionAndBacktestTests(unittest.TestCase):
    def _save_model(self, path: Path, candles: pd.DataFrame) -> list[str]:
        feature_names = list(FeatureBuilder().build(candles).columns)
        ModelManager(path).save(FakeClassifier(), feature_names, list(CLASS_ORDER))
        return feature_names

    def test_prediction_schema_mapping_probabilities_and_freshness(self) -> None:
        candles = sample_candles(60)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test-model.joblib"
            feature_names = self._save_model(path, candles)
            current_time = candles.index[-1] + pd.Timedelta(minutes=5)
            result = predict_latest(candles, path, current_time=current_time)
            self.assertEqual(result["prediction"], UP)
            self.assertEqual(list(result["probabilities"]), list(CLASS_ORDER))
            self.assertAlmostEqual(result["probabilities"][UP], 0.7)
            self.assertEqual(feature_names, ModelManager(path).load()["feature_names"])
            with self.assertRaisesRegex(ValueError, "not yet complete"):
                predict_latest(
                    candles,
                    path,
                    current_time=candles.index[-1] + pd.Timedelta(minutes=2),
                )
            with self.assertRaisesRegex(ValueError, "stale"):
                predict_latest(
                    candles, path, current_time=current_time + pd.Timedelta(hours=1)
                )
            ModelManager(path).save(
                FakeClassifier(), feature_names + ["missing_feature"], list(CLASS_ORDER)
            )
            with self.assertRaisesRegex(ValueError, "missing"):
                predict_latest(candles, path, current_time=current_time)

    def test_backtest_delays_signal_to_next_candle_and_applies_costs(self) -> None:
        candles = sample_candles(120)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test-model.joblib"
            self._save_model(path, candles)
            results, summary = backtest(candles, path, fee_bps=5)
        self.assertFalse(results.empty)
        self.assertTrue(results["prediction"].eq(UP).all())
        first = results.iloc[0]
        self.assertLess(pd.Timestamp(first["signal_timestamp"]), results.index[0])
        self.assertAlmostEqual(
            first["net_return"],
            first["gross_return"] - 5 / 10_000,
        )
        expected_drawdown = (results["equity"] / results["equity"].cummax() - 1).min()
        self.assertAlmostEqual(summary["max_drawdown"], expected_drawdown)


class DerivativesFeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        calendar_patch = patch(
            "src.angel.derivatives_data.resolve_calendar",
            return_value=wide_synthetic_calendar(datetime.now(IST).date()),
        )
        calendar_patch.start()
        self.addCleanup(calendar_patch.stop)
        self.timestamps = pd.date_range(
            "2025-01-02 09:15",
            periods=2,
            freq="5min",
            tz=IST,
            name="timestamp",
        )
        self.candles = pd.DataFrame(
            {"close": [26000.0, 26010.0]},
            index=self.timestamps,
        )

    @staticmethod
    def _timestamp_validation_fixture() -> tuple[
        pd.DataFrame, dict[str, pd.Timestamp], pd.Timestamp, pd.Timestamp
    ]:
        capture_started = pd.Timestamp("2025-01-02T09:29:45+05:30")
        capture_completed = pd.Timestamp("2025-01-02T09:30:00+05:30")
        frame = pd.DataFrame(
            {
                "option_type": ["CE", "PE"],
                "source_timestamp": [
                    pd.Timestamp("2025-01-02T09:29:30+05:30"),
                    pd.Timestamp("2025-01-02T09:29:30+05:30"),
                ],
                "source_trade_timestamp": [
                    pd.Timestamp("2025-01-02T09:29:20+05:30"),
                    pd.Timestamp("2025-01-02T09:29:20+05:30"),
                ],
                "retrieved_at": [
                    pd.Timestamp("2025-01-02T09:29:40+05:30"),
                    pd.Timestamp("2025-01-02T09:29:45+05:30"),
                ],
            }
        )
        underlying = {
            "source_timestamp": pd.Timestamp("2025-01-02T09:29:35+05:30"),
            "retrieved_at": pd.Timestamp("2025-01-02T09:29:40+05:30"),
        }
        return frame, underlying, capture_started, capture_completed

    def test_option_timestamp_diagnostics_accept_fresh_feed_and_underlying(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertTrue(result["valid"])
        self.assertEqual(result["total_contracts_received"], 2)
        self.assertEqual(result["by_option_type"]["CE"]["contracts_received"], 1)
        self.assertEqual(result["by_option_type"]["PE"]["contracts_received"], 1)
        self.assertEqual(result["staleness_threshold_seconds"], 300)
        self.assertEqual(result["timestamps"]["underlying_feed"]["age_at_retrieval_seconds"], 5)
        json.dumps(result, allow_nan=False)

    def test_old_trade_time_does_not_make_fresh_option_feed_stale(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame.loc[0, "source_trade_timestamp"] = pd.Timestamp(
            "2025-01-02T09:10:00+05:30"
        )
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertTrue(result["valid"])
        self.assertEqual(
            result["by_option_type"]["CE"]["stale_trade_timestamp_count"], 1
        )
        self.assertEqual(result["stale_trade_only_observation_count"], 1)

    def test_valid_option_trade_timestamp_is_preserved(self) -> None:
        timestamp = _parse_quote_timestamp(
            "10-Dec-2026 09:30:15",
            "exchTradeTime",
            allow_missing=True,
        )
        self.assertEqual(
            timestamp,
            pd.Timestamp("2026-12-10 09:30:15", tz=IST),
        )

    def test_missing_invalid_and_epoch_trade_timestamps_are_missing(self) -> None:
        sentinel_values = (
            0,
            0.0,
            "0",
            "0.0",
            "",
            None,
            "not a timestamp",
            "01-Jan-1970 05:30:00",
            "1970-01-01T00:00:00Z",
        )
        for value in sentinel_values:
            with self.subTest(value=value):
                timestamp = _parse_quote_timestamp(
                    value,
                    "exchTradeTime",
                    allow_missing=True,
                )
                self.assertTrue(pd.isna(timestamp))

    def test_missing_trade_time_does_not_reject_fresh_complete_quotes(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame["source_trade_timestamp"] = pd.NaT
        result = validate_snapshot_timestamps(
            frame,
            underlying,
            started,
            completed,
            pd.Timedelta(minutes=5),
        )
        self.assertTrue(result["valid"])
        self.assertEqual(
            result["timestamps"]["option_trade"]["missing_or_invalid_count"],
            len(frame),
        )
        self.assertEqual(result["stale_quote_observation_count"], 0)

    def test_stale_feed_counts_are_separated_by_option_type(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame.loc[1, "source_timestamp"] = pd.Timestamp(
            "2025-01-02T09:20:00+05:30"
        )
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertFalse(result["valid"])
        self.assertEqual(
            result["by_option_type"]["CE"]["stale_feed_timestamp_count"], 0
        )
        self.assertEqual(
            result["by_option_type"]["PE"]["stale_feed_timestamp_count"], 1
        )
        self.assertEqual(result["stale_quote_observation_count"], 1)

    def test_underlying_freshness_is_independent_and_checked_at_capture(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        underlying["source_timestamp"] = pd.Timestamp(
            "2025-01-02T09:24:59+05:30"
        )
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["timestamps"]["underlying_feed"]["stale_count"], 1)
        self.assertEqual(result["stale_quote_observation_count"], 2)

    def test_missing_feed_is_rejected_but_missing_trade_time_is_reported(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame.loc[0, "source_timestamp"] = pd.NaT
        frame["source_trade_timestamp"] = pd.NaT
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertFalse(result["valid"])
        self.assertEqual(
            result["by_option_type"]["CE"][
                "missing_or_invalid_feed_timestamp_count"
            ],
            1,
        )
        self.assertEqual(
            result["by_option_type"]["CE"]["missing_trade_timestamp_count"], 1
        )
        self.assertEqual(
            result["by_option_type"]["PE"]["missing_trade_timestamp_count"], 1
        )

    def test_ist_and_utc_timestamps_produce_identical_ages(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        ist_result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        utc_frame = frame.copy()
        for column in (
            "source_timestamp",
            "source_trade_timestamp",
            "retrieved_at",
        ):
            utc_frame[column] = pd.to_datetime(utc_frame[column], utc=True)
        utc_underlying = {
            key: value.tz_convert("UTC") for key, value in underlying.items()
        }
        utc_result = validate_snapshot_timestamps(
            utc_frame,
            utc_underlying,
            started.tz_convert("UTC"),
            completed.tz_convert("UTC"),
            pd.Timedelta(minutes=5),
        )
        self.assertEqual(
            ist_result["timestamps"]["option_feed"]["age_min_seconds"],
            utc_result["timestamps"]["option_feed"]["age_min_seconds"],
        )
        self.assertEqual(ist_result["valid"], utc_result["valid"])

    def test_delayed_capture_uses_availability_time_for_staleness(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame["source_timestamp"] = pd.Timestamp("2025-01-02T09:25:01+05:30")
        underlying["source_timestamp"] = pd.Timestamp(
            "2025-01-02T09:25:01+05:30"
        )
        frame["retrieved_at"] = pd.Timestamp("2025-01-02T09:29:50+05:30")
        underlying["retrieved_at"] = pd.Timestamp("2025-01-02T09:29:50+05:30")
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertTrue(result["valid"])
        delayed_result = validate_snapshot_timestamps(
            frame,
            underlying,
            started,
            completed + pd.Timedelta(seconds=2),
            pd.Timedelta(minutes=5),
        )
        self.assertFalse(delayed_result["valid"])
        self.assertGreater(
            delayed_result["timestamps"]["option_feed"]["age_max_seconds"], 300
        )

    def test_future_timestamps_and_retrieval_after_capture_are_rejected(self) -> None:
        frame, underlying, started, completed = self._timestamp_validation_fixture()
        frame.loc[0, "source_trade_timestamp"] = completed + pd.Timedelta(seconds=1)
        frame.loc[1, "retrieved_at"] = completed + pd.Timedelta(seconds=1)
        result = validate_snapshot_timestamps(
            frame, underlying, started, completed, pd.Timedelta(minutes=5)
        )
        self.assertFalse(result["valid"])
        self.assertIn("future-dated option trade timestamp", result["failure_reasons"])
        self.assertIn(
            "retrieval timestamp is after snapshot capture completion",
            result["failure_reasons"],
        )

    @staticmethod
    def _snapshots(second_snapshot_call_oi: float = 120.0) -> pd.DataFrame:
        contracts = [
            ("C1", "CE", 26100.0, 100.0),
            ("C2", "CE", 26200.0, 120.0),
            ("P1", "PE", 25900.0, 150.0),
            ("P2", "PE", 25800.0, 180.0),
        ]
        rows: list[dict[str, object]] = []
        for number, capture_text in enumerate(
            ("2025-01-02 09:19:30", "2025-01-02 09:24:30")
        ):
            capture = pd.Timestamp(capture_text, tz=IST)
            for token, option_type, strike, initial_oi in contracts:
                oi = initial_oi + (number * 10)
                if number == 1 and token == "C2":
                    oi = second_snapshot_call_oi
                rows.append(
                    {
                        "snapshot_id": f"snapshot-{number}",
                        "symbol_token": token,
                        "expiry": "2025-01-30",
                        "strike": strike,
                        "option_type": option_type,
                        "source_timestamp": (capture - pd.Timedelta(seconds=5)).isoformat(),
                        "retrieved_at": (capture - pd.Timedelta(seconds=2)).isoformat(),
                        "capture_completed_at": capture.isoformat(),
                        "data_available_at": capture.isoformat(),
                        "underlying_price": 26000.0 + number,
                        "underlying_source_timestamp": (
                            capture - pd.Timedelta(seconds=4)
                        ).isoformat(),
                        "underlying_retrieved_at": (
                            capture - pd.Timedelta(seconds=2)
                        ).isoformat(),
                        "expected_contract_count": 4,
                        "open_interest": oi,
                    }
                )
        return pd.DataFrame(rows)

    def test_options_snapshots_align_only_to_the_candle_close(self) -> None:
        features = align_options_features(self.candles, self._snapshots())
        self.assertTrue(features.iloc[0]["option_call_oi_total"] > 0)
        self.assertTrue(features.iloc[1]["option_call_oi_total"] > 0)
        self.assertTrue(np.isnan(features.iloc[0]["option_call_oi_change"]))
        self.assertTrue(np.isfinite(features.iloc[1]["option_call_oi_change"]))

    def test_feed_timestamp_after_request_return_is_deferred_until_available(self) -> None:
        snapshots = self._snapshots().iloc[:4].copy()
        snapshots["source_timestamp"] = pd.Timestamp(
            "2025-01-02 09:20:01", tz=IST
        ).isoformat()
        snapshots["retrieved_at"] = pd.Timestamp(
            "2025-01-02 09:19:58", tz=IST
        ).isoformat()
        snapshots["capture_completed_at"] = pd.Timestamp(
            "2025-01-02 09:19:59", tz=IST
        ).isoformat()
        snapshots["data_available_at"] = pd.Timestamp(
            "2025-01-02 09:20:01", tz=IST
        ).isoformat()
        candles = pd.DataFrame(
            {"close": [26000.0, 26010.0, 26020.0]},
            index=pd.date_range(
                "2025-01-02 09:10",
                periods=3,
                freq="5min",
                tz=IST,
                name="timestamp",
            ),
        )
        features = align_options_features(candles, snapshots)
        self.assertTrue(features.iloc[0].isna().all())
        self.assertTrue(features.iloc[1].isna().all())
        self.assertGreater(features.iloc[2]["option_call_oi_total"], 0)

    def test_stale_future_and_incomplete_option_snapshots_are_rejected(self) -> None:
        snapshots = self._snapshots()
        stale = snapshots.iloc[:4].copy()
        stale["source_timestamp"] = pd.Timestamp(
            "2025-01-02 09:09:00", tz=IST
        ).isoformat()
        stale["retrieved_at"] = pd.Timestamp(
            "2025-01-02 09:10:00", tz=IST
        ).isoformat()
        stale["capture_completed_at"] = stale["retrieved_at"]
        stale_features = align_options_features(self.candles.iloc[:1], stale)
        self.assertTrue(stale_features.isna().all().all())

        future = snapshots.iloc[:4].copy()
        future["source_timestamp"] = pd.Timestamp(
            "2025-01-02 09:21:00", tz=IST
        ).isoformat()
        future["retrieved_at"] = pd.Timestamp(
            "2025-01-02 09:22:00", tz=IST
        ).isoformat()
        future["capture_completed_at"] = future["retrieved_at"]
        future_features = align_options_features(self.candles.iloc[:1], future)
        self.assertTrue(future_features.isna().all().all())

        incomplete = snapshots.iloc[:3].copy()
        incomplete["snapshot_id"] = "incomplete"
        incomplete["expected_contract_count"] = 4
        incomplete_features = align_options_features(self.candles.iloc[:1], incomplete)
        self.assertTrue(incomplete_features.isna().all().all())

    def test_incomplete_option_snapshot_without_expected_count_is_rejected(self) -> None:
        incomplete = self._snapshots().iloc[:4].drop(
            columns=["expected_contract_count"]
        )
        with self.assertRaisesRegex(ValueError, "expected_contract_count"):
            align_options_features(self.candles, incomplete)

    def test_options_are_unavailable_until_after_capture_and_decision(self) -> None:
        snapshots = self._snapshots().iloc[:4].copy()
        available_at = pd.Timestamp("2025-01-02 09:20:01", tz=IST)
        snapshots["source_timestamp"] = available_at.isoformat()
        snapshots["retrieved_at"] = pd.Timestamp(
            "2025-01-02 09:19:58", tz=IST
        ).isoformat()
        snapshots["capture_completed_at"] = pd.Timestamp(
            "2025-01-02 09:19:59", tz=IST
        ).isoformat()
        snapshots["data_available_at"] = available_at.isoformat()
        candles = pd.DataFrame(
            {"close": [26000.0, 26010.0, 26020.0]},
            index=pd.date_range(
                "2025-01-02 09:10",
                periods=3,
                freq="5min",
                tz=IST,
                name="timestamp",
            ),
        )
        features = align_options_features(candles, snapshots)
        self.assertTrue(features.iloc[0].isna().all())
        self.assertTrue(features.iloc[1].isna().all())
        self.assertGreater(features.iloc[2]["option_call_oi_total"], 0)

    def test_option_oi_changes_require_matching_complete_snapshots_and_4_to_6_minutes(
        self,
    ) -> None:
        first_available = pd.Timestamp("2025-01-02 09:19:30", tz=IST)
        candles = pd.DataFrame(
            {"close": [26000.0, 26010.0, 26020.0]},
            index=pd.date_range(
                "2025-01-02 09:15",
                periods=3,
                freq="5min",
                tz=IST,
                name="timestamp",
            ),
        )
        for minutes in (4, 5, 6):
            with self.subTest(interval_minutes=minutes):
                snapshots = self._snapshots()
                second = snapshots["snapshot_id"].eq("snapshot-1")
                capture = first_available + pd.Timedelta(minutes=minutes)
                snapshots.loc[second, "capture_completed_at"] = capture.isoformat()
                snapshots.loc[second, "data_available_at"] = capture.isoformat()
                snapshots.loc[second, "source_timestamp"] = (
                    capture - pd.Timedelta(seconds=5)
                ).isoformat()
                snapshots.loc[second, "retrieved_at"] = (
                    capture - pd.Timedelta(seconds=2)
                ).isoformat()
                snapshots.loc[second, "underlying_source_timestamp"] = (
                    capture - pd.Timedelta(seconds=4)
                ).isoformat()
                snapshots.loc[second, "underlying_retrieved_at"] = (
                    capture - pd.Timedelta(seconds=2)
                ).isoformat()
                features = align_options_features(candles, snapshots)
                self.assertTrue(features["option_call_oi_change"].notna().any())

        snapshots = self._snapshots()
        second = snapshots["snapshot_id"].eq("snapshot-1")
        capture = first_available + pd.Timedelta(minutes=100)
        snapshots.loc[second, "capture_completed_at"] = capture.isoformat()
        snapshots.loc[second, "data_available_at"] = capture.isoformat()
        snapshots.loc[second, "source_timestamp"] = (
            capture - pd.Timedelta(seconds=5)
        ).isoformat()
        snapshots.loc[second, "retrieved_at"] = (
            capture - pd.Timedelta(seconds=2)
        ).isoformat()
        snapshots.loc[second, "underlying_source_timestamp"] = (
            capture - pd.Timedelta(seconds=4)
        ).isoformat()
        snapshots.loc[second, "underlying_retrieved_at"] = (
            capture - pd.Timedelta(seconds=2)
        ).isoformat()
        long_gap_candles = pd.DataFrame(
            {"close": [26000.0, 26010.0]},
            index=pd.DatetimeIndex(
                [
                    pd.Timestamp("2025-01-02 09:15", tz=IST),
                    pd.Timestamp("2025-01-02 10:55", tz=IST),
                ],
                name="timestamp",
            ),
        )
        long_gap_features = align_options_features(long_gap_candles, snapshots)
        self.assertGreater(long_gap_features.iloc[-1]["option_call_oi_total"], 0)
        self.assertTrue(np.isnan(long_gap_features.iloc[-1]["option_call_oi_change"]))

    def test_future_option_quotes_do_not_change_previous_features(self) -> None:
        original = align_options_features(self.candles, self._snapshots())
        changed = align_options_features(
            self.candles,
            self._snapshots(second_snapshot_call_oi=9999.0),
        )
        pd.testing.assert_series_equal(original.iloc[0], changed.iloc[0])

    def test_futures_features_are_exactly_aligned_and_causal(self) -> None:
        timestamps = pd.date_range(
            "2025-01-02 09:15",
            periods=7,
            freq="5min",
            tz=IST,
            name="timestamp",
        )
        index_candles = pd.DataFrame(
            {"close": np.linspace(26000.0, 26060.0, len(timestamps))},
            index=timestamps,
        )
        futures = pd.DataFrame(
            {
                "timestamp": timestamps,
                "open": np.linspace(26000.0, 26060.0, len(timestamps)),
                "high": np.linspace(26002.0, 26062.0, len(timestamps)),
                "low": np.linspace(25998.0, 26058.0, len(timestamps)),
                "close": np.linspace(26001.0, 26061.0, len(timestamps)),
                "volume": np.arange(len(timestamps), dtype=float) + 10,
                "contract_token": ["token-1"] * len(timestamps),
                "data_available_at": timestamps + pd.Timedelta(minutes=5),
            }
        )
        features = build_futures_features(index_candles, futures)
        changed_futures = futures.copy()
        changed_futures.loc[6, ["open", "high", "low", "close", "volume"]] = [
            27000.0,
            27002.0,
            26998.0,
            27001.0,
            5000.0,
        ]
        changed = build_futures_features(index_candles, changed_futures)
        pd.testing.assert_frame_equal(features.iloc[:6], changed.iloc[:6])

        shifted = futures.copy()
        shifted["timestamp"] = shifted["timestamp"] + pd.Timedelta(minutes=1)
        shifted["data_available_at"] = shifted["data_available_at"] + pd.Timedelta(
            minutes=1
        )
        with self.assertRaisesRegex(ValueError, "five-minute"):
            build_futures_features(index_candles, shifted)

    def test_futures_are_unavailable_until_recorded_availability(self) -> None:
        timestamps = pd.date_range(
            "2025-01-02 09:15",
            periods=8,
            freq="5min",
            tz=IST,
            name="timestamp",
        )
        candles = pd.DataFrame({"close": np.arange(8) + 100.0}, index=timestamps)
        futures = pd.DataFrame(
            {
                "timestamp": timestamps,
                "open": np.arange(8) + 100.0,
                "high": np.arange(8) + 102.0,
                "low": np.arange(8) + 99.0,
                "close": np.arange(8) + 101.0,
                "volume": np.arange(8) + 10.0,
                "contract_token": ["token-1"] * 8,
                "data_available_at": timestamps
                + pd.Timedelta(minutes=5, seconds=15),
            }
        )
        features = build_futures_features(candles, futures)
        self.assertTrue(features.iloc[0].isna().all())
        self.assertTrue(np.isnan(features.iloc[1]["futures_return_1"]))
        self.assertTrue(np.isfinite(features.iloc[2]["futures_return_1"]))

    def test_recently_retrieved_historical_futures_candle_is_market_stale(self) -> None:
        decision = pd.Timestamp("2025-01-02 09:20", tz=IST)
        candles = pd.DataFrame(
            {"close": [26000.0]},
            index=pd.DatetimeIndex([decision - pd.Timedelta(minutes=5)], name="timestamp"),
        )
        futures = pd.DataFrame(
            {
                "timestamp": [decision - pd.Timedelta(hours=1, minutes=5)],
                "open": [100.0],
                "high": [102.0],
                "low": [99.0],
                "close": [101.0],
                "volume": [10.0],
                "contract_token": ["token-1"],
                "data_available_at": [decision],
            }
        )
        features = build_futures_features(candles, futures)
        self.assertTrue(features.isna().all().all())

    def test_fresh_futures_candle_with_valid_availability_is_used(self) -> None:
        timestamp = pd.Timestamp("2025-01-02 09:15", tz=IST)
        candles = pd.DataFrame(
            {"close": [26000.0]},
            index=pd.DatetimeIndex([timestamp], name="timestamp"),
        )
        futures = pd.DataFrame(
            {
                "timestamp": [timestamp],
                "open": [100.0],
                "high": [102.0],
                "low": [99.0],
                "close": [101.0],
                "volume": [10.0],
                "contract_token": ["token-1"],
                "data_available_at": [timestamp + pd.Timedelta(minutes=5)],
            }
        )
        features = build_futures_features(candles, futures)
        self.assertTrue(np.isfinite(features.iloc[0]["futures_range_pct"]))

    def test_futures_oi_arriving_after_decision_is_not_used_early(self) -> None:
        timestamp = pd.Timestamp("2025-01-02 09:15", tz=IST)
        candles = pd.DataFrame(
            {"close": [26000.0, 26010.0]},
            index=pd.date_range(
                timestamp,
                periods=2,
                freq="5min",
                tz=IST,
                name="timestamp",
            ),
        )
        futures = pd.DataFrame(
            {
                "timestamp": [timestamp],
                "open": [100.0],
                "high": [102.0],
                "low": [99.0],
                "close": [101.0],
                "volume": [10.0],
                "contract_token": ["token-1"],
                "data_available_at": [timestamp + pd.Timedelta(minutes=5)],
                "open_interest": [500.0],
                "oi_data_available_at": [
                    timestamp + pd.Timedelta(minutes=5, seconds=1)
                ],
            }
        )
        features = build_futures_features(candles, futures)
        self.assertTrue(features.iloc[0].isna().all())
        self.assertTrue(np.isfinite(features.iloc[1]["futures_range_pct"]))

    def test_futures_availability_migration_uses_recorded_retrieval_time(self) -> None:
        retrieved = "2025-01-02T09:30:10+05:30"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "futures.csv"
            pd.DataFrame(
                {
                    "timestamp": ["2025-01-02T09:25:00+05:30"],
                    "retrieved_at": [retrieved],
                }
            ).to_csv(path, index=False)
            result = ensure_futures_availability_timestamps(path)
            saved = pd.read_csv(path)
            backup_exists = Path(result["backup_path"]).exists()
        self.assertEqual(result["status"], "migrated")
        self.assertTrue(backup_exists)
        self.assertEqual(saved["data_available_at"].iloc[0], retrieved)

    def test_futures_availability_is_not_before_candle_completion(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "futures.csv"
            pd.DataFrame(
                {
                    "timestamp": ["2025-01-02T09:25:00+05:30"],
                    "retrieved_at": ["2025-01-02T09:29:40+05:30"],
                    "data_available_at": ["2025-01-02T09:29:40+05:30"],
                }
            ).to_csv(path, index=False)
            result = ensure_futures_availability_timestamps(path)
            saved = pd.read_csv(path)
        self.assertEqual(result["status"], "migrated")
        self.assertEqual(
            saved["data_available_at"].iloc[0],
            "2025-01-02T09:30:00+05:30",
        )

    def test_duplicate_snapshot_rows_are_rejected_before_persistence(self) -> None:
        duplicated = pd.DataFrame(
            {
                "snapshot_id": ["snap", "snap"],
                "symbol_token": ["1", "1"],
                "open_interest": [10, 10],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "options.csv"
            with self.assertRaisesRegex(DerivativesDataError, "duplicate keys"):
                _persist_rows(path, duplicated, ["snapshot_id", "symbol_token"], ["open_interest"])
            self.assertFalse(path.exists())

    def test_quality_audit_reports_missing_sources_without_test_access(self) -> None:
        import src.experiments.derivatives_experiments as audit_module

        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(audit_module, "FUTURES_PRICE_PATH", root / "futures.csv"),
                patch.object(audit_module, "FUTURES_OI_PATH", root / "oi.csv"),
                patch.object(audit_module, "OPTIONS_SNAPSHOT_PATH", root / "options.csv"),
                patch.object(audit_module, "_update_quality_report"),
            ):
                report = _saved_source_quality(self.candles)
        self.assertEqual(report["futures"]["total_observations"], 0)
        self.assertEqual(report["options"]["total_observations"], 0)
        self.assertEqual(report["development_alignment"]["combined_usable_aligned_samples"], 0)
        self.assertFalse(report["development_alignment"]["test_partition_accessed"])

    def test_scheduler_uses_market_slots_holidays_and_read_only_collection(self) -> None:
        class FakeCollector:
            def __init__(self) -> None:
                self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

            def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
                self.calls.append(("futures", args, kwargs))
                return {"status": "saved"}

            def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
                self.calls.append(("options", args, kwargs))
                return {"status": "saved"}

        collector = FakeCollector()
        scheduler = DerivativesCollectionScheduler(
            collector,
            interval_minutes=5,
            delay_seconds=10,
            holidays="2025-01-02",
        )
        current = datetime(2025, 1, 2, 9, 19, tzinfo=IST)
        self.assertEqual(
            scheduler.next_collection_time(current),
            datetime(2025, 1, 3, 9, 20, 10, tzinfo=IST),
        )
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = scheduler.collect_once(datetime(2025, 1, 2, 9, 20, tzinfo=IST))
        self.assertEqual(result["status"], "outside_market_hours")
        self.assertEqual(collector.calls, [])

        working_day_scheduler = DerivativesCollectionScheduler(
            collector, interval_minutes=5, delay_seconds=10
        )
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = working_day_scheduler.collect_once(
                datetime(2025, 1, 2, 9, 20, 10, tzinfo=IST)
            )
        self.assertEqual(result["status"], "completed")
        self.assertEqual([call[0] for call in collector.calls], ["futures", "options"])
        self.assertTrue(collector.calls[0][2]["prospective"])

    def test_scheduler_recovers_after_one_source_api_failure(self) -> None:
        class RecoveringCollector:
            def __init__(self) -> None:
                self.futures_calls = 0
                self.last_futures_request: tuple[date, date, date | None, bool] | None = None
                self.last_options_expiry: date | None = None

            def fetch_futures(
                self,
                start_date: date,
                end_date: date,
                *,
                expiry: date | None = None,
                prospective: bool = False,
            ) -> dict[str, str]:
                self.futures_calls += 1
                self.last_futures_request = (
                    start_date,
                    end_date,
                    expiry,
                    prospective,
                )
                if self.futures_calls == 1:
                    raise RuntimeError("temporary API failure")
                return {"status": "saved"}

            def snapshot_options(self, expiry: date | None = None) -> dict[str, str]:
                self.last_options_expiry = expiry
                return {"status": "saved"}

        collector = RecoveringCollector()
        scheduler = DerivativesCollectionScheduler(collector)
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            first = scheduler.collect_once(datetime(2025, 1, 2, 9, 20, 10, tzinfo=IST))
            second = scheduler.collect_once(datetime(2025, 1, 2, 9, 25, 10, tzinfo=IST))

        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["futures"]["status"], "failed")
        self.assertEqual(first["options"]["status"], "saved")
        self.assertEqual(second["status"], "completed")
        self.assertEqual(second["futures"]["status"], "saved")

    def test_scheduler_records_overrun_slot_without_catch_up_requests(self) -> None:
        class FakeClock:
            current = datetime(2025, 1, 2, 9, 19, tzinfo=IST)

            def __call__(self) -> datetime:
                return self.current

            def sleep(self, seconds: float) -> None:
                self.current += timedelta(seconds=seconds)

        class SlowCollector:
            def __init__(self, clock: FakeClock) -> None:
                self.clock = clock
                self.calls: list[str] = []

            def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                self.calls.append("futures")
                return {"status": "saved"}

            def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                self.calls.append("options")
                self.clock.current += timedelta(minutes=6)
                return {"status": "saved"}

        clock = FakeClock()
        collector = SlowCollector(clock)
        scheduler = DerivativesCollectionScheduler(
            collector,
            interval_minutes=5,
            delay_seconds=10,
            clock=clock,
            sleeper=clock.sleep,
        )
        with patch(
            "src.angel.derivatives_scheduler._update_quality_report"
        ) as update_report:
            scheduler.run_forever(max_cycles=1, lock_path=None)

        runtime_report = next(
            call.args[1]
            for call in update_report.call_args_list
            if call.args[0] == "scheduler_runtime"
        )
        self.assertEqual(collector.calls, ["futures", "options"])
        self.assertEqual(runtime_report["catch_up_requests_made"], 0)
        self.assertEqual(
            runtime_report["missed_slots_this_cycle"],
            [
                {
                    "slot_at": "2025-01-02T09:25:10+05:30",
                    "reason": "previous_collection_overran_slot",
                }
            ],
        )

    def test_scheduler_records_slots_missed_before_start_without_catch_up(self) -> None:
        class FakeClock:
            current = datetime(2025, 1, 2, 9, 21, tzinfo=IST)

            def __call__(self) -> datetime:
                return self.current

            def sleep(self, seconds: float) -> None:
                self.current += timedelta(seconds=seconds)

        class FastCollector:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                self.calls.append("futures")
                return {"status": "saved"}

            def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                self.calls.append("options")
                return {"status": "saved"}

        clock = FakeClock()
        collector = FastCollector()
        scheduler = DerivativesCollectionScheduler(
            collector,
            interval_minutes=5,
            delay_seconds=10,
            clock=clock,
            sleeper=clock.sleep,
        )
        with patch(
            "src.angel.derivatives_scheduler._update_quality_report"
        ) as update_report:
            scheduler.run_forever(max_cycles=1, lock_path=None)

        startup_report = next(
            call.args[1]
            for call in update_report.call_args_list
            if call.args[0] == "scheduler_runtime"
        )
        self.assertEqual(collector.calls, ["futures", "options"])
        self.assertEqual(
            startup_report["missed_slots_this_cycle"],
            [
                {
                    "slot_at": "2025-01-02T09:20:10+05:30",
                    "reason": "scheduler_started_after_slot",
                }
            ],
        )
        self.assertEqual(startup_report["catch_up_requests_made"], 0)
        self.assertEqual(startup_report["recording_context"], "scheduler_startup")

    def test_options_failure_logs_redacted_traceback_and_current_cycle_quality(self) -> None:
        import src.angel.derivatives_scheduler as scheduler_module
        import src.angel.derivatives_data as derivatives_module

        class FailingCollector:
            options_failure_stage = "validate_option_quote_batch"
            options_failure_diagnostics = {
                "valid": False,
                "total_contracts_received": 2,
                "by_option_type": {
                    "CE": {"contracts_received": 1},
                    "PE": {"contracts_received": 1},
                },
            }

            def fetch_futures(self, *_args: object, **_kwargs: object) -> dict[str, object]:
                del _args, _kwargs
                return {
                    "status": "saved",
                    "price_rows_saved": 61,
                    "oi_rows_saved": 61,
                    "data_available_at": "2025-01-02T09:30:10+05:30",
                }

            def snapshot_options(
                self, *_args: object, **_kwargs: object
            ) -> dict[str, object]:
                del _args, _kwargs
                raise DerivativesDataError(
                    "FULL quote rejected; api_key=diagnostic-secret; "
                    "Authorization: Bearer jwt-sensitive; "
                    "X-Refresh-Token: refresh-sensitive; "
                    "password=password-sensitive; "
                    "client_code=client-sensitive; pin=1234; "
                    "totp_secret=totp-sensitive; "
                    "headers={'X-Private-Key':'header-sensitive'}; "
                    "Cookie: session=cookie-sensitive; next=another-cookie"
                )

        with TemporaryDirectory() as directory:
            quality_path = Path(directory) / "quality.json"
            quality_path.write_text(
                json.dumps(
                    {
                        "source_quality_audit": {
                            "futures": {"rows": 307},
                        },
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(derivatives_module, "QUALITY_REPORT_PATH", quality_path),
                patch.dict(
                    os.environ,
                    {
                        "ANGEL_API_KEY": "diagnostic-secret",
                        "ANGEL_CLIENT_CODE": "client-sensitive",
                        "ANGEL_PIN": "1234",
                        "ANGEL_TOTP_SECRET": "totp-sensitive",
                        "ANGEL_JWT_TOKEN": "jwt-sensitive",
                        "ANGEL_REFRESH_TOKEN": "refresh-sensitive",
                    },
                ),
                patch.object(scheduler_module.logger, "error") as log_error,
            ):
                result = DerivativesCollectionScheduler(FailingCollector()).collect_once(
                    datetime(2025, 1, 2, 9, 30, 10, tzinfo=IST)
                )

            quality = json.loads(quality_path.read_text(encoding="utf-8"))
            quality_text = quality_path.read_text(encoding="utf-8")

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["options"]["error_type"], "DerivativesDataError")
        self.assertEqual(
            result["options"]["failure_stage"],
            "validate_option_quote_batch",
        )
        self.assertEqual(
            result["options"]["diagnostic_message"],
            "FULL quote rejected; api_key=[REDACTED]; "
            "Authorization: [REDACTED]; "
            "X-Refresh-Token: [REDACTED]; "
            "password=[REDACTED]; client_code=[REDACTED]; "
            "pin=[REDACTED]; totp_secret=[REDACTED]; "
            "headers=[REDACTED]; Cookie: [REDACTED]",
        )
        self.assertEqual(
            result["options"]["collection_at"],
            "2025-01-02T09:30:10+05:30",
        )
        self.assertTrue(result["options"]["traceback_logged"])
        self.assertEqual(
            result["options"]["timestamp_diagnostics"],
            FailingCollector.options_failure_diagnostics,
        )
        self.assertEqual(quality["source_quality_audit"]["futures"]["rows"], 307)
        self.assertEqual(
            quality["source_quality_audit"]["audit_scope"],
            "point-in-time snapshot of derivative files at audit time",
        )
        self.assertIsNone(quality["source_quality_audit"]["audited_at"])
        self.assertEqual(
            quality["last_scheduled_collection"]["futures"]["price_rows_saved"],
            61,
        )
        self.assertEqual(
            quality["last_scheduled_collection"]["options"]["failure_stage"],
            "validate_option_quote_batch",
        )
        self.assertEqual(
            quality["last_scheduled_collection"]["options"][
                "timestamp_diagnostics"
            ],
            FailingCollector.options_failure_diagnostics,
        )
        logged_text = " ".join(str(value) for value in log_error.call_args.args)
        self.assertIn("Traceback (most recent call last)", logged_text)
        self.assertIn("DerivativesDataError", logged_text)
        self.assertIn("[REDACTED]", logged_text)
        for secret in (
            "diagnostic-secret",
            "jwt-sensitive",
            "refresh-sensitive",
            "password-sensitive",
            "header-sensitive",
            "cookie-sensitive",
            "another-cookie",
            "client-sensitive",
            "1234",
            "totp-sensitive",
        ):
            self.assertNotIn(secret, logged_text)
            self.assertNotIn(secret, quality_text)

    def test_scheduler_preserves_partial_status_from_futures_source(self) -> None:
        class PartialFuturesCollector:
            def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                return {"status": "partial"}

            def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
                del args, kwargs
                return {"status": "saved"}

        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = DerivativesCollectionScheduler(
                PartialFuturesCollector()
            ).collect_once(datetime(2025, 1, 2, 9, 20, 10, tzinfo=IST))

        self.assertEqual(result["futures"]["status"], "partial")
        self.assertEqual(result["status"], "partial")

    def test_collect_cli_returns_status_specific_exit_codes(self) -> None:
        import main as main_module

        for status, expected_exit_code in (
            ("completed", 0),
            ("partial", 2),
            ("failed", 1),
        ):
            with (
                patch.object(
                    DerivativesCollectionScheduler,
                    "outside_market_hours_result",
                    return_value=None,
                ),
                patch.object(main_module, "AngelClient"),
                patch.object(
                    DerivativesCollectionScheduler,
                    "collect_once",
                    return_value={"status": status},
                ),
                patch("builtins.print"),
            ):
                exit_code = main_module.main(
                    ["collect-derivatives", "--once"]
                )
            self.assertEqual(exit_code, expected_exit_code, status)

    def test_once_command_skips_authentication_outside_market_hours(self) -> None:
        import main as main_module

        args = SimpleNamespace(
            expiry=None,
            once=True,
            delay_seconds=10,
            interval_minutes=5,
        )
        market_check = DerivativesCollectionScheduler.outside_market_hours_result
        with (
            patch.object(
                DerivativesCollectionScheduler,
                "outside_market_hours_result",
                side_effect=lambda delay_seconds: market_check(
                    now=datetime(2025, 1, 4, 10, 0, tzinfo=IST),
                    delay_seconds=delay_seconds,
                    holidays="",
                ),
            ),
            patch.object(main_module, "AngelClient") as client_factory,
            patch.object(main_module, "DerivativesDataCollector") as collector_factory,
            patch("builtins.print"),
        ):
            main_module.command_collect_derivatives(args)

        client_factory.assert_not_called()
        collector_factory.assert_not_called()

    def test_once_command_authenticates_and_collects_once_in_market_hours(self) -> None:
        import main as main_module

        args = SimpleNamespace(
            expiry=None,
            once=True,
            delay_seconds=10,
            interval_minutes=5,
        )
        market_check = DerivativesCollectionScheduler.outside_market_hours_result
        with (
            patch.object(
                DerivativesCollectionScheduler,
                "outside_market_hours_result",
                side_effect=lambda delay_seconds: market_check(
                    now=datetime(2025, 1, 2, 10, 0, tzinfo=IST),
                    delay_seconds=delay_seconds,
                    holidays="",
                ),
            ),
            patch.object(main_module, "AngelClient") as client_factory,
            patch.object(
                DerivativesCollectionScheduler,
                "collect_once",
                return_value={"status": "completed"},
            ) as collect_once,
            patch.object(
                DerivativesCollectionScheduler,
                "run_forever",
            ) as run_forever,
            patch("builtins.print"),
        ):
            main_module.command_collect_derivatives(args)

        client_factory.assert_called_once()
        client_factory.return_value.__enter__.assert_called_once()
        collect_once.assert_called_once_with()
        run_forever.assert_not_called()

    def test_options_quote_batches_never_exceed_fifty_contracts(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        source_text = (datetime.now(IST) - pd.Timedelta(seconds=2)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )
        request_sizes: list[tuple[str, int]] = []

        class FakeAPI:
            def getMarketData(
                self, mode: str, tokens: dict[str, list[str]]
            ) -> dict[str, object]:
                if mode != "FULL":
                    raise AssertionError("Only FULL read-only market quotes are expected.")
                exchange, requested = next(iter(tokens.items()))
                request_sizes.append((exchange, len(requested)))
                if exchange == "NSE":
                    fetched = [
                        {
                            "symbolToken": requested[0],
                            "ltp": 26000,
                            "exchFeedTime": source_text,
                        }
                    ]
                else:
                    fetched = [
                        {
                            "symbolToken": token,
                            "opnInterest": 100,
                            "tradeVolume": 20,
                            "ltp": 12.5,
                            "exchFeedTime": source_text,
                            "exchTradeTime": source_text,
                        }
                        for token in requested
                    ]
                return {"data": {"fetched": fetched, "unfetched": []}}

        class FakeClient:
            client = FakeAPI()

            def request(self, operation: object, *args: object) -> object:
                return operation(*args)

        class FakeMaster:
            @staticmethod
            def resolve_nifty_index() -> dict[str, str]:
                return {
                    "token": "999",
                    "symbol": "NIFTY",
                    "exchange": "NSE",
                    "instrument_type": "AMXIDX",
                }

            @staticmethod
            def resolve_nifty_options(
                expiry: date | None, refresh: bool = False
            ) -> list[dict[str, object]]:
                del expiry, refresh
                return [
                    {
                        "token": str(1000 + index),
                        "symbol": f"NIFTY08DEC26{25000 + index // 2 * 50}{'CE' if index % 2 == 0 else 'PE'}",
                        "expiry": "2026-12-08",
                        "strike": float(25000 + index // 2 * 50),
                        "option_type": "CE" if index % 2 == 0 else "PE",
                    }
                    for index in range(102)
                ]

        with TemporaryDirectory() as directory:
            options_path = Path(directory) / "options.csv"
            with (
                patch.object(derivatives_module, "OPTIONS_SNAPSHOT_PATH", options_path),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                quality = derivatives_module.DerivativesDataCollector(
                    FakeClient(), FakeMaster()
                ).snapshot_options(expiry=date(2026, 12, 8))

        self.assertEqual(request_sizes[0], ("NSE", 1))
        self.assertEqual([size for exchange, size in request_sizes[1:] if exchange == "NFO"], [50, 50, 2])
        self.assertTrue(all(size <= 50 for exchange, size in request_sizes if exchange == "NFO"))
        self.assertEqual(quality["contract_count_saved"], 102)

    def test_missing_futures_oi_marks_source_partial(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        candles = pd.DataFrame(
            {
                "timestamp": pd.date_range(
                    "2025-01-02 09:15",
                    periods=2,
                    freq="5min",
                    tz=IST,
                ),
                "open": [100.0, 101.0],
                "high": [102.0, 103.0],
                "low": [99.0, 100.0],
                "close": [101.0, 102.0],
                "volume": [10.0, 11.0],
            }
        )

        class FakeAPI:
            @staticmethod
            def getOIData(params: dict[str, object]) -> dict[str, object]:
                del params
                return {"data": []}

        class FakeClient:
            client = FakeAPI()

            def request(self, operation: object, *args: object) -> object:
                return operation(*args)

        class FakeMaster:
            @staticmethod
            def resolve_nifty_future(
                expiry: date | None, refresh: bool = False
            ) -> dict[str, str]:
                del expiry, refresh
                return {
                    "token": "123",
                    "symbol": "NIFTY30JAN25FUT",
                    "exchange": "NFO",
                    "instrument_type": "FUTIDX",
                    "expiry": "2025-01-30",
                }

        with TemporaryDirectory() as directory:
            with (
                patch.object(
                    derivatives_module,
                    "FUTURES_PRICE_PATH",
                    Path(directory) / "futures.csv",
                ),
                patch.object(
                    derivatives_module,
                    "FUTURES_OI_PATH",
                    Path(directory) / "oi.csv",
                ),
                patch.object(
                    derivatives_module,
                    "HistoricalDataFetcher",
                ) as fetcher,
                patch.object(
                    derivatives_module,
                    "ensure_futures_availability_timestamps",
                ),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                fetcher.return_value.fetch.return_value = candles
                result = derivatives_module.DerivativesDataCollector(
                    FakeClient(), FakeMaster()
                ).fetch_futures(
                    date(2025, 1, 2),
                    date(2025, 1, 2),
                )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["oi_rows_saved"], 0)
        self.assertEqual(result["oi_missing_timestamps"], 2)

    def test_incomplete_option_chain_is_rejected_without_snapshot_file(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        source_text = (datetime.now(IST) - pd.Timedelta(seconds=2)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )

        class FakeAPI:
            def getMarketData(
                self, mode: str, tokens: dict[str, list[str]]
            ) -> dict[str, object]:
                if mode != "FULL":
                    raise AssertionError("Only FULL read-only market quotes are expected.")
                requested = next(iter(tokens.values()))
                if "999" in requested:
                    return {
                        "data": {
                            "fetched": [
                                {
                                    "symbolToken": "999",
                                    "ltp": 26000,
                                    "exchFeedTime": source_text,
                                }
                            ]
                        }
                    }
                token = requested[0]
                return {
                    "data": {
                        "fetched": [
                            {
                                "symbolToken": token,
                                "opnInterest": 100,
                                "tradeVolume": 20,
                                "ltp": 12.5,
                                "exchFeedTime": source_text,
                                "exchTradeTime": source_text,
                            }
                        ],
                        "unfetched": [{"symbolToken": requested[1]}],
                    }
                }

        class FakeClient:
            client = FakeAPI()

            def request(self, operation: object, *args: object) -> object:
                return operation(*args)

        class FakeMaster:
            @staticmethod
            def resolve_nifty_index() -> dict[str, str]:
                return {
                    "token": "999",
                    "symbol": "NIFTY",
                    "exchange": "NSE",
                    "instrument_type": "AMXIDX",
                }

            @staticmethod
            def resolve_nifty_options(
                expiry: date | None, refresh: bool = False
            ) -> list[dict[str, object]]:
                del expiry, refresh
                return [
                    {
                        "token": token,
                        "symbol": symbol,
                        "expiry": "2026-12-08",
                        "strike": 26000.0,
                        "option_type": option_type,
                    }
                    for token, symbol, option_type in (
                        ("101", "NIFTY08DEC2626000CE", "CE"),
                        ("102", "NIFTY08DEC2626000PE", "PE"),
                    )
                ]

        with TemporaryDirectory() as directory:
            options_path = Path(directory) / "options.csv"
            with (
                patch.object(derivatives_module, "OPTIONS_SNAPSHOT_PATH", options_path),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                collector = derivatives_module.DerivativesDataCollector(
                    FakeClient(), FakeMaster()
                )
                with self.assertRaisesRegex(DerivativesDataError, "incomplete"):
                    collector.snapshot_options(expiry=date(2026, 12, 8))
            self.assertFalse(options_path.exists())
        self.assertEqual(
            collector.options_failure_stage,
            "validate_snapshot_completeness",
        )

    def test_collector_uses_only_read_only_smartapi_quote_method(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        now = datetime.now(IST)
        source_text = (now - pd.Timedelta(seconds=2)).strftime("%d-%b-%Y %H:%M:%S")
        underlying_source_text = source_text
        trade_text = (now - pd.Timedelta(minutes=10)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )
        missing_volume = False
        calls: list[str] = []

        class FakeAPI:
            @staticmethod
            def getMarketData(mode: str, tokens: dict[str, list[str]]) -> dict[str, object]:
                if mode != "FULL":
                    raise AssertionError("Only FULL read-only quotes are expected.")
                calls.append("getMarketData")
                if "NSE" in tokens:
                    token = tokens["NSE"][0]
                    return {
                        "data": {
                            "fetched": [
                                {
                                    "symbolToken": token,
                                    "ltp": 26000,
                                    "exchFeedTime": underlying_source_text,
                                }
                            ]
                        }
                    }
                return {
                    "data": {
                        "fetched": [
                            {
                                "symbolToken": token,
                                "opnInterest": 100,
                                **({"tradeVolume": 20} if not missing_volume else {}),
                                "ltp": 12.5,
                                "exchFeedTime": source_text,
                                "exchTradeTime": trade_text,
                            }
                            for token in tokens["NFO"]
                        ],
                        "unfetched": [],
                    }
                }

        class FakeClient:
            client = FakeAPI()

            def request(self, operation: object, *args: object) -> object:
                return operation(*args)

        class FakeMaster:
            @staticmethod
            def resolve_nifty_index() -> dict[str, str]:
                return {
                    "token": "999",
                    "symbol": "NIFTY",
                    "exchange": "NSE",
                    "instrument_type": "AMXIDX",
                }

            @staticmethod
            def resolve_nifty_options(
                expiry: date | None, refresh: bool = False
            ) -> list[dict[str, object]]:
                return [
                    {
                        "token": "101",
                        "symbol": "NIFTY08DEC2626000CE",
                        "expiry": "2026-12-08",
                        "strike": 26000.0,
                        "option_type": "CE",
                    },
                    {
                        "token": "102",
                        "symbol": "NIFTY08DEC2626000PE",
                        "expiry": "2026-12-08",
                        "strike": 26000.0,
                        "option_type": "PE",
                    },
                ]

        with TemporaryDirectory() as directory:
            options_path = Path(directory) / "options.csv"
            with (
                patch.object(derivatives_module, "OPTIONS_SNAPSHOT_PATH", options_path),
                patch.object(derivatives_module, "QUALITY_REPORT_PATH", Path(directory) / "quality.json"),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                quality = derivatives_module.DerivativesDataCollector(
                    FakeClient(), FakeMaster()
                ).snapshot_options(expiry=date(2026, 12, 8))
                saved = pd.read_csv(options_path)
        self.assertEqual(quality["contract_count_saved"], 2)
        self.assertTrue(saved["underlying_price"].eq(26000).all())
        self.assertTrue(saved["data_available_at"].notna().all())
        self.assertEqual(set(calls), {"getMarketData"})
        self.assertFalse(
            {"placeOrder", "modifyOrder", "cancelOrder"}.intersection(calls)
        )
        trade_text = (now + pd.Timedelta(minutes=2)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )
        with TemporaryDirectory() as directory:
            with (
                patch.object(
                    derivatives_module,
                    "OPTIONS_SNAPSHOT_PATH",
                    Path(directory) / "options.csv",
                ),
                patch.object(
                    derivatives_module,
                    "_update_quality_report",
                ),
            ):
                with self.assertRaisesRegex(DerivativesDataError, "future-dated"):
                    derivatives_module.DerivativesDataCollector(
                        FakeClient(), FakeMaster()
                    ).snapshot_options(expiry=date(2026, 12, 8))
        trade_text = source_text
        missing_volume = True
        with TemporaryDirectory() as directory:
            with (
                patch.object(
                    derivatives_module,
                    "OPTIONS_SNAPSHOT_PATH",
                    Path(directory) / "options.csv",
                ),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                with self.assertRaisesRegex(DerivativesDataError, "lacks OI or traded-volume"):
                    derivatives_module.DerivativesDataCollector(
                        FakeClient(), FakeMaster()
                    ).snapshot_options(expiry=date(2026, 12, 8))
        source_text = ""
        trade_text = ""
        missing_volume = False
        with TemporaryDirectory() as directory:
            options_path = Path(directory) / "options.csv"
            with (
                patch.object(
                    derivatives_module,
                    "OPTIONS_SNAPSHOT_PATH",
                    options_path,
                ),
                patch.object(derivatives_module, "_update_quality_report"),
            ):
                collector = derivatives_module.DerivativesDataCollector(
                    FakeClient(), FakeMaster()
                )
                with self.assertRaisesRegex(
                    DerivativesDataError, "missing or invalid option exchange-feed"
                ):
                    collector.snapshot_options(expiry=date(2026, 12, 8))
            self.assertFalse(options_path.exists())
        self.assertEqual(
            collector.options_failure_diagnostics["timestamps"]["option_feed"][
                "missing_or_invalid_count"
            ],
            2,
        )
        source_text = (now - pd.Timedelta(minutes=10)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )
        underlying_source_text = source_text
        underlying_collector = derivatives_module.DerivativesDataCollector(
            FakeClient(), FakeMaster()
        )
        with self.assertRaisesRegex(DerivativesDataError, "stale"):
            underlying_collector._fetch_underlying_quote(
                expected_contract_count=2
            )
        self.assertEqual(
            underlying_collector.options_failure_diagnostics["timestamps"][
                "underlying_feed"
            ]["stale_count"],
            1,
        )
        source_text = (now + pd.Timedelta(minutes=1)).strftime(
            "%d-%b-%Y %H:%M:%S"
        )
        underlying_source_text = source_text
        underlying_collector = derivatives_module.DerivativesDataCollector(
            FakeClient(), FakeMaster()
        )
        with self.assertRaisesRegex(DerivativesDataError, "future-dated"):
            underlying_collector._fetch_underlying_quote(
                expected_contract_count=2
            )
        self.assertEqual(
            underlying_collector.options_failure_diagnostics["timestamps"][
                "underlying_feed"
            ]["future_count"],
            1,
        )

    def test_option_oi_change_uses_previous_complete_snapshot(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        previous_time = pd.Timestamp("2025-01-02 09:20:10", tz=IST)
        current_time = previous_time + pd.Timedelta(minutes=5)
        previous = pd.DataFrame(
            {
                "snapshot_id": ["old", "old"],
                "symbol_token": ["1", "2"],
                "expiry": ["2025-01-30", "2025-01-30"],
                "expected_contract_count": [2, 2],
                "open_interest": [100, 200],
                "data_available_at": [previous_time.isoformat()] * 2,
            }
        )
        current = pd.DataFrame(
            {
                "symbol_token": ["1", "2"],
                "open_interest": [110, 220],
                "change_in_open_interest": [np.nan, np.nan],
                "oi_change_interval_minutes": [np.nan, np.nan],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "options.csv"
            previous.to_csv(path, index=False)
            with patch.object(derivatives_module, "OPTIONS_SNAPSHOT_PATH", path):
                interval = derivatives_module.DerivativesDataCollector._add_previous_snapshot_oi_changes(
                    current, "2025-01-30", current_time
                )
        self.assertAlmostEqual(interval or 0, 5.0)
        self.assertEqual(current["change_in_open_interest"].tolist(), [10.0, 20.0])

    def test_option_oi_change_retains_long_actual_interval(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        previous_time = pd.Timestamp("2025-01-02 09:20:10", tz=IST)
        current_time = previous_time + pd.Timedelta(minutes=100)
        previous = pd.DataFrame(
            {
                "snapshot_id": ["old", "old"],
                "symbol_token": ["1", "2"],
                "expiry": ["2025-01-30", "2025-01-30"],
                "expected_contract_count": [2, 2],
                "open_interest": [100, 200],
                "data_available_at": [previous_time.isoformat()] * 2,
            }
        )
        current = pd.DataFrame(
            {
                "symbol_token": ["1", "2"],
                "open_interest": [110, 220],
                "change_in_open_interest": [np.nan, np.nan],
                "oi_change_interval_minutes": [np.nan, np.nan],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "options.csv"
            previous.to_csv(path, index=False)
            with patch.object(derivatives_module, "OPTIONS_SNAPSHOT_PATH", path):
                interval = derivatives_module.DerivativesDataCollector._add_previous_snapshot_oi_changes(
                    current, "2025-01-30", current_time
                )
        self.assertAlmostEqual(interval or 0, 100.0)
        self.assertEqual(current["change_in_open_interest"].tolist(), [10.0, 20.0])
        self.assertEqual(
            current["oi_change_interval_minutes"].tolist(), [100.0, 100.0]
        )

    def test_option_oi_changes_require_matching_expiry_and_token_set(self) -> None:
        import src.angel.derivatives_data as derivatives_module

        previous_time = pd.Timestamp("2025-01-02 09:20:10", tz=IST)
        current_time = previous_time + pd.Timedelta(minutes=5)
        for previous_expiry, previous_tokens in (
            ("2025-02-27", ["1", "2"]),
            ("2025-01-30", ["1", "3"]),
        ):
            with self.subTest(expiry=previous_expiry, tokens=previous_tokens):
                previous = pd.DataFrame(
                    {
                        "snapshot_id": ["old", "old"],
                        "symbol_token": previous_tokens,
                        "expiry": [previous_expiry, previous_expiry],
                        "expected_contract_count": [2, 2],
                        "open_interest": [100, 200],
                        "data_available_at": [previous_time.isoformat()] * 2,
                    }
                )
                current = pd.DataFrame(
                    {
                        "symbol_token": ["1", "2"],
                        "open_interest": [110, 220],
                        "change_in_open_interest": [np.nan, np.nan],
                        "oi_change_interval_minutes": [np.nan, np.nan],
                    }
                )
                with TemporaryDirectory() as directory:
                    path = Path(directory) / "options.csv"
                    previous.to_csv(path, index=False)
                    with patch.object(
                        derivatives_module, "OPTIONS_SNAPSHOT_PATH", path
                    ):
                        interval = derivatives_module.DerivativesDataCollector._add_previous_snapshot_oi_changes(
                            current, "2025-01-30", current_time
                        )
                self.assertIsNone(interval)
                self.assertTrue(current["change_in_open_interest"].isna().all())

    def test_derivative_audit_reads_only_purged_train_and_validation_rows(self) -> None:
        timestamps = pd.date_range(
            "2025-01-02 09:15",
            periods=20,
            freq="5min",
            tz=IST,
        )
        data = pd.DataFrame(
            {
                "timestamp": timestamps,
                "feature": np.arange(20, dtype=float),
                "target": [0] * 17 + [99, 99, 99],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dataset.csv"
            data.to_csv(path, index=False)
            development, total_rows, split_ranges = _read_development_rows(
                path, total_rows=20
            )
        self.assertEqual(total_rows, 20)
        self.assertEqual(development["feature"].tolist(), list(range(13)) + [15])
        self.assertNotIn(99, development["target"].tolist())
        self.assertIn("training_end", split_ranges)
        self.assertIn("validation_start", split_ranges)

    def test_option_tokens_strikes_and_types_are_resolved_from_master(self) -> None:
        rows = [
            {
                "token": "101",
                "symbol": "NIFTY08DEC2626000CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "08DEC2026",
                "strike": "2600000.000000",
            },
            {
                "token": "102",
                "symbol": "NIFTY08DEC2626000PE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "08DEC2026",
                "strike": "2600000.000000",
            },
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "master.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            contracts = InstrumentMaster(path).resolve_nifty_options(
                expiry=date(2026, 12, 8)
            )
        self.assertEqual({contract["token"] for contract in contracts}, {"101", "102"})
        self.assertEqual({contract["option_type"] for contract in contracts}, {"CE", "PE"})
        self.assertEqual({contract["strike"] for contract in contracts}, {26000.0})

    def test_option_master_rejects_missing_call_or_put_for_a_strike(self) -> None:
        rows = [
            {
                "token": "101",
                "symbol": "NIFTY08DEC2626000CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "08DEC2026",
                "strike": "2600000.000000",
            },
            {
                "token": "102",
                "symbol": "NIFTY08DEC2626000PE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "08DEC2026",
                "strike": "2600000.000000",
            },
            {
                "token": "103",
                "symbol": "NIFTY08DEC2626100CE",
                "name": "NIFTY",
                "exch_seg": "NFO",
                "instrumenttype": "OPTIDX",
                "expiry": "08DEC2026",
                "strike": "2610000.000000",
            },
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "master.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            with self.assertRaisesRegex(InstrumentMasterError, "lacks a CE or PE"):
                InstrumentMaster(path).resolve_nifty_options(
                    expiry=date(2026, 12, 8)
                )

    def test_existing_option_snapshot_gets_conservative_availability_and_backup(self) -> None:
        rows = pd.DataFrame(
            {
                "snapshot_id": ["snap", "snap"],
                "symbol_token": ["1", "2"],
                "source_timestamp": [
                    "2025-01-02T09:19:00+05:30",
                    "2025-01-02T09:19:35+05:30",
                ],
                "capture_completed_at": [
                    "2025-01-02T09:19:30+05:30",
                    "2025-01-02T09:19:30+05:30",
                ],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "options.csv"
            rows.to_csv(path, index=False)
            result = ensure_options_availability_timestamp(path)
            saved = pd.read_csv(path)
            repeated = ensure_options_availability_timestamp(path)
            backup_exists = Path(result["backup_path"]).exists()
        self.assertEqual(result["status"], "migrated")
        self.assertTrue(backup_exists)
        self.assertEqual(
            saved["data_available_at"].unique().tolist(),
            ["2025-01-02T09:19:35+05:30"],
        )
        self.assertEqual(repeated["status"], "already_present")

    def test_early_option_availability_is_advanced_to_actual_snapshot_completion(self) -> None:
        rows = pd.DataFrame(
            {
                "snapshot_id": ["snap", "snap"],
                "symbol_token": ["1", "2"],
                "source_timestamp": [
                    "2025-01-02T09:19:10+05:30",
                    "2025-01-02T09:19:20+05:30",
                ],
                "retrieved_at": [
                    "2025-01-02T09:19:25+05:30",
                    "2025-01-02T09:19:35+05:30",
                ],
                "capture_completed_at": [
                    "2025-01-02T09:19:30+05:30",
                    "2025-01-02T09:19:30+05:30",
                ],
                "underlying_source_timestamp": [
                    "2025-01-02T09:19:20+05:30",
                    "2025-01-02T09:19:20+05:30",
                ],
                "underlying_retrieved_at": [
                    "2025-01-02T09:19:28+05:30",
                    "2025-01-02T09:19:28+05:30",
                ],
                "data_available_at": [
                    "2025-01-02T09:19:00+05:30",
                    "2025-01-02T09:19:32+05:30",
                ],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "options.csv"
            rows.to_csv(path, index=False)
            result = ensure_options_availability_timestamp(path)
            saved = pd.read_csv(path)
            backup_exists = Path(result["backup_path"]).exists()

        self.assertEqual(result["status"], "migrated")
        self.assertTrue(backup_exists)
        self.assertEqual(
            saved["data_available_at"].unique().tolist(),
            ["2025-01-02T09:19:35+05:30"],
        )


if __name__ == "__main__":
    unittest.main()
