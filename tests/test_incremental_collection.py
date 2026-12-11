"""Offline tests for checkpoint-based incremental candle collection."""

import dataclasses
import inspect
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

import src.angel.derivatives_data as dd
import src.angel.index_data as index_module
from src.angel.angel_client import AngelAPIError, AngelClient, ReadOnlyMarketDataAPI
from src.angel.historical_data import HistoricalDataFetcher
from src.angel.incremental import (
    checkpoint_is_current,
    incremental_from_time,
    latest_completed_candle_start,
    persisted_checkpoint,
)
from src.angel.index_data import IST, ProspectiveIndexCandleCollector
from src.utils.trading_calendar import TradingCalendar
from tests.test_trading_calendar import wide_synthetic_calendar

DAY = date(2026, 12, 10)
RATE_TEXT = "b'Access denied because of exceeding access rate'"


def at(hhmm: str, seconds: int = 0) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime(2026, 12, 10, hour, minute, seconds, tzinfo=IST)


def candle_starts(first: str, last: str) -> list[pd.Timestamp]:
    return list(pd.date_range(pd.Timestamp(at(first)), pd.Timestamp(at(last)), freq="5min"))


def indexed_by_time(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame.index = pd.DatetimeIndex(
        pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(IST)
    )
    return frame


class FakeSDK:
    """Serves candles with ts >= fromdate and records every request."""

    def __init__(self) -> None:
        self.universe: list[pd.Timestamp] = []
        self.oi_universe: list[pd.Timestamp] = []
        self.candle_params: list[dict[str, str]] = []
        self.oi_params: list[dict[str, str]] = []
        self.error: Exception | None = None
        self.utc_labels = False

    @staticmethod
    def _from(params: dict[str, str]) -> pd.Timestamp:
        return pd.Timestamp(params["fromdate"], tz=IST)

    def getCandleData(self, params: dict[str, str]) -> dict[str, object]:
        self.candle_params.append(dict(params))
        if self.error:
            raise self.error
        rows = []
        for ts in sorted(self.universe):
            if ts >= self._from(params):
                base = 26000.0 + ts.hour * 60 + ts.minute
                label = ts.tz_convert("UTC") if self.utc_labels else ts
                rows.append([label.isoformat(), base, base + 10, base - 10, base + 5, 100.0])
        return {"status": True, "data": rows}

    def getOIData(self, params: dict[str, str]) -> dict[str, object]:
        self.oi_params.append(dict(params))
        return {
            "status": True,
            "data": [
                {"time": ts.isoformat(), "oi": 1000 + ts.minute}
                for ts in sorted(self.oi_universe)
                if ts >= self._from(params)
            ],
        }


def make_client(sdk: FakeSDK, retries: int = 3) -> AngelClient:
    client = AngelClient(max_retries=retries)
    client._client = sdk
    client._market_data_api = ReadOnlyMarketDataAPI(sdk)
    return client


class IndexMaster:
    @staticmethod
    def resolve_nifty_index() -> dict[str, str]:
        return {"token": "26000", "symbol": "NIFTY", "exchange": "NSE", "instrument_type": "AMXIDX"}


class IndexScenario:
    """Index collector wired to the real fetcher/client against a fake SDK."""

    def __init__(self, directory: str, sdk: FakeSDK, retries: int = 3) -> None:
        self.directory = directory
        self.sdk = sdk
        self.now = at("09:20", 10)
        self.client = make_client(sdk, retries)
        self.path = Path(directory) / "index" / "nifty_5min_prospective.csv"

    def collector(self) -> ProspectiveIndexCandleCollector:
        # 2026-12-10 lies outside the verified calendar's coverage; these tests cover
        # checkpoint behaviour, so they use an explicit weekday-rule calendar.
        return ProspectiveIndexCandleCollector(
            client=self.client,
            master=IndexMaster(),
            storage_path=self.path,
            quality_path=Path(self.directory) / "quality.json",
            clock=lambda: self.now,
            calendar=TradingCalendar.weekday_rule(),
        )

    def run(self, when: datetime) -> dict[str, object]:
        self.now = when
        with patch("src.angel.angel_client.time.sleep"):
            return self.collector().collect()

    def rows(self) -> pd.DataFrame:
        return pd.read_csv(self.path, dtype=str)

    def by_time(self) -> pd.DataFrame:
        return indexed_by_time(self.rows())


class CheckpointHelperTests(unittest.TestCase):
    def test_latest_completed_candle(self) -> None:
        self.assertEqual(latest_completed_candle_start(at("10:05", 8)), pd.Timestamp(at("10:00")))
        self.assertIsNone(latest_completed_candle_start(at("09:19")))
        self.assertEqual(latest_completed_candle_start(at("15:40")), pd.Timestamp(at("15:25")))

    def test_utc_clock_is_converted_to_ist(self) -> None:
        utc_now = at("10:05", 8).astimezone(timezone.utc)
        self.assertEqual(latest_completed_candle_start(utc_now), pd.Timestamp(at("10:00")))

    def test_from_time_applies_overlap_and_clamps_to_open(self) -> None:
        self.assertIsNone(incremental_from_time(None))
        self.assertEqual(incremental_from_time(pd.Timestamp(at("10:00")), 2), time(9, 50))
        self.assertEqual(incremental_from_time(pd.Timestamp(at("09:20")), 3), time(9, 15))
        with self.assertRaises(ValueError):
            incremental_from_time(pd.Timestamp(at("10:00")), 0)

    def test_checkpoint_ignores_other_dates_and_contracts_and_bad_files(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "f.csv"
            path.write_text(
                "timestamp,contract_token\n"
                "2026-12-09T15:25:00+05:30,1\n"
                "2026-12-10T10:00:00+05:30,1\n"
                "2026-12-10T10:30:00+05:30,2\n",
                encoding="utf-8",
            )
            self.assertEqual(
                persisted_checkpoint(path, DAY, "contract_token", "1"),
                pd.Timestamp(at("10:00")),
            )
            self.assertIsNone(persisted_checkpoint(path, date(2026, 12, 11), "contract_token", "1"))
            path.write_text("garbage\nnot,a,csv", encoding="utf-8")
            self.assertIsNone(persisted_checkpoint(path, DAY))
            self.assertIsNone(persisted_checkpoint(Path(directory) / "missing.csv", DAY))

    def test_checkpoint_current_only_when_latest_closed_candle_saved(self) -> None:
        self.assertTrue(checkpoint_is_current(pd.Timestamp(at("10:00")), at("10:05", 8)))
        self.assertFalse(checkpoint_is_current(pd.Timestamp(at("09:55")), at("10:05", 8)))
        self.assertFalse(checkpoint_is_current(None, at("10:05", 8)))

    def test_fetcher_rejects_from_time_outside_session_or_multi_day(self) -> None:
        fetcher = HistoricalDataFetcher(make_client(FakeSDK()))
        with self.assertRaises(ValueError):
            fetcher.fetch("26000", DAY, DAY, from_time=time(9, 0))
        with self.assertRaises(ValueError):
            fetcher.fetch("26000", DAY, DAY + timedelta(days=1), from_time=time(10, 0))


class IndexIncrementalTests(unittest.TestCase):
    def test_first_collection_requests_full_session_without_checkpoint(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "09:55")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            result = scenario.run(at("10:00", 10))
            self.assertEqual(result["request_mode"], "full_session")
            self.assertEqual(sdk.candle_params[0]["fromdate"], "2026-12-10 09:15")
            self.assertEqual(sdk.candle_params[0]["todate"], "2026-12-10 15:30")
            self.assertEqual(result["rows_saved"], 9)

    def test_subsequent_cycle_requests_small_overlapping_window(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "09:55")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:00", 10))
            sdk.universe = candle_starts("09:15", "10:05")  # 10:05 is still forming
            sdk.candle_params.clear()
            result = scenario.run(at("10:05", 10))
            self.assertEqual(sdk.candle_params[0]["fromdate"], "2026-12-10 09:45")
            self.assertEqual(result["request_mode"], "incremental")
            self.assertEqual(result["rows_saved"], 1)
            self.assertEqual(result["overlaps"], 3)
            self.assertEqual(result["incomplete_candles_rejected"], 1)
            self.assertEqual(len(scenario.rows()), 10)

    def test_overlap_rows_keep_their_original_availability(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:00", 10))
            scenario.run(at("10:05", 10))
            rows = scenario.by_time()
            old = rows.loc[pd.Timestamp(at("09:55"))]
            new = rows.loc[pd.Timestamp(at("10:00"))]
            self.assertEqual(pd.Timestamp(old["retrieved_at"]), pd.Timestamp(at("10:00", 10)))
            self.assertEqual(pd.Timestamp(old["data_available_at"]), pd.Timestamp(at("10:00", 10)))
            self.assertEqual(pd.Timestamp(new["data_available_at"]), pd.Timestamp(at("10:05", 10)))

    def test_current_checkpoint_skips_request_and_is_idempotent(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            before = scenario.path.read_bytes()
            calls = len(sdk.candle_params)
            result = scenario.run(at("10:05", 40))
            self.assertEqual(result["request_mode"], "skipped_checkpoint_current")
            self.assertEqual(result["api_requests_made"], 0)
            self.assertEqual(len(sdk.candle_params), calls)
            self.assertEqual(scenario.path.read_bytes(), before)

    def test_duplicate_responses_are_not_saved_when_incremental_disabled(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        disabled = dataclasses.replace(index_module.settings, incremental_collection_enabled=False)
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            with patch.object(index_module, "settings", disabled):
                result = scenario.run(at("10:05", 40))
            self.assertEqual(sdk.candle_params[-1]["fromdate"], "2026-12-10 09:15")
            self.assertEqual(result["rows_saved"], 0)
            self.assertEqual(result["overlaps"], 10)
            self.assertEqual(len(scenario.rows()), 10)

    def test_delayed_candle_gets_its_actual_late_availability(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            sdk.universe += candle_starts("10:05", "10:05")
            late = scenario.run(at("10:10", 10))  # 10:05 candle absent: provider delay
            self.assertEqual(late["status"], "completed" if not late["missing_intervals"] else "partial")
            sdk.universe = candle_starts("09:15", "10:10")
            scenario.run(at("10:15", 10))
            row = scenario.by_time().loc[pd.Timestamp(at("10:05"))]
            self.assertGreaterEqual(
                pd.Timestamp(row["data_available_at"]),
                pd.Timestamp(at("10:10", 10)),
            )

    def test_missing_interval_is_reported_not_fabricated(self) -> None:
        sdk = FakeSDK()
        sdk.universe = [ts for ts in candle_starts("09:15", "10:00") if ts != pd.Timestamp(at("09:40"))]
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            result = scenario.run(at("10:05", 10))
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["missing_intervals"], ["2026-12-10T09:40:00+05:30"])
            self.assertEqual(len(scenario.rows()), 9)

    def test_gap_after_missed_slot_is_covered_by_one_bounded_request(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "09:55")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:00", 10))
            sdk.universe = candle_starts("09:15", "10:15")
            sdk.candle_params.clear()
            result = scenario.run(at("10:20", 10))  # 10:05 and 10:10 slots missed
            self.assertEqual(len(sdk.candle_params), 1)
            self.assertEqual(result["rows_saved"], 4)
            self.assertEqual(result["missing_intervals"], [])
            rows = scenario.by_time()
            self.assertEqual(
                pd.Timestamp(rows.loc[pd.Timestamp(at("10:05")), "data_available_at"]),
                pd.Timestamp(at("10:20", 10)),
            )

    def test_restart_recovers_checkpoint_from_persisted_file(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            first = IndexScenario(directory, sdk)
            first.run(at("10:05", 10))
            sdk.universe = candle_starts("09:15", "10:05")
            sdk.candle_params.clear()
            restarted = IndexScenario(directory, sdk)
            result = restarted.run(at("10:10", 10))
            self.assertEqual(sdk.candle_params[0]["fromdate"], "2026-12-10 09:50")
            self.assertEqual(result["rows_saved"], 1)

    def test_new_trading_day_starts_with_full_session_request(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            next_day = pd.date_range("2026-12-11 09:15", "2026-12-11 09:55", freq="5min", tz=IST)
            sdk.universe = list(next_day)
            sdk.candle_params.clear()
            result = scenario.run(datetime(2026, 12, 11, 10, 0, 10, tzinfo=IST))
            self.assertEqual(result["request_mode"], "full_session")
            self.assertEqual(sdk.candle_params[0]["fromdate"], "2026-12-11 09:15")

    def test_api_failure_does_not_advance_checkpoint_or_touch_data(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            before = scenario.path.read_bytes()
            sdk.universe = candle_starts("09:15", "10:05")
            sdk.error = Exception(RATE_TEXT)
            with self.assertRaises(AngelAPIError):
                scenario.run(at("10:10", 10))
            self.assertEqual(scenario.path.read_bytes(), before)
            self.assertEqual(
                persisted_checkpoint(scenario.path, DAY), pd.Timestamp(at("10:00"))
            )

    def test_rate_limit_retries_stay_bounded_for_incremental_request(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk, retries=3)
            scenario.run(at("10:05", 10))
            sdk.candle_params.clear()
            sdk.error = Exception(RATE_TEXT)
            with self.assertRaises(AngelAPIError) as caught:
                scenario.run(at("10:10", 10))
            self.assertEqual(len(sdk.candle_params), 4)  # 1 try + 3 bounded retries
            self.assertEqual(caught.exception.diagnostic["retry_reason"], "provider_rate_limit")
            self.assertEqual(
                caught.exception.diagnostic["request_parameters"]["fromdate"],
                "2026-12-10 09:50",
            )

    def test_utc_labelled_response_and_clock_are_stored_as_ist(self) -> None:
        sdk = FakeSDK()
        sdk.utc_labels = True
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            result = scenario.run(at("10:05", 10).astimezone(timezone.utc))
            self.assertEqual(result["rows_saved"], 10)
            rows = scenario.rows()
            self.assertTrue(rows["timestamp"].str.endswith("+05:30").all())
            self.assertEqual(rows["timestamp"].iloc[0], "2026-12-10 09:15:00+05:30")

    def test_checkpoint_skip_does_not_mark_historical_rows_as_live(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        with TemporaryDirectory() as directory:
            scenario = IndexScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            rows = scenario.rows()
            available = pd.to_datetime(rows["data_available_at"])
            starts = pd.to_datetime(rows["timestamp"])
            self.assertTrue((available >= starts + pd.Timedelta(minutes=5)).all())
            self.assertEqual(set(rows["retrieved_at"]), {"2026-12-10T10:05:10+05:30"})


class FuturesScenario:
    def __init__(self, directory: str, sdk: FakeSDK) -> None:
        self.directory = directory
        self.sdk = sdk
        self.now = at("10:05", 10)
        self.client = make_client(sdk)
        self.price_path = Path(directory) / "futures.csv"
        self.oi_path = Path(directory) / "oi.csv"

    def run(self, when: datetime) -> dict[str, object]:
        outer = self

        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):  # type: ignore[override]
                return outer.now if tz is None else outer.now.astimezone(tz)

        class Master:
            @staticmethod
            def resolve_nifty_future(expiry, refresh=False):  # noqa: ANN001
                return {
                    "token": "123",
                    "symbol": "NIFTY30DEC26FUT",
                    "exchange": "NFO",
                    "instrument_type": "FUTIDX",
                    "expiry": "2026-12-29",
                }

        self.now = when
        with (
            patch.object(dd, "FUTURES_PRICE_PATH", self.price_path),
            patch.object(dd, "FUTURES_OI_PATH", self.oi_path),
            patch.object(dd, "datetime", Frozen),
            patch.object(dd, "ensure_futures_availability_timestamps"),
            patch.object(dd, "_update_quality_report"),
            patch("src.angel.angel_client.time.sleep"),
        ):
            return dd.DerivativesDataCollector(
                self.client, Master(), calendar=wide_synthetic_calendar()
            ).fetch_futures(
                DAY, DAY, prospective=True
            )


class FuturesIncrementalTests(unittest.TestCase):
    def test_price_and_oi_use_incremental_windows_and_skip_when_current(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        sdk.oi_universe = list(sdk.universe)
        with TemporaryDirectory() as directory:
            scenario = FuturesScenario(directory, sdk)
            first = scenario.run(at("10:05", 10))
            self.assertEqual(first["request_mode"], "full_session")
            self.assertEqual(sdk.candle_params[0]["fromdate"], "2026-12-10 09:15")
            sdk.universe = candle_starts("09:15", "10:05")
            sdk.oi_universe = list(sdk.universe)
            second = scenario.run(at("10:10", 10))
            self.assertEqual(second["request_mode"], "incremental")
            self.assertEqual(sdk.candle_params[1]["fromdate"], "2026-12-10 09:50")
            self.assertEqual(sdk.oi_params[1]["fromdate"], "2026-12-10 09:50")
            self.assertEqual(second["price_rows_received"], 4)
            self.assertEqual(second["price_overlaps"], 3)
            self.assertEqual(second["oi_overlaps"], 3)
            calls = (len(sdk.candle_params), len(sdk.oi_params))
            third = scenario.run(at("10:10", 40))
            self.assertEqual(third["request_mode"], "skipped_checkpoint_current")
            self.assertEqual(third["api_requests_made"], 0)
            self.assertEqual((len(sdk.candle_params), len(sdk.oi_params)), calls)

    def test_lagging_oi_widens_only_the_oi_window(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        sdk.oi_universe = candle_starts("09:15", "09:55")  # OI for 10:00 not yet published
        with TemporaryDirectory() as directory:
            scenario = FuturesScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            sdk.universe = candle_starts("09:15", "10:05")
            sdk.oi_universe = candle_starts("09:15", "10:05")
            result = scenario.run(at("10:10", 10))
            self.assertEqual(sdk.candle_params[1]["fromdate"], "2026-12-10 09:50")
            self.assertEqual(sdk.oi_params[1]["fromdate"], "2026-12-10 09:45")
            self.assertEqual(result["oi_rows_received"], 5)
            oi = indexed_by_time(pd.read_csv(scenario.oi_path, dtype=str))
            self.assertEqual(len(oi), 11)
            self.assertEqual(
                pd.Timestamp(oi.loc[pd.Timestamp(at("10:00")), "data_available_at"]),
                pd.Timestamp(at("10:10", 10)),
            )

    def test_futures_overlap_keeps_original_availability(self) -> None:
        sdk = FakeSDK()
        sdk.universe = candle_starts("09:15", "10:00")
        sdk.oi_universe = list(sdk.universe)
        with TemporaryDirectory() as directory:
            scenario = FuturesScenario(directory, sdk)
            scenario.run(at("10:05", 10))
            sdk.universe = candle_starts("09:15", "10:05")
            sdk.oi_universe = list(sdk.universe)
            scenario.run(at("10:10", 10))
            prices = indexed_by_time(pd.read_csv(scenario.price_path, dtype=str))
            self.assertEqual(
                pd.Timestamp(prices.loc[pd.Timestamp(at("09:55")), "data_available_at"]),
                pd.Timestamp(at("10:05", 10)),
            )
            self.assertEqual(len(prices), 11)


class OptionsUnchangedTests(unittest.TestCase):
    def test_options_snapshot_has_no_incremental_or_checkpoint_logic(self) -> None:
        source = inspect.getsource(dd.DerivativesDataCollector.snapshot_options)
        for forbidden in ("checkpoint", "from_time", "incremental"):
            self.assertNotIn(forbidden, source)
        self.assertIn("validate_snapshot_timestamps", source)
        self.assertIn("_add_previous_snapshot_oi_changes", source)
        self.assertIn("Options snapshot is incomplete", source)


if __name__ == "__main__":
    unittest.main()
