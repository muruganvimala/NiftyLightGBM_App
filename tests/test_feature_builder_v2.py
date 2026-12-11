"""Offline tests for the v2 session-context feature builder."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from src.features.feature_builder import FeatureBuilder
from src.features.availability import AvailabilityPolicy
from src.features.feature_builder_v2 import (
    FEATURE_REGISTRY,
    FEATURE_SET_VERSION,
    V2_FEATURE_NAMES,
    build_feature_registry,
    build_v2_features,
    compute_v2_feature_frame,
    stitch_overnight,
)
from src.features.market_structure_v2 import (
    BAR_TO_BAR_FEATURES,
    REFERENCE_FEATURES,
    STRUCTURE_FEATURES,
    PriorSessionLevels,
    build_session_structure_features,
)
from src.features.technical_indicators import _adx, _rsi

IST = "Asia/Kolkata"
ROOT = Path(__file__).resolve().parents[1]
DAYS = ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-06"]
PATTERNS = ["inside_bar", "bullish_engulfing", "bearish_engulfing"]
BREAKS = ["prev_high_break", "prev_low_break"]
OPENING_UNAVAILABLE = set(PATTERNS) | set(BAR_TO_BAR_FEATURES) | set(STRUCTURE_FEATURES) | set(BREAKS)
OHLC_COLUMNS = ["open", "high", "low", "close"]


def make_candles(days=DAYS[:3], bars=None, gap=0.0, seed=7) -> pd.DataFrame:
    """Random-walk sessions; `gap` is added to every overnight open."""
    rng = np.random.default_rng(seed)
    price = 22000.0
    frames = []
    for number, day in enumerate(days):
        count = 75 if bars is None or number < len(days) - 1 else bars
        index = pd.date_range(f"{day} 09:15", periods=count, freq="5min", tz=IST)
        steps = rng.normal(0, 6, count)
        if number:
            price += gap + rng.normal(0, 40)
        close = price + np.cumsum(steps)
        open_ = np.r_[price, close[:-1]]
        spread = np.abs(rng.normal(3, 1, count)) + 0.5
        frames.append(pd.DataFrame({
            "open": open_,
            "high": np.maximum(open_, close) + spread,
            "low": np.minimum(open_, close) - spread,
            "close": close,
            "volume": 0.0,
        }, index=index))
        price = float(close[-1])
    return pd.concat(frames)


def stamp(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz=IST)


def build(candles, when="2025-01-03 10:00", **kwargs):
    kwargs.setdefault("availability_policy", AvailabilityPolicy("historical_assume_close"))
    return build_v2_features(candles, stamp(when), holidays="", **kwargs)


class V2BuilderTests(unittest.TestCase):
    def test_two_session_context_and_availability_by_feature(self) -> None:
        result = build(make_candles())
        self.assertTrue(result.available)
        self.assertEqual(len(result.session_context.context_session_dates), 2)
        self.assertEqual(list(result.features.columns), list(V2_FEATURE_NAMES))
        self.assertEqual(result.features.index[0], stamp("2025-01-03 10:00"))
        self.assertEqual(result.features["bars_since_open"].iloc[0], 9.0)
        self.assertFalse(result.all_features_available)
        self.assertEqual(
            set(result.availability.index[~result.availability]),
            set(STRUCTURE_FEATURES),
        )
        later = build(make_candles(), "2025-01-03 10:30")
        self.assertTrue(later.all_features_available)

    def test_opening_availability_is_per_feature(self) -> None:
        result = build(make_candles(), "2025-01-03 09:15")
        self.assertTrue(result.available)
        self.assertFalse(result.all_features_available)
        self.assertEqual(
            set(result.availability.index[~result.availability]), OPENING_UNAVAILABLE
        )
        row = result.features.iloc[0]
        self.assertTrue(row[sorted(OPENING_UNAVAILABLE)].isna().all())
        self.assertTrue(row.drop(sorted(OPENING_UNAVAILABLE)).notna().all())
        second = build(make_candles(), "2025-01-03 09:20")
        self.assertEqual(
            set(second.availability.index[~second.availability]),
            set(STRUCTURE_FEATURES),
        )
        self.assertTrue(second.availability[BREAKS].all())

    def test_two_candle_patterns_direction_and_equal_boundaries(self) -> None:
        cases = [
            ("bullish engulfing", (105, 106, 99, 100), (99, 107, 98, 106), (0, 1, 0)),
            ("bearish engulfing", (100, 106, 99, 105), (106, 107, 98, 99), (0, 0, 1)),
            ("bullish equal body", (105, 106, 99, 100), (100, 106, 99, 105), (1, 1, 0)),
            ("bearish equal body", (100, 106, 99, 105), (105, 106, 99, 100), (1, 0, 1)),
            ("bullish one equal boundary", (105, 106, 99, 100), (100, 107, 99, 106), (0, 1, 0)),
            ("bullish body not enclosed", (105, 106, 99, 100), (101, 107, 99, 106), (0, 0, 0)),
            ("same bullish direction", (100, 106, 99, 105), (99, 107, 98, 106), (0, 0, 0)),
            ("same bearish direction", (105, 106, 99, 100), (106, 107, 98, 99), (0, 0, 0)),
            ("prior doji", (100, 105, 95, 100), (99, 102, 98, 101), (1, 0, 0)),
            ("current doji", (105, 106, 99, 100), (100, 106, 99, 100), (1, 0, 0)),
        ]
        patterns = ["inside_bar", "bullish_engulfing", "bearish_engulfing"]
        for name, previous, current, expected in cases:
            with self.subTest(case=name):
                candles = make_candles()
                candles.loc[stamp("2025-01-03 09:15"), ["open", "high", "low", "close"]] = previous
                candles.loc[stamp("2025-01-03 09:20"), ["open", "high", "low", "close"]] = current
                result = build(candles, "2025-01-03 09:20")
                self.assertTrue(result.availability[PATTERNS].all())
                self.assertEqual(tuple(result.features.iloc[0][PATTERNS]), expected)

    def test_patterns_require_complete_contiguous_previous_candle(self) -> None:
        candles = make_candles(days=["2025-01-02"])
        sessions = pd.Series(0, index=candles.index)
        gaps = pd.Series(np.nan, index=candles.index)
        patterns = ["inside_bar", "bullish_engulfing", "bearish_engulfing"]
        candles.loc[candles.index[0], "open"] = np.nan
        features, mask = compute_v2_feature_frame(candles, sessions, gaps)
        self.assertFalse(mask.iloc[1][patterns].any())
        self.assertTrue(features.iloc[1][patterns].isna().all())
        self.assertTrue(mask.iloc[2][patterns].all())

        missing = candles.drop(candles.index[4])
        sessions = pd.Series(0, index=missing.index)
        gaps = pd.Series(np.nan, index=missing.index)
        features, mask = compute_v2_feature_frame(missing, sessions, gaps)
        self.assertFalse(mask.iloc[4][patterns].any())
        self.assertTrue(features.iloc[4][patterns].isna().all())
        self.assertTrue(mask.iloc[5][patterns].all())
        missing_open = make_candles().drop(stamp("2025-01-03 09:15"))
        result = build(missing_open, "2025-01-03 09:20")
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "current_session_invalid")

    def test_stitched_open_does_not_create_two_candle_patterns(self) -> None:
        candles = make_candles(gap=750.0)
        result = build(candles, "2025-01-03 09:15")
        ctx = result.session_context
        stitched, sessions, _, _ = stitch_overnight(ctx.context, ctx.current)
        today = stitched.loc[sessions.eq(sessions.max())]
        previous = stitched.loc[sessions.eq(sessions.max() - 1)]
        self.assertAlmostEqual(previous["close"].iloc[-1], today["open"].iloc[0])
        self.assertNotEqual(
            ctx.context["close"].iloc[-1], ctx.current["open"].iloc[0]
        )
        for name in ("inside_bar", "bullish_engulfing", "bearish_engulfing"):
            self.assertFalse(result.availability[name])
            self.assertTrue(np.isnan(result.features[name].iloc[0]))

    def test_overnight_stitching_and_original_today_preserved(self) -> None:
        candles = make_candles(gap=300.0)
        result = build(candles)
        ctx = result.session_context
        stitched, sessions, gaps, shift = stitch_overnight(ctx.context, ctx.current)
        today = stitched.loc[sessions.eq(sessions.max())]
        pd.testing.assert_frame_equal(
            today[["open", "high", "low", "close"]],
            candles.loc[today.index, ["open", "high", "low", "close"]],
        )
        first = [g for _, g in stitched.groupby(sessions)]
        for before, after in zip(first[:-1], first[1:], strict=True):
            self.assertAlmostEqual(before["close"].iloc[-1], after["open"].iloc[0], places=9)
        raw_prior = candles.loc[ctx.context.index]
        diff = (stitched.loc[ctx.context.index, "close"] - raw_prior["close"])
        self.assertAlmostEqual(diff.groupby(diff.index.date).nunique().max(), 1)
        first_open = candles.loc[ctx.current.index[0], "open"]
        prev_close = ctx.context["close"].iloc[-1]
        self.assertAlmostEqual(
            result.features["overnight_gap_pct"].iloc[0], first_open / prev_close - 1
        )
        self.assertAlmostEqual(shift, first_open - prev_close)

    def test_overnight_gap_does_not_leak_into_indicators(self) -> None:
        small = build(make_candles(gap=0.0, seed=3))
        big_candles = make_candles(gap=0.0, seed=3)
        # Move both prior sessions by one constant: stitched series is identical.
        shifted = big_candles.copy()
        prior = shifted.index.date < pd.Timestamp("2025-01-03").date()
        shifted.loc[prior, ["open", "high", "low", "close"]] += 750.0
        big = build(shifted)
        columns = [
            c for c in V2_FEATURE_NAMES
            if c != "overnight_gap_pct" and c not in REFERENCE_FEATURES
        ]
        np.testing.assert_allclose(
            big.features[columns].to_numpy(float),
            small.features[columns].to_numpy(float),
            rtol=1e-9, atol=1e-12, equal_nan=True,
        )
        self.assertNotAlmostEqual(
            big.features["overnight_gap_pct"].iloc[0],
            small.features["overnight_gap_pct"].iloc[0],
        )
        self.assertFalse(
            np.allclose(
                big.features[list(REFERENCE_FEATURES)].to_numpy(float),
                small.features[list(REFERENCE_FEATURES)].to_numpy(float),
                equal_nan=True,
            )
        )

    def test_indicators_match_reference_formulas(self) -> None:
        result = build(make_candles(), "2025-01-03 11:30")
        ctx = result.session_context
        stitched, *_ = stitch_overnight(ctx.context, ctx.current)
        close = stitched["close"]
        row = result.features.iloc[0]
        ema20 = close.ewm(span=20, adjust=False).mean().iloc[-1]
        self.assertAlmostEqual(row["close_to_ema_20"], close.iloc[-1] / ema20 - 1)
        macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
        signal = macd.ewm(span=9, adjust=False).mean()
        self.assertAlmostEqual(row["macd_histogram_pct"], (macd - signal).iloc[-1] / close.iloc[-1])
        prev = close.shift()
        tr = pd.concat([stitched["high"] - stitched["low"],
                        (stitched["high"] - prev).abs(),
                        (stitched["low"] - prev).abs()], axis=1).max(axis=1)
        atr = tr.ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]
        self.assertAlmostEqual(row["atr_pct"], atr / close.iloc[-1])
        self.assertAlmostEqual(row["rsi_14"], _rsi(close, 14).iloc[-1])
        self.assertAlmostEqual(row["adx_14"], _adx(stitched, 14).iloc[-1])
        window = close.iloc[-20:]
        self.assertAlmostEqual(
            row["bollinger_width"], 4 * window.std() / window.mean()
        )

    def test_rolling_extrema_use_exact_stitched_window_including_current(self) -> None:
        candles = make_candles(gap=500.0)
        for when in ("2025-01-03 09:15", "2025-01-03 09:30", "2025-01-03 12:00"):
            result = build(candles, when)
            ctx = result.session_context
            stitched, _, _, _ = stitch_overnight(ctx.context, ctx.current)
            close = stitched["close"].iloc[-1]
            for window in (12, 36):
                last = stitched.iloc[-window:]
                self.assertEqual(len(last), window)
                high, low = last["high"].max(), last["low"].min()
                row = result.features.iloc[0]
                self.assertAlmostEqual(row[f"distance_to_high_{window}"], close / high - 1)
                self.assertAlmostEqual(row[f"distance_to_low_{window}"], close / low - 1)
                self.assertAlmostEqual(row[f"rolling_range_{window}"], (high - low) / close)

    def test_nonfinite_input_refuses_entire_v2_row(self) -> None:
        for when in ("2025-01-02 12:00", "2025-01-03 09:20"):
            candles = make_candles()
            candles.loc[stamp(when), "close"] = np.nan
            result = build(candles, "2025-01-03 10:15")
            self.assertFalse(result.available)
            self.assertTrue(result.features.empty)

    def test_registry_matches_first_available_bar(self) -> None:
        candles = make_candles(days=["2025-01-02"])
        sessions = pd.Series(0, index=candles.index)
        gaps = pd.Series(np.nan, index=candles.index)
        levels = PriorSessionLevels(None, 22100.0, 21900.0, 22000.0)
        for window in (12, 6):
            features, mask = compute_v2_feature_frame(
                candles, sessions, gaps, structure_window=window, prior_levels=levels
            )
            for spec in build_feature_registry(window):
                if spec.name == "overnight_gap_pct":
                    self.assertFalse(mask[spec.name].any())
                    continue
                first = int(np.argmax(mask[spec.name].to_numpy()))
                self.assertEqual(first, spec.min_history_bars - 1, (window, spec.name))
                self.assertTrue(features[spec.name].iloc[:first].isna().all(), spec.name)

    def test_registry_shape_and_versioning(self) -> None:
        self.assertEqual(len(V2_FEATURE_NAMES), 60)
        self.assertEqual(len(set(V2_FEATURE_NAMES)), 60)
        self.assertEqual(FEATURE_SET_VERSION, "v2_session_context_structure_c")
        self.assertEqual(FEATURE_REGISTRY, build_feature_registry(12))
        self.assertEqual(
            [s.name for s in build_feature_registry(6)], list(V2_FEATURE_NAMES)
        )
        changed = {
            s.name for s, t in zip(build_feature_registry(12), build_feature_registry(6), strict=True)
            if s != t
        }
        self.assertEqual(changed, set(STRUCTURE_FEATURES))
        for name in ("higher_high", "bullish_bos", "dist_prev_high", "prev_high_break", "inside_bar"):
            spec = next(s for s in FEATURE_REGISTRY if s.name == name)
            self.assertEqual(spec.scope, "session", name)

    def test_pseudo_valid_defaults_are_nan_and_unavailable(self) -> None:
        candles = make_candles(days=["2025-01-02"])
        sessions = pd.Series(0, index=candles.index)
        features, mask = compute_v2_feature_frame(
            candles, sessions, pd.Series(np.nan, index=candles.index)
        )
        for name in ("higher_high", "inside_bar", "bullish_engulfing", "bullish_bos",
                     "liquidity_sweep_high", "structure_trend"):
            self.assertTrue(np.isnan(features[name].iloc[0]), name)
            self.assertFalse(mask[name].iloc[0], name)
        self.assertFalse(mask["bullish_bos"].iloc[:12].any())
        self.assertTrue(mask["bullish_bos"].iloc[12])

    def test_consecutive_counters_restart_each_session(self) -> None:
        candles = make_candles()
        result = build(candles, "2025-01-03 09:15")
        bullish = float(candles.loc[stamp("2025-01-03 09:15"), "close"]
                        > candles.loc[stamp("2025-01-03 09:15"), "open"])
        self.assertEqual(result.features["consecutive_bullish"].iloc[0], bullish)

    def test_missing_prior_context(self) -> None:
        result = build(make_candles(days=DAYS[1:3]))
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "insufficient_history")
        self.assertTrue(result.features.empty)
        broken = make_candles().drop(stamp("2025-01-02 11:00"))
        self.assertEqual(build(broken).reason_code, "session_incomplete")

    def test_missing_current_candle(self) -> None:
        candles = make_candles().drop(stamp("2025-01-03 09:40"))
        result = build(candles)
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "current_session_invalid")

    def test_future_candles_excluded_and_prefix_invariant(self) -> None:
        full = make_candles(days=DAYS)
        for when in ("2025-01-03 09:15", "2025-01-03 12:30", "2025-01-03 15:25"):
            cut = full.loc[full.index <= stamp(when)]
            a, b = build(cut, when), build(full, when)
            pd.testing.assert_frame_equal(a.features, b.features)
            pd.testing.assert_series_equal(a.availability, b.availability)
            tampered = full.copy()
            later = tampered.index > stamp(when)
            tampered.loc[later, ["open", "high", "low", "close"]] *= 5
            changed = build(tampered, when)
            pd.testing.assert_frame_equal(a.features, changed.features)
            pd.testing.assert_series_equal(a.availability, changed.availability)

    def test_data_available_at_enforced(self) -> None:
        candles = make_candles()
        decision = stamp("2025-01-03 10:00")
        on_time = candles.index + pd.Timedelta(minutes=5, seconds=2)
        late = pd.Series(on_time, index=candles.index)
        late.loc[decision] = decision + pd.Timedelta(minutes=9)
        with_col = candles.assign(data_available_at=late)
        refused = build(with_col)
        self.assertFalse(refused.available)
        self.assertEqual(refused.reason_code, "current_session_invalid")
        ok = build(with_col, decision_time=decision + pd.Timedelta(minutes=9, seconds=1))
        self.assertTrue(ok.available)
        reference = build(candles)
        pd.testing.assert_frame_equal(ok.features, reference.features)
        # Same rule through the explicit argument; a late prior session breaks context.
        late_prior = pd.Series(on_time, index=candles.index)
        prior_rows = candles.index < stamp("2025-01-02 00:00")
        late_prior[prior_rows] = decision + pd.Timedelta(hours=1)
        self.assertFalse(build(candles, data_available_at=late_prior).available)
        self.assertTrue(build(candles, data_available_at=pd.Series(on_time, index=candles.index),
                              decision_time=decision + pd.Timedelta(minutes=6)).available)

    def test_decision_time_must_cover_candle_close(self) -> None:
        result = build(make_candles(), decision_time=stamp("2025-01-03 10:02"))
        self.assertFalse(result.available)
        result = build(make_candles(), decision_time=stamp("2025-01-03 10:10"))
        self.assertEqual(result.reason_code, "decision_superseded")

    def test_explicit_historical_policy_never_substitutes_for_live_metadata(self) -> None:
        candles = make_candles()
        decision = stamp("2025-01-03 10:00")
        self.assertEqual(
            build_v2_features(candles, decision, holidays="").reason_code,
            "no_availability_metadata",
        )
        policy = AvailabilityPolicy("historical_assume_close", pd.Timedelta(seconds=30))
        self.assertTrue(build(candles, availability_policy=policy).available)
        self.assertFalse(build(candles, availability_policy=policy,
                               decision_time=decision + pd.Timedelta(minutes=5)).available)
        available = pd.Series(candles.index + pd.Timedelta(minutes=5), index=candles.index)
        available.loc[decision] = pd.NaT
        self.assertFalse(build(candles, data_available_at=available,
                               availability_policy=policy).available)
        available.loc[decision] = decision + pd.Timedelta(minutes=4)
        with self.assertRaisesRegex(ValueError, "precede"):
            build(candles, data_available_at=available, availability_policy=policy)

    def test_explicit_availability_is_aligned_by_candle_timestamp(self) -> None:
        candles = make_candles(days=DAYS)
        decision = stamp("2025-01-06 10:00")
        available = pd.Series(candles.index + pd.Timedelta(minutes=5), index=candles.index)
        available.loc[decision] = decision + pd.Timedelta(minutes=30)
        order = list(range(len(available)))
        first = available.index.get_loc(stamp("2025-01-01 09:15"))
        last = available.index.get_loc(decision)
        order[first], order[last] = order[last], order[first]
        result = build(candles, "2025-01-06 10:00", data_available_at=available.iloc[order])
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "current_session_invalid")
        with self.assertRaisesRegex(ValueError, "index must match"):
            build(candles, "2025-01-06 10:00", data_available_at=available.iloc[:-1])

    def test_available_features_are_finite_and_inputs_unchanged(self) -> None:
        candles = make_candles()
        before = candles.copy()
        for when in ("2025-01-03 09:15", "2025-01-03 10:40", "2025-01-03 15:25"):
            result = build(candles, when)
            values = result.features.iloc[0][result.availability]
            self.assertTrue(np.isfinite(values.to_numpy(float)).all())
        pd.testing.assert_frame_equal(candles, before)

    def test_deterministic_and_live_decision_time_equivalent(self) -> None:
        candles = make_candles()
        a = build(candles)
        b = build(candles)
        live = build(candles, decision_time=stamp("2025-01-03 10:06"))
        pd.testing.assert_frame_equal(a.features, b.features)
        pd.testing.assert_frame_equal(a.features, live.features)

    def test_v1_builder_unchanged(self) -> None:
        candles = make_candles(days=["2025-01-02"])
        before = FeatureBuilder().build(candles)
        build(make_candles())
        after = FeatureBuilder().build(candles)
        pd.testing.assert_frame_equal(before, after)
        schema = json.loads((ROOT / "models" / "nifty_feature_schema.json").read_text())
        names = schema.get("feature_names") or schema.get("features")
        self.assertEqual(list(before.columns), list(names))
        self.assertEqual(len(before.columns), 75)
        self.assertTrue(set(V2_FEATURE_NAMES).isdisjoint({"open", "high", "low", "close", "ema_50"}))


def ohlc_frame(day: str, closes, spread: float = 0.5, start: str = "09:15") -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    index = pd.date_range(f"{day} {start}", periods=len(closes), freq="5min", tz=IST)
    open_ = np.r_[closes[0], closes[:-1]]
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, closes) + spread,
            "low": np.minimum(open_, closes) - spread,
            "close": closes,
            "volume": 0.0,
        },
        index=index,
    )


def reference_scenario(gap_pct: float = 0.0, spread: float = 0.2) -> pd.DataFrame:
    """Two prior sessions with a known range, then a session opening gap_pct away."""
    first = ohlc_frame("2025-01-01", np.full(75, 100.0), spread)
    second = ohlc_frame("2025-01-02", 100 + 0.5 * np.sin(np.arange(75) / 6.0), spread)
    open0 = float(second["close"].iloc[-1]) * (1 + gap_pct / 100)
    today = ohlc_frame("2025-01-03", open0 + 1.5 * np.sin(np.arange(75) / 4.0), spread)
    return pd.concat([first, second, today])


class V2MarketStructureDesignCTests(unittest.TestCase):
    def test_intraday_structure_ignores_prior_sessions_entirely(self) -> None:
        candles = make_candles(seed=2)
        replaced = candles.copy()
        prior = replaced.index.date < pd.Timestamp("2025-01-03").date()
        replaced.loc[prior, OHLC_COLUMNS] = candles.loc[prior, OHLC_COLUMNS].to_numpy()[::-1] * 1.07
        columns = [*BAR_TO_BAR_FEATURES, *STRUCTURE_FEATURES]
        for when in ("2025-01-03 09:20", "2025-01-03 10:15", "2025-01-03 12:00", "2025-01-03 15:25"):
            a, b = build(candles, when), build(replaced, when)
            pd.testing.assert_frame_equal(a.features[columns], b.features[columns])
            pd.testing.assert_series_equal(a.availability[columns], b.availability[columns])
        raw = build(candles, "2025-01-03 09:20").features.iloc[0]
        today = candles.loc[stamp("2025-01-03 09:15"):stamp("2025-01-03 09:20")]
        self.assertEqual(raw["higher_high"], float(today["high"].iloc[1] > today["high"].iloc[0]))
        self.assertEqual(raw["lower_low"], float(today["low"].iloc[1] < today["low"].iloc[0]))

    def test_structure_is_gap_invariant_while_reference_is_gap_sensitive(self) -> None:
        results = {gap: build(reference_scenario(gap), "2025-01-03 11:00") for gap in (-3.0, 0.0, 3.0)}
        columns = [*BAR_TO_BAR_FEATURES, *STRUCTURE_FEATURES]
        for gap in (-3.0, 3.0):
            pd.testing.assert_frame_equal(
                results[0.0].features[columns], results[gap].features[columns]
            )
        high = {gap: results[gap].features["dist_prev_high"].iloc[0] for gap in results}
        self.assertLess(high[-3.0], high[0.0])
        self.assertLess(high[0.0], high[3.0])
        self.assertLess(high[-3.0], -0.02)
        self.assertGreater(high[3.0], 0.005)
        positions = {g: results[g].features["prev_range_position"].iloc[0] for g in results}
        self.assertLess(positions[-3.0], 0.0)
        self.assertGreater(positions[3.0], 1.0)
        frames = [ohlc_frame("2025-01-03", 100 + gap + 1.5 * np.sin(np.arange(75) / 4.0), 0.2)
                  for gap in (-3.0, 0.0, 3.0)]
        sessions = pd.Series(0, index=frames[0].index)
        outputs = [build_session_structure_features(f, sessions) for f in frames]
        pd.testing.assert_frame_equal(outputs[0], outputs[1])
        pd.testing.assert_frame_equal(outputs[1], outputs[2])
        self.assertGreater(int(outputs[0][list(STRUCTURE_FEATURES[1:5])].sum().sum()), 0)

    def test_reference_levels_are_raw_prior_session_values_and_formulas(self) -> None:
        candles = make_candles(gap=300.0, seed=4)
        result = build(candles, "2025-01-03 10:00")
        prior = candles.loc["2025-01-02"]
        pdh, pdl, pdc = float(prior["high"].max()), float(prior["low"].min()), float(prior["close"].iloc[-1])
        levels = result.prior_levels
        self.assertEqual(levels.session_date.isoformat(), "2025-01-02")
        self.assertEqual((levels.high, levels.low, levels.close), (pdh, pdl, pdc))
        row = result.features.iloc[0]
        now = candles.loc[stamp("2025-01-03 10:00")]
        self.assertAlmostEqual(row["dist_prev_high"], now["close"] / pdh - 1)
        self.assertAlmostEqual(row["dist_prev_low"], now["close"] / pdl - 1)
        self.assertAlmostEqual(row["dist_prev_close"], now["close"] / pdc - 1)
        self.assertAlmostEqual(row["prev_range_position"], (now["close"] - pdl) / (pdh - pdl))
        self.assertEqual(row["prev_high_sweep"], float(now["high"] > pdh and now["close"] <= pdh))
        self.assertEqual(row["prev_low_sweep"], float(now["low"] < pdl and now["close"] >= pdl))
        oldest = candles.loc["2025-01-01"]
        self.assertNotEqual(levels.high, float(oldest["high"].max()))

    def test_reference_sweep_and_break_semantics(self) -> None:
        base = reference_scenario(0.0)
        prior = base.loc["2025-01-02"]
        pdh, pdl = float(prior["high"].max()), float(prior["low"].min())
        today = stamp("2025-01-03 09:15")

        def with_opening(rows):
            candles = base.copy()
            for offset, values in enumerate(rows):
                candles.loc[today + pd.Timedelta(minutes=5 * offset), OHLC_COLUMNS] = values
            return candles

        sweep = with_opening([(pdh - 0.05, pdh + 0.1, pdh - 0.2, pdh - 0.1)])
        result = build(sweep, "2025-01-03 09:15")
        self.assertEqual(result.features["prev_high_sweep"].iloc[0], 1.0)
        self.assertEqual(result.features["prev_low_sweep"].iloc[0], 0.0)
        self.assertFalse(result.availability[BREAKS].any())
        for shift in (-3.0, 3.0):
            moved = with_opening([(pdh - 0.05 + shift, pdh + 0.1 + shift, pdh - 0.2 + shift, pdh - 0.1 + shift)])
            self.assertEqual(build(moved, "2025-01-03 09:15").features["prev_high_sweep"].iloc[0], 0.0)
        low_sweep = with_opening([(pdl + 0.05, pdl + 0.2, pdl - 0.1, pdl + 0.1)])
        self.assertEqual(build(low_sweep, "2025-01-03 09:15").features["prev_low_sweep"].iloc[0], 1.0)

        breakout = with_opening([
            (pdh - 0.3, pdh - 0.1, pdh - 0.4, pdh - 0.2),
            (pdh - 0.2, pdh + 0.4, pdh - 0.3, pdh + 0.3),
            (pdh + 0.3, pdh + 0.5, pdh + 0.1, pdh + 0.4),
        ])
        self.assertTrue(np.isnan(build(breakout, "2025-01-03 09:15").features["prev_high_break"].iloc[0]))
        self.assertEqual(build(breakout, "2025-01-03 09:20").features["prev_high_break"].iloc[0], 1.0)
        self.assertEqual(build(breakout, "2025-01-03 09:25").features["prev_high_break"].iloc[0], 0.0)
        breakdown = with_opening([
            (pdl + 0.3, pdl + 0.4, pdl + 0.1, pdl + 0.2),
            (pdl + 0.2, pdl + 0.3, pdl - 0.4, pdl - 0.3),
        ])
        self.assertEqual(build(breakdown, "2025-01-03 09:20").features["prev_low_break"].iloc[0], 1.0)
        gap_open = with_opening([
            (pdh + 1.0, pdh + 1.2, pdh + 0.9, pdh + 1.1),
            (pdh + 1.1, pdh + 1.3, pdh + 1.0, pdh + 1.2),
        ])
        self.assertTrue(np.isnan(build(gap_open, "2025-01-03 09:15").features["prev_high_break"].iloc[0]))
        self.assertEqual(build(gap_open, "2025-01-03 09:20").features["prev_high_break"].iloc[0], 0.0)

    def test_invalid_or_zero_prior_range_is_unavailable_never_zero_filled(self) -> None:
        flat_prior = pd.concat([
            ohlc_frame("2025-01-01", np.full(75, 100.0), 0.0),
            ohlc_frame("2025-01-02", np.full(75, 100.0), 0.0),
            reference_scenario(0.0).loc["2025-01-03"],
        ])
        result = build(flat_prior, "2025-01-03 11:00")
        self.assertTrue(result.available)
        self.assertFalse(result.prior_levels.valid)
        self.assertTrue(result.features[list(REFERENCE_FEATURES)].isna().all().all())
        self.assertFalse(result.availability[list(REFERENCE_FEATURES)].any())
        self.assertTrue(np.isfinite(result.features.iloc[0][result.availability].to_numpy(float)).all())

        candles = make_candles(days=["2025-01-02"])
        sessions = pd.Series(0, index=candles.index)
        gaps = pd.Series(np.nan, index=candles.index)
        for levels in (
            None,
            PriorSessionLevels(None, 100.0, 100.0, 100.0),
            PriorSessionLevels(None, 101.0, 0.0, 100.0),
            PriorSessionLevels(None, 101.0, -1.0, 100.0),
            PriorSessionLevels(None, np.nan, 99.0, 100.0),
            PriorSessionLevels(None, np.inf, 99.0, 100.0),
            PriorSessionLevels(None, 99.0, 101.0, 100.0),
        ):
            features, mask = compute_v2_feature_frame(candles, sessions, gaps, prior_levels=levels)
            self.assertTrue(features[list(REFERENCE_FEATURES)].isna().all().all())
            self.assertFalse(mask[list(REFERENCE_FEATURES)].any().any())

    def test_trend_starts_nan_then_zero_and_follows_session_breaks(self) -> None:
        flat = ohlc_frame("2025-01-03", np.full(20, 100.0))
        sessions = pd.Series(0, index=flat.index)
        out = build_session_structure_features(flat, sessions)
        self.assertTrue(out.iloc[:12][list(STRUCTURE_FEATURES)].isna().all().all())
        self.assertEqual(out["structure_trend"].iloc[12], 0.0)
        self.assertEqual(out["bullish_bos"].iloc[12], 0.0)
        self.assertEqual(out["bearish_choch"].iloc[12], 0.0)

        moves = ohlc_frame("2025-01-03", [100.0] * 12 + [101.0, 100.0, 98.0])
        out = build_session_structure_features(moves, pd.Series(0, index=moves.index))
        self.assertEqual(tuple(out.iloc[12][["structure_trend", "bullish_bos", "bullish_choch"]]), (1.0, 1.0, 0.0))
        self.assertEqual(tuple(out.iloc[13][["structure_trend", "bullish_bos", "bearish_bos"]]), (1.0, 0.0, 0.0))
        self.assertEqual(
            tuple(out.iloc[14][["structure_trend", "bearish_bos", "bearish_choch"]]), (-1.0, 0.0, 1.0)
        )

        prior = ohlc_frame("2025-01-02", [100.0] * 12 + [98.0] * 63)
        today = ohlc_frame("2025-01-03", np.full(75, 100.0))
        both = pd.concat([prior, today])
        sessions = pd.Series([0] * 75 + [1] * 75, index=both.index)
        out = build_session_structure_features(both, sessions)
        self.assertEqual(out["structure_trend"].iloc[74], -1.0)
        self.assertTrue(out["structure_trend"].iloc[75:87].isna().all())
        self.assertEqual(out["structure_trend"].iloc[87], 0.0)

    def test_twelve_contiguous_bars_required_and_hole_resets_state(self) -> None:
        full = ohlc_frame("2025-01-03", np.full(40, 100.0))
        holed = full.drop(full.index[8])
        out = build_session_structure_features(holed, pd.Series(0, index=holed.index))
        structure = list(STRUCTURE_FEATURES)
        self.assertTrue(out.loc[full.index[9]:full.index[20], structure].isna().all().all())
        self.assertTrue(out.loc[full.index[21], structure].notna().all())
        self.assertEqual(out.loc[full.index[21], "structure_trend"], 0.0)
        self.assertTrue(out.loc[full.index[9], list(BAR_TO_BAR_FEATURES)].isna().all())
        self.assertTrue(out.loc[full.index[10], list(BAR_TO_BAR_FEATURES)].notna().all())
        nan_bar = full.copy()
        nan_bar.loc[full.index[5], "high"] = np.nan
        out = build_session_structure_features(nan_bar, pd.Series(0, index=nan_bar.index))
        self.assertTrue(out.loc[full.index[5]:full.index[17], structure].isna().all().all())
        self.assertTrue(out.loc[full.index[18], structure].notna().all())

        candles = make_candles().drop(stamp("2025-01-03 10:30"))
        result = build(candles, "2025-01-03 11:00")
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "current_session_invalid")
        self.assertTrue(result.features.empty)

    def test_prior_session_validation_blocks_reference_levels(self) -> None:
        candles = make_candles()
        duplicated = pd.concat([candles, candles.loc[[stamp("2025-01-02 11:00")]]]).sort_index(kind="stable")
        self.assertEqual(build(duplicated).reason_code, "duplicate_or_unordered")
        special = build(candles, special_sessions=[pd.Timestamp("2025-01-02").date()])
        self.assertEqual(special.reason_code, "special_session")
        self.assertTrue(special.features.empty)
        short = candles.drop(candles.loc["2025-01-02"].index[-1])
        self.assertEqual(build(short).reason_code, "session_incomplete")
        self.assertIsNone(special.prior_levels)

    def test_six_bar_window_is_separate_and_default_is_unchanged(self) -> None:
        candles = make_candles(seed=5)
        default = build(candles, "2025-01-03 10:30")
        explicit = build(candles, "2025-01-03 10:30", structure_window=12)
        pd.testing.assert_frame_equal(default.features, explicit.features)
        self.assertEqual(default.structure_window, 12)
        six = build(candles, "2025-01-03 10:30", structure_window=6)
        self.assertEqual(six.structure_window, 6)
        columns = [c for c in V2_FEATURE_NAMES if c not in STRUCTURE_FEATURES]
        pd.testing.assert_frame_equal(default.features[columns], six.features[columns])
        self.assertFalse(build(candles, "2025-01-03 09:40").availability[list(STRUCTURE_FEATURES)].any())
        self.assertFalse(build(candles, "2025-01-03 09:40", structure_window=6).availability[list(STRUCTURE_FEATURES)].any())
        self.assertTrue(build(candles, "2025-01-03 09:45", structure_window=6).availability[list(STRUCTURE_FEATURES)].all())
        self.assertFalse(build(candles, "2025-01-03 09:45").availability[list(STRUCTURE_FEATURES)].any())
        for bad in (1, 0, -3, 2.5, True, "12"):
            with self.subTest(window=bad), self.assertRaises(ValueError):
                build(candles, structure_window=bad)
        full = make_candles(days=DAYS)
        for when in ("2025-01-03 09:45", "2025-01-03 13:00"):
            cut = full.loc[full.index <= stamp(when)]
            tampered = full.copy()
            tampered.loc[tampered.index > stamp(when), OHLC_COLUMNS] *= 4
            reference = build(cut, when, structure_window=6)
            pd.testing.assert_frame_equal(
                reference.features, build(tampered, when, structure_window=6).features
            )

    def test_design_c_availability_never_zero_fills(self) -> None:
        candles = make_candles(seed=9)
        for when in ("2025-01-03 09:15", "2025-01-03 09:20", "2025-01-03 10:10", "2025-01-03 10:15"):
            result = build(candles, when)
            values = result.features.iloc[0]
            self.assertTrue(values[~result.availability].isna().all(), when)
            self.assertTrue(np.isfinite(values[result.availability].to_numpy(float)).all(), when)
        late = build(candles, "2025-01-03 10:15")
        early = build(candles, "2025-01-03 10:10")
        self.assertTrue(late.availability[list(STRUCTURE_FEATURES)].all())
        self.assertFalse(early.availability[list(STRUCTURE_FEATURES)].any())


if __name__ == "__main__":
    unittest.main()
