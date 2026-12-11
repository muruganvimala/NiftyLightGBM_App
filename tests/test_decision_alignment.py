from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from src.features.decision_alignment import (
    DecisionTimePolicy,
    assert_no_lookahead,
    build_decision_table,
    summarize_decision_table,
)
from src.features.availability import AvailabilityPolicy
from src.features.derivatives_features import (
    align_options_features,
    build_futures_features,
)

TZ = "Asia/Kolkata"
DAY = "2025-01-02"
FIVE = pd.Timedelta(minutes=5)


def ts(clock: str, day: str = DAY) -> pd.Timestamp:
    return pd.Timestamp(f"{day} {clock}", tz=TZ)


def index_frame(
    starts: list[str],
    delay_seconds: float = 8,
    closes: list[float] | None = None,
    day: str = DAY,
) -> pd.DataFrame:
    stamps = [ts(value, day) for value in starts]
    return pd.DataFrame(
        {
            "timestamp": stamps,
            "close": closes or [100.0 + position for position in range(len(stamps))],
            "data_available_at": [
                stamp + FIVE + pd.Timedelta(seconds=delay_seconds) for stamp in stamps
            ],
        }
    )


def futures_frame(
    starts: list[str],
    delay_seconds: float = 9,
    with_oi: bool = False,
) -> pd.DataFrame:
    stamps = [ts(value) for value in starts]
    base = np.arange(len(stamps), dtype=float)
    frame = pd.DataFrame(
        {
            "timestamp": stamps,
            "open": 200.0 + base,
            "high": 202.0 + base,
            "low": 199.0 + base,
            "close": 201.0 + base,
            "volume": 1000.0 + base,
            "contract_token": "58875",
            "data_available_at": [
                stamp + FIVE + pd.Timedelta(seconds=delay_seconds) for stamp in stamps
            ],
        }
    )
    if with_oi:
        frame["open_interest"] = 5000.0 + base * 10
        frame["oi_data_available_at"] = frame["data_available_at"]
    return frame


def oi_frame(starts: list[str], delay_seconds: float = 9) -> pd.DataFrame:
    stamps = [ts(value) for value in starts]
    return pd.DataFrame(
        {
            "timestamp": stamps,
            "open_interest": 5000.0 + np.arange(len(stamps)) * 10,
            "contract_token": "58875",
            "data_available_at": [
                stamp + FIVE + pd.Timedelta(seconds=delay_seconds) for stamp in stamps
            ],
        }
    )


def snapshot_frame(
    available: pd.Timestamp,
    oldest_feed_age_seconds: float = 10,
    snapshot_id: str = "snap",
    expected: int = 4,
) -> pd.DataFrame:
    rows = []
    for number, (kind, strike) in enumerate(
        [("CE", 100.0), ("CE", 200.0), ("PE", 100.0), ("PE", 200.0)]
    ):
        rows.append(
            {
                "snapshot_id": snapshot_id,
                "symbol_token": str(number),
                "expiry": "2025-01-09",
                "strike": strike,
                "option_type": kind,
                "expected_contract_count": expected,
                "source_timestamp": available
                - pd.Timedelta(seconds=oldest_feed_age_seconds - number),
                "retrieved_at": available - pd.Timedelta(seconds=3),
                "capture_completed_at": available,
                "data_available_at": available,
                "underlying_price": 150.0,
                "underlying_source_timestamp": available - pd.Timedelta(seconds=5),
                "underlying_retrieved_at": available - pd.Timedelta(seconds=3),
                "open_interest": 1000.0 + number,
            }
        )
    return pd.DataFrame(rows)


class DecisionTimePolicyTests(unittest.TestCase):
    def test_index_candle_retrieved_seconds_after_close_sets_decision_time(self) -> None:
        table = build_decision_table(index_frame(["10:00", "10:05"]))
        row = table.loc[ts("10:00")]
        self.assertEqual(row["decision_time_index"], ts("10:05:08"))
        self.assertTrue(row["usable_index"])
        self.assertEqual(row["target_candle_timestamp"], ts("10:05"))

    def test_documented_example_uses_latest_available_observation(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"], delay_seconds=9),
            oi_frame(["10:00", "10:05"], delay_seconds=9),
            snapshot_frame(ts("10:05:10")),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["decision_time_index"], ts("10:05:08"))
        self.assertEqual(row["decision_time_futures"], ts("10:05:09"))
        self.assertEqual(row["decision_time_futures_oi"], ts("10:05:09"))
        self.assertEqual(row["decision_time_full"], ts("10:05:10"))
        self.assertTrue(row["usable_full"])

    def test_futures_before_decision_time_is_used(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"], delay_seconds=20),
            futures_frame(["10:00", "10:05"], delay_seconds=9),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["decision_time_futures"], ts("10:05:20"))
        self.assertEqual(row["futures_available_at"], ts("10:05:09"))
        self.assertTrue(row["usable_futures"])

    def test_futures_after_delay_limit_is_excluded_not_used(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"], delay_seconds=200),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["futures_exclusion_reason"], "futures_stale")
        self.assertTrue(pd.isna(row["futures_available_at"]))
        self.assertTrue(pd.isna(row["decision_time_futures"]))
        self.assertFalse(row["usable_futures"])
        self.assertTrue(row["usable_index"])
        self.assertEqual(row["decision_time_index"], ts("10:05:08"))

    def test_stale_futures_just_over_limit(self) -> None:
        policy = DecisionTimePolicy(max_futures_delay=pd.Timedelta(seconds=30))
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"], delay_seconds=31),
            policy=policy,
        )
        self.assertEqual(
            table.loc[ts("10:00"), "futures_exclusion_reason"], "futures_stale"
        )

    def test_options_snapshot_before_decision_time_is_used(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"]),
            oi_frame(["10:00", "10:05"]),
            snapshot_frame(ts("10:04:50")),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["options_available_at"], ts("10:04:50"))
        self.assertEqual(row["decision_time_full"], ts("10:05:09"))
        self.assertTrue(row["usable_full"])

    def test_options_snapshot_after_wait_window_is_not_used(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"]),
            oi_frame(["10:00", "10:05"]),
            snapshot_frame(ts("10:07:00")),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["options_exclusion_reason"], "options_missing")
        self.assertTrue(pd.isna(row["options_available_at"]))
        self.assertFalse(row["usable_full"])
        self.assertTrue(row["usable_futures_oi"])

    def test_stale_options_snapshot_is_rejected(self) -> None:
        # Snapshot feed is 290s old at capture (inside limit) but the decision
        # must wait for late futures/OI, making the feed 410s old.
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"], delay_seconds=110),
            oi_frame(["10:00", "10:05"], delay_seconds=110),
            snapshot_frame(ts("10:05:00"), oldest_feed_age_seconds=290),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["options_exclusion_reason"], "options_stale")
        self.assertFalse(row["usable_full"])
        self.assertTrue(row["usable_futures_oi"])

    def test_options_snapshot_too_old_at_capture_is_missing(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"]),
            oi_frame(["10:00", "10:05"]),
            snapshot_frame(ts("10:05:00"), oldest_feed_age_seconds=400),
        )
        self.assertFalse(table.loc[ts("10:00"), "usable_full"])

    def test_incomplete_options_snapshot_is_not_used(self) -> None:
        snapshot = snapshot_frame(ts("10:05:00"), expected=5)
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"]),
            oi_frame(["10:00", "10:05"]),
            snapshot,
        )
        self.assertFalse(table.loc[ts("10:00"), "usable_full"])

    def test_missing_index_candle_prevents_target(self) -> None:
        table = build_decision_table(index_frame(["10:00", "10:10", "10:15"]))
        self.assertNotIn(ts("10:05"), table.index)
        self.assertTrue(pd.isna(table.loc[ts("10:00"), "target"]))
        self.assertFalse(table.loc[ts("10:00"), "usable_index"])
        self.assertTrue(table.loc[ts("10:10"), "usable_index"])

    def test_missing_five_minute_interval_never_labels_across_gap(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05", "10:20", "10:25"])
        )
        self.assertTrue(table.loc[ts("10:05"), ["target"]].isna().all())
        self.assertTrue(table.loc[ts("10:00"), "usable_index"])
        self.assertFalse(table.loc[ts("10:05"), "usable_index"])

    def test_decision_near_market_close_has_no_cross_session_label(self) -> None:
        next_day = index_frame(["09:15"], day="2025-01-03")
        index = pd.concat(
            [index_frame(["15:20", "15:25"]), next_day], ignore_index=True
        )
        table = build_decision_table(index)
        last = table.loc[ts("15:25")]
        self.assertEqual(last["decision_time_index"], ts("15:30:08"))
        self.assertTrue(pd.isna(last["target"]))
        self.assertFalse(last["usable_index"])
        self.assertTrue(table.loc[ts("15:20"), "usable_index"])

    def test_post_session_candle_is_excluded(self) -> None:
        table = build_decision_table(index_frame(["15:25", "15:30"]))
        self.assertEqual(
            table.loc[ts("15:30"), "index_exclusion_reason"],
            "outside_regular_session",
        )
        self.assertTrue(pd.isna(table.loc[ts("15:25"), "target"]))
        self.assertFalse(table.loc[ts("15:25"), "usable_index"])

    def test_nonfinite_or_nonpositive_closes_never_form_targets(self) -> None:
        for bad in (0.0, np.inf, np.nan):
            with self.subTest(close=bad):
                table = build_decision_table(
                    index_frame(["10:00", "10:05", "10:10"], closes=[100.0, bad, 101.0])
                )
                self.assertTrue(table.loc[[ts("10:00"), ts("10:05")], "target"].isna().all())
                self.assertFalse(table.loc[[ts("10:00"), ts("10:05")], "usable_index"].any())

    def test_target_is_the_candle_after_the_latest_completed_candle(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05", "10:10"], closes=[100.0, 101.0, 99.0]),
            sideways_threshold=0.0002,
        )
        self.assertEqual(table.loc[ts("10:00"), "target"], 2)
        self.assertEqual(table.loc[ts("10:00"), "target_candle_timestamp"], ts("10:05"))
        self.assertEqual(table.loc[ts("10:05"), "target"], 0)
        self.assertEqual(table.loc[ts("10:05"), "target_candle_timestamp"], ts("10:10"))
        self.assertGreaterEqual(
            table.loc[ts("10:00"), "target_candle_timestamp"],
            table.loc[ts("10:00"), "candle_end"],
        )

    def test_retroactive_batch_is_superseded_and_unusable(self) -> None:
        index = index_frame(["10:00", "10:05", "10:10"])
        index["data_available_at"] = ts("12:00")
        table = build_decision_table(index)
        self.assertFalse(table.loc[ts("10:00"), "usable_index"])
        self.assertTrue(pd.isna(table.loc[ts("10:00"), "decision_time_index"]))
        self.assertEqual(
            table.loc[ts("10:00"), "index_exclusion_reason"], "index_stale"
        )

    def test_late_next_candle_does_not_supersede_when_decision_is_earlier(self) -> None:
        table = build_decision_table(index_frame(["10:00", "10:05", "10:10"]))
        self.assertFalse(table.loc[ts("10:00"), "superseded_index"])

    def test_decision_cannot_follow_target_close_even_if_next_data_is_late(self) -> None:
        policy = DecisionTimePolicy(max_index_delay=pd.Timedelta(minutes=10))
        for decision_time, expected in (("10:09:59", True), ("10:10:00", False), ("10:10:30", False)):
            with self.subTest(decision_time=decision_time):
                candles = index_frame(["10:00", "10:05"])
                candles.loc[0, "data_available_at"] = ts(decision_time)
                candles.loc[1, "data_available_at"] = ts("10:11:00")
                row = build_decision_table(candles, policy=policy).loc[ts("10:00")]
                self.assertEqual(row["usable_index"], expected)
                self.assertEqual(row["superseded_index"], not expected)

    def test_historical_rows_without_availability_are_not_usable(self) -> None:
        index = index_frame(["10:00", "10:05"]).drop(columns="data_available_at")
        table = build_decision_table(index)
        self.assertTrue(
            table["index_exclusion_reason"].eq("no_availability_metadata").all()
        )
        self.assertFalse(table["usable_index"].any())

    def test_historical_assumption_is_explicit_and_never_reported_as_arrival(self) -> None:
        index = index_frame(["10:00", "10:05"]).drop(columns="data_available_at")
        availability = AvailabilityPolicy("historical_assume_close", pd.Timedelta(seconds=30))
        table = build_decision_table(index, availability_policy=availability)
        self.assertEqual(table.loc[ts("10:00"), "decision_time_index"], ts("10:05:30"))
        self.assertTrue(table.loc[ts("10:00"), "usable_index"])
        self.assertTrue(table["index_available_at"].isna().all())
        self.assertTrue(table["target_available_at"].isna().all())
        self.assertEqual(table.loc[ts("10:00"), "target_candle_close_time"], ts("10:10"))
        self.assertTrue(table["index_availability_basis"].eq("historical_assumption").all())
        live = index.assign(data_available_at=pd.NaT)
        result = build_decision_table(live, availability_policy=availability)
        self.assertFalse(result["usable_index"].any())
        self.assertTrue(result["index_availability_basis"].eq("recorded").all())
        with self.assertRaises(ValueError):
            AvailabilityPolicy("historical_assume_close", pd.Timedelta(seconds=-1))

    def test_target_ohlc_validation_and_recorded_availability(self) -> None:
        candles = index_frame(["10:00", "10:05"])
        candles["open"] = candles["close"]
        candles["high"] = candles["close"] + 1
        candles["low"] = candles["close"] - 1
        table = build_decision_table(candles)
        self.assertEqual(table.loc[ts("10:00"), "target_available_at"], ts("10:10:08"))
        candles.loc[1, "high"] = candles.loc[1, "close"] - 1
        with self.assertRaisesRegex(ValueError, "invalid OHLC"):
            build_decision_table(candles)
        with self.assertRaisesRegex(ValueError, "incomplete or invalid OHLC"):
            build_decision_table(candles.drop(columns="low"))

    def test_availability_before_completion_is_rejected(self) -> None:
        index = index_frame(["10:00", "10:05"])
        index.loc[0, "data_available_at"] = ts("10:04:59")
        with self.assertRaisesRegex(ValueError, "before its candle is complete"):
            build_decision_table(index)

    def test_no_lookahead_assertion_detects_tampering(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05"]),
            futures_frame(["10:00", "10:05"]),
        )
        assert_no_lookahead(table)
        table.loc[ts("10:00"), "futures_available_at"] = ts("11:00")
        with self.assertRaises(AssertionError):
            assert_no_lookahead(table)

    def test_decisions_never_precede_any_used_observation(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05", "10:10"], delay_seconds=15),
            futures_frame(["10:00", "10:05", "10:10"], delay_seconds=40),
            oi_frame(["10:00", "10:05", "10:10"], delay_seconds=25),
            snapshot_frame(ts("10:05:30")),
        )
        row = table.loc[ts("10:00")]
        self.assertEqual(row["decision_time_full"], ts("10:05:40"))
        for column in ("index_available_at", "futures_available_at", "oi_available_at"):
            self.assertLessEqual(row[column], row["decision_time_full"])

    def test_summary_counts_tiers_and_reasons(self) -> None:
        table = build_decision_table(
            index_frame(["10:00", "10:05", "10:10"]),
            futures_frame(["10:00", "10:05"], delay_seconds=9),
        )
        summary = summarize_decision_table(table)
        self.assertEqual(summary["total_index_timestamps"], 3)
        self.assertEqual(summary["usable_index"], 2)
        self.assertEqual(summary["usable_futures"], 2)
        self.assertEqual(summary["futures_exclusion_reason"], {"futures_missing": 1})

    def test_invalid_policy_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            DecisionTimePolicy(max_index_delay=pd.Timedelta(0))

    def test_options_wait_is_bounded(self) -> None:
        with self.assertRaises(ValueError):
            DecisionTimePolicy(options_max_wait=pd.Timedelta(minutes=10))
        with self.assertRaises(ValueError):
            DecisionTimePolicy(options_max_wait=pd.Timedelta(seconds=-1))


class DecisionTimeFeatureIntegrationTests(unittest.TestCase):
    def test_futures_features_use_policy_decision_time(self) -> None:
        starts = ["10:00", "10:05", "10:10"]
        index = index_frame(starts)
        futures = futures_frame(starts, delay_seconds=9)
        table = build_decision_table(index, futures)
        by_candle_end = build_futures_features(index, futures)
        with_policy = build_futures_features(
            index, futures, decision_times=table["decision_time_futures"]
        )
        self.assertTrue(pd.isna(by_candle_end.loc[ts("10:05"), "futures_return_1"]))
        self.assertTrue(pd.isna(with_policy.loc[ts("10:00"), "futures_return_1"]))
        self.assertTrue(with_policy.loc[ts("10:05"), "futures_return_1"] > 0)

    def test_futures_features_require_exact_candle_match(self) -> None:
        index = index_frame(["10:00", "10:05"])
        futures = futures_frame(["10:00"], delay_seconds=9)
        decisions = pd.Series(
            [ts("10:05:08"), ts("10:10:08")], index=index["timestamp"]
        )
        result = build_futures_features(index, futures, decision_times=decisions)
        self.assertTrue(result.loc[ts("10:05")].isna().all())

    def test_decision_before_candle_end_is_rejected(self) -> None:
        index = index_frame(["10:00"])
        decisions = pd.Series([ts("10:04")], index=index["timestamp"])
        with self.assertRaisesRegex(ValueError, "cannot precede"):
            build_futures_features(index, futures_frame(["10:00"]), decision_times=decisions)

    def test_options_features_follow_policy_decision_time(self) -> None:
        index = index_frame(["10:00", "10:05"])
        snapshot = snapshot_frame(ts("10:05:10"))
        default = align_options_features(index, snapshot)
        self.assertTrue(default.loc[ts("10:00")].isna().all())
        decisions = pd.Series(
            [ts("10:05:10"), ts("10:10:10")], index=index["timestamp"]
        )
        aligned = align_options_features(index, snapshot, decision_times=decisions)
        self.assertTrue(aligned.loc[ts("10:00"), "option_oi_pcr"] > 0)

    def test_options_after_decision_time_are_not_attached(self) -> None:
        index = index_frame(["10:00"])
        snapshot = snapshot_frame(ts("10:05:30"))
        decisions = pd.Series([ts("10:05:10")], index=index["timestamp"])
        aligned = align_options_features(index, snapshot, decision_times=decisions)
        self.assertTrue(aligned.isna().all().all())


if __name__ == "__main__":
    unittest.main()
