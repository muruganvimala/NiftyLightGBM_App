"""Offline tests for the v2 session-context selection."""

from __future__ import annotations

import unittest
from datetime import date

import numpy as np
import pandas as pd

from src.features.session_context import (
    DUPLICATE_OR_UNORDERED,
    INSUFFICIENT_HISTORY,
    MAX_GAP_EXCEEDED,
    NON_TRADING_DAY,
    SESSION_INCOMPLETE,
    SPECIAL_SESSION,
    CURRENT_SESSION_INVALID,
    NO_CURRENT_CANDLES,
    build_session_context,
)

IST = "Asia/Kolkata"


def session(day: str, bars: int = 75, start: str = "09:15") -> pd.DataFrame:
    index = pd.date_range(f"{day} {start}", periods=bars, freq="5min", tz=IST)
    close = 100 + np.arange(bars) * 0.1
    return pd.DataFrame(
        {"open": close, "high": close + 0.1, "low": close - 0.1,
         "close": close, "volume": 1.0},
        index=index,
    )


def stamp(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz=IST)


class SessionContextTests(unittest.TestCase):
    def test_two_previous_complete_sessions_and_separation(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03", 20)]
        )
        result = build_session_context(candles, stamp("2025-01-03 10:50"), holidays="")
        self.assertTrue(result.available)
        self.assertEqual(
            result.context_session_dates, (date(2025, 1, 1), date(2025, 1, 2))
        )
        self.assertEqual(len(result.context), 150)
        self.assertEqual(len(result.current), 20)
        self.assertTrue((result.context.index.date < date(2025, 1, 3)).all())
        self.assertTrue((result.current.index.date == date(2025, 1, 3)).all())

    def test_weekend_transition_is_allowed(self) -> None:
        candles = pd.concat(
            [session("2025-01-02"), session("2025-01-03"), session("2025-01-06", 10)]
        )
        result = build_session_context(candles, stamp("2025-01-06 10:00"), holidays="")
        self.assertTrue(result.available)
        self.assertEqual(result.context_session_dates[-1], date(2025, 1, 3))

    def test_configured_holiday_is_skipped_but_unconfigured_gap_is_rejected(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-03"), session("2025-01-06", 10)]
        )
        ok = build_session_context(
            candles, stamp("2025-01-06 10:00"), holidays="2025-01-02"
        )
        self.assertTrue(ok.available)
        # Same data, holiday not configured: 2025-01-02 is a missing trading day.
        bad = build_session_context(candles, stamp("2025-01-06 10:00"), holidays="")
        self.assertFalse(bad.available)
        self.assertEqual(bad.reason_code, INSUFFICIENT_HISTORY)

    def test_missing_prior_session_candle_rejected(self) -> None:
        broken = session("2025-01-02").drop(stamp("2025-01-02 11:00"))
        candles = pd.concat([session("2025-01-01"), broken, session("2025-01-03", 5)])
        result = build_session_context(candles, stamp("2025-01-03 09:35"), holidays="")
        self.assertEqual(result.reason_code, SESSION_INCOMPLETE)
        self.assertEqual(len(result.context), 0)

    def test_missing_current_session_candle_rejected(self) -> None:
        today = session("2025-01-03", 20).drop(stamp("2025-01-03 09:40"))
        candles = pd.concat([session("2025-01-01"), session("2025-01-02"), today])
        result = build_session_context(candles, stamp("2025-01-03 10:50"), holidays="")
        self.assertEqual(result.reason_code, CURRENT_SESSION_INVALID)

    def test_nonfinite_ohlc_is_rejected_in_prior_and_current_sessions(self) -> None:
        original = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03", 5)]
        )
        for when, reason in (
            ("2025-01-02 11:00", SESSION_INCOMPLETE),
            ("2025-01-03 09:20", CURRENT_SESSION_INVALID),
        ):
            for column, value in (("close", np.nan), ("high", np.inf), ("low", -np.inf)):
                with self.subTest(when=when, column=column):
                    candles = original.copy()
                    candles.loc[stamp(when), column] = value
                    result = build_session_context(candles, stamp("2025-01-03 09:35"), holidays="")
                    self.assertEqual(result.reason_code, reason)
                    self.assertIn("OHLC", result.message)

    def test_invalid_prices_and_ohlc_relationships_are_rejected(self) -> None:
        original = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03", 5)]
        )
        for when, reason in (
            ("2025-01-02 11:00", SESSION_INCOMPLETE),
            ("2025-01-03 09:20", CURRENT_SESSION_INVALID),
        ):
            for column, value in (("open", 0), ("close", -1), ("high", 1), ("low", 1000)):
                with self.subTest(when=when, column=column, value=value):
                    candles = original.copy()
                    candles.loc[stamp(when), column] = value
                    result = build_session_context(candles, stamp("2025-01-03 09:35"), holidays="")
                    self.assertEqual(result.reason_code, reason)
                    self.assertIn("OHLC", result.message)

    def test_current_session_must_start_at_open_and_end_at_decision(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"),
             session("2025-01-03", 10, start="09:20")]
        )
        late_start = build_session_context(
            candles, stamp("2025-01-03 10:05"), holidays=""
        )
        self.assertEqual(late_start.reason_code, CURRENT_SESSION_INVALID)
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03", 10)]
        )
        behind = build_session_context(candles, stamp("2025-01-03 10:30"), holidays="")
        self.assertEqual(behind.reason_code, CURRENT_SESSION_INVALID)

    def test_no_current_candles(self) -> None:
        candles = pd.concat([session("2025-01-01"), session("2025-01-02")])
        result = build_session_context(candles, stamp("2025-01-03 10:00"), holidays="")
        self.assertEqual(result.reason_code, NO_CURRENT_CANDLES)

    def test_short_and_special_sessions_rejected(self) -> None:
        short = pd.concat([session("2025-01-01"), session("2025-01-02", 17),
                           session("2025-01-03", 3)])
        self.assertEqual(
            build_session_context(short, stamp("2025-01-03 09:25"), holidays="").reason_code,
            SESSION_INCOMPLETE,
        )
        full = pd.concat([session("2025-01-01"), session("2025-01-02"),
                          session("2025-01-03", 3)])
        special = build_session_context(
            full, stamp("2025-01-03 09:25"), holidays="", special_sessions="2025-01-02"
        )
        self.assertEqual(special.reason_code, SPECIAL_SESSION)

    def test_duplicate_and_out_of_order_prior_candles_rejected(self) -> None:
        day2 = session("2025-01-02")
        duplicated = pd.concat([day2, day2.iloc[[10]]])
        unordered = pd.concat([day2.iloc[10:], day2.iloc[:10]])
        for prior in (duplicated, unordered):
            candles = pd.concat([session("2025-01-01"), prior, session("2025-01-03", 3)])
            result = build_session_context(
                candles, stamp("2025-01-03 09:25"), holidays=""
            )
            self.assertEqual(result.reason_code, DUPLICATE_OR_UNORDERED)

    def test_duplicate_current_candle_rejected(self) -> None:
        today = session("2025-01-03", 5)
        today = pd.concat([today, today.iloc[[2]]])
        candles = pd.concat([session("2025-01-01"), session("2025-01-02"), today])
        result = build_session_context(candles, stamp("2025-01-03 09:35"), holidays="")
        self.assertEqual(result.reason_code, CURRENT_SESSION_INVALID)

    def test_timezone_handling(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03", 5)]
        )
        utc = candles.copy()
        utc.index = utc.index.tz_convert("UTC")
        result = build_session_context(utc, stamp("2025-01-03 09:35"), holidays="")
        self.assertTrue(result.available)
        self.assertEqual(str(result.current.index.tz), IST)
        naive = candles.copy()
        naive.index = naive.index.tz_localize(None)
        self.assertTrue(
            build_session_context(
                naive, pd.Timestamp("2025-01-03 09:35"), holidays=""
            ).available
        )
        # UTC date rollover must not move IST candles to another session.
        self.assertEqual(result.current_session_date, date(2025, 1, 3))

    def test_insufficient_history(self) -> None:
        candles = pd.concat([session("2025-01-02"), session("2025-01-03", 3)])
        result = build_session_context(candles, stamp("2025-01-03 09:25"), holidays="")
        self.assertEqual(result.reason_code, INSUFFICIENT_HISTORY)

    def test_maximum_calendar_gap_rejected(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-08", 3)]
        )
        holidays = "2025-01-03,2025-01-06,2025-01-07"
        result = build_session_context(
            candles, stamp("2025-01-08 09:25"), holidays=holidays, max_gap_days=5
        )
        self.assertEqual(result.reason_code, MAX_GAP_EXCEEDED)
        allowed = build_session_context(
            candles, stamp("2025-01-08 09:25"), holidays=holidays, max_gap_days=6
        )
        self.assertTrue(allowed.available)

    def test_future_candles_never_enter_context_or_current(self) -> None:
        candles = pd.concat(
            [session("2025-01-01"), session("2025-01-02"), session("2025-01-03"),
             session("2025-01-06")]
        )
        result = build_session_context(candles, stamp("2025-01-03 10:00"), holidays="")
        self.assertTrue(result.available)
        self.assertLessEqual(result.current.index.max(), stamp("2025-01-03 10:00"))
        self.assertLess(result.context.index.max(), stamp("2025-01-03 09:15"))
        self.assertEqual(len(result.current), 10)

    def test_non_trading_day_and_inputs_not_mutated(self) -> None:
        candles = pd.concat([session("2025-01-03"), session("2025-01-04", 3)])
        before = candles.copy()
        result = build_session_context(candles, stamp("2025-01-04 09:25"), holidays="")
        self.assertEqual(result.reason_code, NON_TRADING_DAY)
        pd.testing.assert_frame_equal(candles, before)


if __name__ == "__main__":
    unittest.main()
