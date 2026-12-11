"""Stage 0 availability gate for the 75-feature v1 model (offline)."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from src.features.feature_builder import FeatureBuilder
from src.prediction.predict import predict_latest
from src.training.model_manager import ModelManager
from src.utils.validators import contiguous_block_length

IST = "Asia/Kolkata"


class _Classifier:
    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return np.full(len(features), 2, dtype=int)

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        return np.tile(np.array([[0.1, 0.2, 0.7]]), (len(features), 1))


def candles_between(
    start: str, end: str, skip: tuple[str, ...] = ()
) -> pd.DataFrame:
    index = pd.date_range(start, end, freq="5min", tz=IST)
    index = index.drop([pd.Timestamp(s, tz=IST) for s in skip])
    rows = len(index)
    close = pd.Series(100 + np.arange(rows) * 0.1 + np.sin(np.arange(rows)))
    return pd.DataFrame(
        {
            "open": (close - 0.03).to_numpy(),
            "high": (close + 0.1).to_numpy(),
            "low": (close - 0.1).to_numpy(),
            "close": close.to_numpy(),
            "volume": np.arange(rows, dtype=float) + 100,
        },
        index=pd.DatetimeIndex(index, name="timestamp"),
    )


class AvailabilityGateTests(unittest.TestCase):
    def _predict(self, candles: pd.DataFrame, now: pd.Timestamp | None = None):
        names = list(FeatureBuilder().build(candles_between(
            "2025-01-02 09:15", "2025-01-02 14:00")).columns)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "m.joblib"
            ModelManager(path).save(_Classifier(), names, [0, 1, 2])
            now = now or candles.index[-1] + pd.Timedelta(minutes=5)
            return predict_latest(candles, path, current_time=now)

    def test_before_window_is_refused_as_warmup(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:15", "2025-01-02 12:00"))
        self.assertFalse(result["available"])
        self.assertEqual(result["reason_code"], "warmup_incomplete")

    def test_first_window_candle_with_50_contiguous_is_eligible(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:15", "2025-01-02 13:20"))
        self.assertEqual(result["prediction"], "UP")
        self.assertEqual(
            result["latest_completed_candle_timestamp"],
            "2025-01-02T13:20:00+05:30",
        )

    def test_49_contiguous_candles_refused(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:20", "2025-01-02 13:20"))
        self.assertFalse(result["available"])
        self.assertEqual(result["reason_code"], "intraday_gap")

    def test_last_window_candle_is_eligible(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:15", "2025-01-02 15:20"))
        self.assertEqual(result["prediction"], "UP")

    def test_after_window_is_refused(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:15", "2025-01-02 15:25"))
        self.assertEqual(result["reason_code"], "outside_model_window")

    def test_missing_intraday_candle_is_refused(self) -> None:
        candles = candles_between(
            "2025-01-02 09:15", "2025-01-02 14:00", skip=("2025-01-02 11:00",)
        )
        result = self._predict(candles)
        self.assertEqual(result["reason_code"], "intraday_gap")

    def test_gap_older_than_fifty_candles_does_not_block(self) -> None:
        candles = candles_between(
            "2025-01-02 09:15", "2025-01-02 14:00", skip=("2025-01-02 09:30",)
        )
        self.assertGreaterEqual(contiguous_block_length(candles.index), 50)
        self.assertEqual(self._predict(candles)["prediction"], "UP")

    def test_previous_session_does_not_count_toward_warmup(self) -> None:
        candles = pd.concat(
            [
                candles_between("2025-01-01 09:15", "2025-01-01 15:25"),
                candles_between("2025-01-02 09:15", "2025-01-02 13:15"),
            ]
        )
        self.assertEqual(self._predict(candles)["reason_code"], "warmup_incomplete")

    def test_stale_feature_row_is_never_substituted(self) -> None:
        candles = candles_between("2025-01-02 09:15", "2025-01-02 14:00")
        candles.iloc[-1, candles.columns.get_loc("close")] = np.nan
        result = self._predict(candles)
        self.assertEqual(result["reason_code"], "feature_row_stale")
        features = FeatureBuilder().build(candles_between("2025-01-02 09:15", "2025-01-02 14:00"))
        from src.utils.validators import assess_v1_availability

        reason = assess_v1_availability(candles.index, features.index[:-1])
        self.assertEqual(reason[0], "feature_row_stale")

    def test_future_incomplete_and_stale_still_raise(self) -> None:
        candles = candles_between("2025-01-02 09:15", "2025-01-02 14:00")
        last = candles.index[-1]
        with self.assertRaisesRegex(ValueError, "future"):
            self._predict(candles, last - pd.Timedelta(minutes=1))
        with self.assertRaisesRegex(ValueError, "not yet complete"):
            self._predict(candles, last + pd.Timedelta(minutes=2))
        with self.assertRaisesRegex(ValueError, "stale"):
            self._predict(candles, last + pd.Timedelta(minutes=30))

    def test_valid_output_keys_unchanged(self) -> None:
        result = self._predict(candles_between("2025-01-02 09:15", "2025-01-02 14:00"))
        self.assertEqual(
            set(result),
            {
                "timestamp",
                "latest_completed_candle_timestamp",
                "prediction",
                "probabilities",
                "probabilities_sum",
                "maximum_probability",
                "sideways_threshold",
            },
        )

    def test_utc_index_is_normalised(self) -> None:
        candles = candles_between("2025-01-02 09:15", "2025-01-02 14:00")
        candles.index = candles.index.tz_convert("UTC")
        self.assertEqual(self._predict(candles)["prediction"], "UP")


if __name__ == "__main__":
    unittest.main()
