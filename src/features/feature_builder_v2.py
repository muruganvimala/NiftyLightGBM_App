"""v2 session-context feature builder (Stage 1.2).

Features for one decision candle are recomputed from scratch on the previous
complete sessions plus today's candles up to the decision candle. No indicator
state is persisted, and the same function serves training and live inference.

Formulas are reused from the v1 modules (`technical_indicators`,
`market_structure`) so EMA/RSI/ATR/ADX/MACD/Bollinger definitions are not
changed. The v1 ``FeatureBuilder`` and schema are not touched.

Differences from v1 (all deliberate):
* Prior sessions are shifted by a constant per session boundary so the series
  is continuous across the open; today's candles keep their original OHLC.
  The overnight move is exposed only through ``overnight_gap_pct``.
* Price-level columns (OHLC, EMA, Bollinger bands, rolling support/resistance,
  absolute candle sizes) are replaced by ratio/distance features; MACD values
  are divided by close. Duplicate features (roc_k == return_k,
  distance_to_support == distance_to_low, ...) are dropped.
* Candle pattern and structure features are NaN (not 0) until the history
  they need exists, and a boolean availability mask records that.
* Inside-bar and engulfing patterns use two contiguous candles from the
  same session; they are unavailable on the opening candle.
* ``consecutive_*`` counters restart at each session open.
* Market structure follows Design C (see ``market_structure_v2``):
  - Session-only: ``higher_high``/``higher_low``/``lower_high``/``lower_low``,
    ``structure_trend``, BOS, CHoCH and liquidity sweeps use today's candles
    only. The baseline window is 12 contiguous bars (first value at the 10:15
    candle); ``structure_window`` allows a separate 6-bar experiment.
  - Carried context: indicators, returns, ``distance_to_*_12/36`` and
    ``rolling_range_12/36`` still run on the stitched series.
  - Reference levels: ``dist_prev_*``, ``prev_range_position`` and
    ``prev_*_sweep``/``prev_*_break`` compare today's raw prices with the raw
    prior-session high, low and close.
* Availability is per feature. A complete vector is not required at every time.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.features.availability import AvailabilityPolicy, effective_readiness
from src.features.market_structure import build_market_structure_features
from src.features.market_structure_v2 import (
    BAR_TO_BAR_FEATURES,
    DEFAULT_STRUCTURE_WINDOW,
    REFERENCE_FEATURES,
    STRUCTURE_FEATURES,
    PriorSessionLevels,
    build_reference_features,
    build_session_structure_features,
    previous_bar_available,
    prior_session_levels,
    validate_structure_window,
)
from src.features.session_context import (
    DEFAULT_CONTEXT_SESSIONS,
    DEFAULT_MAX_GAP_DAYS,
    IST,
    SessionContext,
    build_session_context,
)
from src.features.technical_indicators import build_technical_features
from src.utils.trading_calendar import TradingCalendar

OHLC = ["open", "high", "low", "close"]
CANDLE_STEP = pd.Timedelta(minutes=5)
FEATURE_SET_VERSION = "v2_session_context_structure_c"

# Scope of ``min_history_bars``: bars in the stitched context frame ("context") or
# bars in today's session only ("session").
CONTEXT_SCOPE = "context"
SESSION_SCOPE = "session"


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    family: str
    min_history_bars: int
    scope: str = CONTEXT_SCOPE


def build_feature_registry(
    structure_window: int = DEFAULT_STRUCTURE_WINDOW,
) -> tuple[FeatureSpec, ...]:
    """Registry for a structure window. Names and order do not depend on the window."""
    window = validate_structure_window(structure_window)
    items: list[tuple] = [
        ("overnight_gap_pct", "session", 1),
        ("bars_since_open", "session", 1),
        ("minute_of_day", "session", 1),
        ("day_of_week", "session", 1),
        ("session_progress", "session", 1),
        ("candle_body_pct", "price_action", 1),
        ("upper_wick_pct", "price_action", 1),
        ("lower_wick_pct", "price_action", 1),
        ("candle_range_pct", "price_action", 1),
        ("is_bullish", "price_action", 1),
        ("is_bearish", "price_action", 1),
        ("consecutive_bullish", "price_action", 1),
        ("consecutive_bearish", "price_action", 1),
        ("inside_bar", "price_action", 2, SESSION_SCOPE),
        ("bullish_engulfing", "price_action", 2, SESSION_SCOPE),
        ("bearish_engulfing", "price_action", 2, SESSION_SCOPE),
        ("return_1", "returns", 2),
        ("previous_candle_return", "returns", 3),
        ("return_3", "returns", 4),
        ("return_6", "returns", 7),
        ("return_12", "returns", 13),
        ("return_24", "returns", 25),
    ]
    for period in (5, 9, 20, 50):
        items.append((f"close_to_ema_{period}", "trend", period))
    items += [
        ("macd_pct", "trend", 26),
        ("macd_signal_pct", "trend", 34),
        ("macd_histogram_pct", "trend", 34),
        ("rsi_7", "momentum", 8),
        ("rsi_14", "momentum", 15),
        ("atr_pct", "volatility", 14),
        ("bollinger_width", "volatility", 20),
        ("bollinger_percent_b", "volatility", 20),
        ("adx_14", "trend", 27),
    ]
    for rolling in (12, 36):
        items += [
            (f"distance_to_high_{rolling}", "structure", rolling),
            (f"distance_to_low_{rolling}", "structure", rolling),
            (f"rolling_range_{rolling}", "structure", rolling),
        ]
    items += [(name, "structure", 2, SESSION_SCOPE) for name in BAR_TO_BAR_FEATURES]
    items += [(name, "structure", window + 1, SESSION_SCOPE) for name in STRUCTURE_FEATURES]
    items += [
        (name, "reference", 2 if name.endswith("_break") else 1, SESSION_SCOPE)
        for name in REFERENCE_FEATURES
    ]
    return tuple(FeatureSpec(*item) for item in items)


FEATURE_REGISTRY: tuple[FeatureSpec, ...] = build_feature_registry()
V2_FEATURE_NAMES: tuple[str, ...] = tuple(spec.name for spec in FEATURE_REGISTRY)


@dataclass(frozen=True)
class V2FeatureResult:
    status: str
    reason_code: str | None
    message: str
    features: pd.DataFrame
    availability: pd.Series
    overnight_shift: float | None
    session_context: SessionContext | None
    structure_window: int = DEFAULT_STRUCTURE_WINDOW
    prior_levels: PriorSessionLevels | None = None

    @property
    def available(self) -> bool:
        return self.status == "available"

    @property
    def all_features_available(self) -> bool:
        """True only if every feature is available. Not required for use."""
        return self.available and bool(self.availability.all())

    @property
    def calendar_id(self) -> str | None:
        """Identity of the trading calendar that selected the sessions for this row."""
        return None if self.session_context is None else self.session_context.calendar_id

    @property
    def calendar_verified(self) -> bool:
        return False if self.session_context is None else self.session_context.calendar_verified



def stitch_overnight(
    context: pd.DataFrame, current: pd.DataFrame
) -> tuple[pd.DataFrame, pd.Series, pd.Series, float]:
    """Shift prior sessions so every session boundary is continuous.

    Returns (stitched OHLC frame, per-row session id, per-row raw overnight gap
    pct, shift applied to the most recent prior session). Today is unchanged.
    """
    frames = [
        group[OHLC + (["volume"] if "volume" in group else [])]
        for _, group in context.groupby(context.index.date, sort=True)
    ]
    frames.append(current[OHLC + (["volume"] if "volume" in current else [])])
    offsets = [0.0] * len(frames)
    gaps = [np.nan] * len(frames)
    for i in range(len(frames) - 2, -1, -1):
        next_open = float(frames[i + 1]["open"].iloc[0])
        last_close = float(frames[i]["close"].iloc[-1])
        offsets[i] = next_open + offsets[i + 1] - last_close
        gaps[i + 1] = next_open / last_close - 1
    parts, session_ids, gap_rows = [], [], []
    for number, (frame, offset) in enumerate(zip(frames, offsets, strict=True)):
        shifted = frame.copy()
        shifted[OHLC] = shifted[OHLC] + offset
        parts.append(shifted)
        session_ids.append(pd.Series(number, index=frame.index))
        gap_rows.append(pd.Series(gaps[number], index=frame.index))
    return (
        pd.concat(parts),
        pd.concat(session_ids),
        pd.concat(gap_rows),
        offsets[-2] if len(offsets) > 1 else 0.0,
    )


def compute_v2_feature_frame(
    frame: pd.DataFrame,
    session_ids: pd.Series,
    overnight_gap_pct: pd.Series,
    *,
    structure_window: int = DEFAULT_STRUCTURE_WINDOW,
    prior_levels: PriorSessionLevels | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (features, availability mask) for every row of a stitched frame.

    A feature is available only with sufficient real history (registry), a
    finite value and, for session-scoped features, contiguous same-session bars.
    Reference features need ``prior_levels`` and apply to the last session of the
    frame, whose prices must be the original (unshifted) prices. Unavailable
    values are NaN, never zero- or forward-filled.
    """
    registry = build_feature_registry(structure_window)
    open_, high, low, close = (frame[c] for c in OHLC)
    tech = build_technical_features(frame)
    structure = build_market_structure_features(frame)
    bar_in_session = session_ids.groupby(session_ids).cumcount()
    out = pd.DataFrame(index=frame.index)

    out["overnight_gap_pct"] = overnight_gap_pct
    out["bars_since_open"] = bar_in_session.astype(float)
    out["minute_of_day"] = structure["minute_of_day"].astype(float)
    out["day_of_week"] = structure["day_of_week"].astype(float)
    out["session_progress"] = structure["session_progress"]

    body = close - open_
    out["candle_body_pct"] = body / open_
    out["upper_wick_pct"] = (high - np.maximum(open_, close)) / close
    out["lower_wick_pct"] = (np.minimum(open_, close) - low) / close
    out["candle_range_pct"] = (high - low) / close
    bullish, bearish = close > open_, close < open_
    out["is_bullish"] = bullish.astype(float)
    out["is_bearish"] = bearish.astype(float)
    new_session = session_ids.ne(session_ids.shift())
    for name, flag in (("consecutive_bullish", bullish), ("consecutive_bearish", bearish)):
        run = (flag.ne(flag.shift()) | new_session).cumsum()
        out[name] = flag.groupby(run).cumsum().where(flag, 0).astype(float)

    prev = {c: frame[c].shift(1) for c in OHLC}
    pattern_known = previous_bar_available(frame, session_ids)
    out["inside_bar"] = (
        (high <= prev["high"]) & (low >= prev["low"])
    ).astype(float).where(pattern_known)
    out["bullish_engulfing"] = (
        bullish & (prev["close"] < prev["open"])
        & (open_ <= prev["close"]) & (close >= prev["open"])
    ).astype(float).where(pattern_known)
    out["bearish_engulfing"] = (
        bearish & (prev["close"] > prev["open"])
        & (open_ >= prev["close"]) & (close <= prev["open"])
    ).astype(float).where(pattern_known)

    for column in ("return_1", "return_3", "return_6", "return_12"):
        out[column] = close.pct_change(int(column.split("_")[1]))
    out["previous_candle_return"] = close.pct_change().shift(1)
    out["return_24"] = tech["roc_24"]
    for period in (5, 9, 20, 50):
        out[f"close_to_ema_{period}"] = tech[f"close_to_ema_{period}"]
    out["macd_pct"] = tech["macd"] / close
    out["macd_signal_pct"] = tech["macd_signal"] / close
    out["macd_histogram_pct"] = tech["macd_histogram"] / close
    out["rsi_7"] = tech["rsi_7"]
    out["rsi_14"] = tech["rsi_14"]
    out["atr_pct"] = tech["atr_pct"]
    out["bollinger_width"] = tech["bollinger_width"]
    out["bollinger_percent_b"] = tech["bollinger_percent_b"]
    out["adx_14"] = tech["adx_14"]
    for window in (12, 36):
        for name in (
            f"distance_to_high_{window}",
            f"distance_to_low_{window}",
            f"rolling_range_{window}",
        ):
            out[name] = structure[name]

    session_structure = build_session_structure_features(frame, session_ids, structure_window)
    for name in (*BAR_TO_BAR_FEATURES, *STRUCTURE_FEATURES):
        out[name] = session_structure[name]
    reference = build_reference_features(frame, session_ids, prior_levels)
    for name in REFERENCE_FEATURES:
        out[name] = reference[name]

    names = [spec.name for spec in registry]
    out = out.loc[:, names].replace([np.inf, -np.inf], np.nan)
    context_history = pd.Series(np.arange(1, len(frame) + 1), index=frame.index)
    session_history = bar_in_session + 1
    mask = pd.DataFrame(index=frame.index, columns=names, dtype=bool)
    for spec in registry:
        history = context_history if spec.scope == CONTEXT_SCOPE else session_history
        mask[spec.name] = (history >= spec.min_history_bars) & out[spec.name].notna()
    return out.where(mask), mask


def _filter_available(
    candles: pd.DataFrame,
    data_available_at: pd.Series | None,
    decision_time: pd.Timestamp,
    availability_policy: AvailabilityPolicy,
) -> pd.DataFrame:
    frame = candles.copy()
    stamps = pd.DatetimeIndex(frame.index)
    stamps = stamps.tz_localize(IST) if stamps.tz is None else stamps.tz_convert(IST)
    frame.index = stamps
    keep = pd.Series(frame.index + CANDLE_STEP <= decision_time, index=frame.index)
    if data_available_at is None and "data_available_at" in frame.columns:
        data_available_at = frame["data_available_at"]
    indexed_available = None
    if data_available_at is not None:
        if not isinstance(data_available_at.index, pd.DatetimeIndex):
            raise ValueError("data_available_at must have a candle timestamp index.")
        available_index = data_available_at.index
        available_index = (
            available_index.tz_localize(IST)
            if available_index.tz is None else available_index.tz_convert(IST)
        )
        indexed_available = data_available_at.copy()
        indexed_available.index = available_index
        if not available_index.equals(frame.index):
            if (
                available_index.has_duplicates or frame.index.has_duplicates
                or len(available_index) != len(frame.index)
                or not available_index.difference(frame.index).empty
                or not frame.index.difference(available_index).empty
            ):
                raise ValueError("data_available_at index must match the candle timestamp index.")
            indexed_available = indexed_available.reindex(frame.index)
    ready, _ = effective_readiness(frame.index, indexed_available, availability_policy)
    keep &= (ready <= decision_time).fillna(False).to_numpy()
    frame = frame.loc[keep.to_numpy()]
    return frame.drop(columns=["data_available_at"], errors="ignore")


def _unavailable(
    reason: str,
    message: str,
    context: SessionContext | None,
    structure_window: int = DEFAULT_STRUCTURE_WINDOW,
) -> V2FeatureResult:
    return V2FeatureResult(
        "unavailable",
        reason,
        message,
        pd.DataFrame(columns=list(V2_FEATURE_NAMES)),
        pd.Series(dtype=bool),
        None,
        context,
        structure_window,
    )


def build_v2_features(
    candles: pd.DataFrame,
    decision_timestamp: pd.Timestamp,
    *,
    decision_time: pd.Timestamp | None = None,
    data_available_at: pd.Series | None = None,
    required_sessions: int = DEFAULT_CONTEXT_SESSIONS,
    max_gap_days: int = DEFAULT_MAX_GAP_DAYS,
    holidays: str | Iterable | None = None,
    special_sessions: str | Iterable = frozenset(),
    structure_window: int = DEFAULT_STRUCTURE_WINDOW,
    calendar: TradingCalendar | None = None,
    availability_policy: AvailabilityPolicy | None = None,
) -> V2FeatureResult:
    """Build the one-row v2 feature vector for the candle stamped `decision_timestamp`.

    `decision_time` defaults to candle close, plus an explicitly configured
    historical assumption delay. By default recorded availability is required.
    Historical mode models readiness only when the input has no availability
    metadata; it never replaces missing recorded values with assumed ones.
    `structure_window` (default 12) is the intraday structure window; other values
    are for separate training-only experiments and must be recorded with any
    dataset built from them (``V2FeatureResult.structure_window``).
    """
    structure_window = validate_structure_window(structure_window)
    policy = availability_policy or AvailabilityPolicy()
    decision = pd.Timestamp(decision_timestamp)
    decision = decision.tz_localize(IST) if decision.tzinfo is None else decision.tz_convert(IST)
    if decision_time is None:
        when = decision + CANDLE_STEP + policy.historical_delay
    else:
        when = pd.Timestamp(decision_time)
        when = when.tz_localize(IST) if when.tzinfo is None else when.tz_convert(IST)
    if when >= decision + 2 * CANDLE_STEP:
        return _unavailable(
            "decision_superseded",
            "Decision cannot be made at or after the following candle closes.",
            None,
            structure_window,
        )
    if (
        policy.mode == "recorded"
        and data_available_at is None
        and "data_available_at" not in candles.columns
    ):
        return _unavailable(
            "no_availability_metadata",
            "Recorded data availability is required unless historical mode is explicitly selected.",
            None,
            structure_window,
        )
    usable = _filter_available(candles, data_available_at, when, policy)
    context = build_session_context(
        usable,
        decision,
        required_sessions=required_sessions,
        max_gap_days=max_gap_days,
        holidays=holidays,
        special_sessions=special_sessions,
        calendar=calendar,
    )
    if not context.available:
        return _unavailable(
            context.reason_code or "context_unavailable",
            context.message,
            context,
            structure_window,
        )
    levels = prior_session_levels(context.context)
    stitched, session_ids, gaps, shift = stitch_overnight(context.context, context.current)
    features, mask = compute_v2_feature_frame(
        stitched,
        session_ids,
        gaps,
        structure_window=structure_window,
        prior_levels=levels,
    )
    row = features.iloc[[-1]]
    return V2FeatureResult(
        "available",
        None,
        "Features built from session context.",
        row,
        mask.iloc[-1],
        shift,
        context,
        structure_window,
        levels,
    )
