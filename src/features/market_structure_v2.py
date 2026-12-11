"""v2 market structure (Design C): session-only structure plus raw prior-session levels.

* Intraday structure (bar-to-bar highs/lows, BOS, CHoCH, liquidity sweeps and
  ``structure_trend``) uses today's candles only. It never reads a prior session
  and carries no state across the overnight boundary.
* Reference features compare today's raw prices with the raw high, low and
  close of the most recent complete prior session. Nothing is shifted.
* Unavailable values are NaN. They are never zero- or forward-filled.

The v1 ``market_structure`` module is not used or changed here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

OHLC = ["open", "high", "low", "close"]
CANDLE_STEP = pd.Timedelta(minutes=5)
DEFAULT_STRUCTURE_WINDOW = 12

BAR_TO_BAR_FEATURES = ("higher_high", "higher_low", "lower_high", "lower_low")
STRUCTURE_FEATURES = (
    "structure_trend",
    "bullish_bos",
    "bearish_bos",
    "bullish_choch",
    "bearish_choch",
    "liquidity_sweep_high",
    "liquidity_sweep_low",
)
REFERENCE_FEATURES = (
    "dist_prev_high",
    "dist_prev_low",
    "dist_prev_close",
    "prev_range_position",
    "prev_high_sweep",
    "prev_low_sweep",
    "prev_high_break",
    "prev_low_break",
)


def validate_structure_window(window: int) -> int:
    if isinstance(window, bool) or not isinstance(window, (int, np.integer)) or window < 2:
        raise ValueError("structure_window must be an integer of at least 2.")
    return int(window)


def previous_bar_available(frame: pd.DataFrame, session_ids: pd.Series) -> pd.Series:
    """True where the previous row is the same session's candle exactly 5 minutes earlier.

    Both candles must have finite OHLC values. The first candle of every session is
    False, so no comparison ever crosses an overnight boundary or a missing candle.
    """
    stamps = pd.Series(pd.DatetimeIndex(frame.index), index=frame.index)
    finite = pd.Series(
        np.isfinite(frame[OHLC].to_numpy(dtype=float)).all(axis=1), index=frame.index
    )
    same_session = session_ids.eq(session_ids.shift())
    contiguous = stamps.diff().eq(CANDLE_STEP)
    return same_session & contiguous & finite & finite.shift(1, fill_value=False)


def build_session_structure_features(
    frame: pd.DataFrame,
    session_ids: pd.Series,
    window: int = DEFAULT_STRUCTURE_WINDOW,
) -> pd.DataFrame:
    """Session-scoped structure features for every row of ``frame``.

    ``window`` contiguous bars before the current bar define the prior high/low.
    A row is ready only when ``window + 1`` contiguous, finite, same-session bars end
    at it. Before that every structure value is NaN. ``structure_trend`` is NaN until
    the window is ready; afterwards 0 means "no break yet in this session", +1 and -1
    follow the last bullish or bearish close break. A hole in the session resets it.
    """
    window = validate_structure_window(window)
    names = [*BAR_TO_BAR_FEATURES, *STRUCTURE_FEATURES]
    out = pd.DataFrame(np.nan, index=frame.index, columns=names)
    previous_ok = previous_bar_available(frame, session_ids)

    for name, source in (
        ("higher_high", frame["high"] > frame["high"].shift(1)),
        ("higher_low", frame["low"] > frame["low"].shift(1)),
        ("lower_high", frame["high"] < frame["high"].shift(1)),
        ("lower_low", frame["low"] < frame["low"].shift(1)),
    ):
        out[name] = source.astype(float).where(previous_ok)

    for session_id in pd.unique(session_ids):
        rows = session_ids.eq(session_id).to_numpy()
        part = frame.loc[rows]
        ready = (
            previous_ok.loc[rows].astype(int).rolling(window).sum().eq(window).to_numpy()
        )
        prior_high = part["high"].rolling(window, min_periods=window).max().shift(1).to_numpy()
        prior_low = part["low"].rolling(window, min_periods=window).min().shift(1).to_numpy()
        high, low, close = (part[c].to_numpy(dtype=float) for c in ("high", "low", "close"))
        values = np.full((len(part), len(STRUCTURE_FEATURES)), np.nan)
        trend: int | None = None
        for position in range(len(part)):
            if not ready[position]:
                trend = None
                continue
            current = 0 if trend is None else trend
            up = close[position] > prior_high[position]
            down = close[position] < prior_low[position]
            sweep_high = high[position] > prior_high[position] and close[position] <= prior_high[position]
            sweep_low = low[position] < prior_low[position] and close[position] >= prior_low[position]
            bullish_bos = up and current >= 0
            bearish_bos = down and current <= 0
            bullish_choch = up and current < 0
            bearish_choch = down and current > 0
            if up:
                current = 1
            elif down:
                current = -1
            trend = current
            values[position] = [
                current, bullish_bos, bearish_bos, bullish_choch, bearish_choch,
                sweep_high, sweep_low,
            ]
        out.loc[rows, list(STRUCTURE_FEATURES)] = values
    return out


@dataclass(frozen=True)
class PriorSessionLevels:
    """Raw high, low and close of the most recent complete prior session."""

    session_date: date | None
    high: float
    low: float
    close: float

    @property
    def valid(self) -> bool:
        values = np.array([self.high, self.low, self.close], dtype=float)
        return bool(
            np.isfinite(values).all() and (values > 0).all() and self.high > self.low
        )


def prior_session_levels(context: pd.DataFrame) -> PriorSessionLevels | None:
    """Levels of the last session in ``context`` (raw, unshifted prices)."""
    if context.empty:
        return None
    last_day = context.index.date[-1]
    session = context.loc[context.index.date == last_day]
    return PriorSessionLevels(
        session_date=last_day,
        high=float(session["high"].max()),
        low=float(session["low"].min()),
        close=float(session["close"].iloc[-1]),
    )


def build_reference_features(
    frame: pd.DataFrame,
    session_ids: pd.Series,
    levels: PriorSessionLevels | None,
) -> pd.DataFrame:
    """Reference features for the rows of the last session in ``frame``.

    The last session must carry its original prices (``stitch_overnight`` guarantees
    it). Missing, non-positive, non-finite or zero-range levels make every value NaN.
    """
    out = pd.DataFrame(np.nan, index=frame.index, columns=list(REFERENCE_FEATURES))
    if levels is None or not levels.valid or frame.empty:
        return out
    pdh, pdl, pdc = levels.high, levels.low, levels.close
    finite = pd.Series(
        np.isfinite(frame[OHLC].to_numpy(dtype=float)).all(axis=1), index=frame.index
    )
    today = session_ids.eq(session_ids.iloc[-1])
    usable = today & finite
    high, low, close = frame["high"], frame["low"], frame["close"]
    out["dist_prev_high"] = (close / pdh - 1).where(usable)
    out["dist_prev_low"] = (close / pdl - 1).where(usable)
    out["dist_prev_close"] = (close / pdc - 1).where(usable)
    out["prev_range_position"] = ((close - pdl) / (pdh - pdl)).where(usable)
    out["prev_high_sweep"] = ((high > pdh) & (close <= pdh)).astype(float).where(usable)
    out["prev_low_sweep"] = ((low < pdl) & (close >= pdl)).astype(float).where(usable)
    can_break = usable & previous_bar_available(frame, session_ids)
    previous_close = close.shift(1)
    out["prev_high_break"] = (
        ((close > pdh) & (previous_close <= pdh)).astype(float).where(can_break)
    )
    out["prev_low_break"] = (
        ((close < pdl) & (previous_close >= pdl)).astype(float).where(can_break)
    )
    return out
