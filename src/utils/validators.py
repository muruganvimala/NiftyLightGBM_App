"""Validation helpers shared by data and model workflows."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

OHLCV_COLUMNS = ("open", "high", "low", "close", "volume")


def validate_ohlcv_columns(frame: pd.DataFrame) -> None:
    missing = [column for column in OHLCV_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"OHLCV data is missing columns: {', '.join(missing)}")


V1_MINIMUM_CONTIGUOUS_CANDLES = 50
V1_WINDOW_START = (13, 20)
V1_WINDOW_END = (15, 20)
SESSION_OPEN = (9, 15)


def contiguous_block_length(index: pd.DatetimeIndex) -> int:
    """Count trailing candles separated by exactly five minutes."""
    if len(index) == 0:
        return 0
    steps = pd.Series(index).diff().iloc[1:]
    breaks = steps.ne(pd.Timedelta(minutes=5)).to_numpy()
    if not breaks.any():
        return len(index)
    last_break = len(breaks) - 1 - int(breaks[::-1].argmax())
    return len(index) - (last_break + 1)


def assess_v1_availability(
    candle_index: pd.DatetimeIndex, feature_index: pd.DatetimeIndex
) -> tuple[str, str] | None:
    """Return (reason_code, message) when v1 must not predict, else None.

    Both indexes must be tz-aware Asia/Kolkata and sorted.
    """
    latest = candle_index[-1]
    block = contiguous_block_length(candle_index)
    if block < V1_MINIMUM_CONTIGUOUS_CANDLES:
        block_start = candle_index[len(candle_index) - block]
        session_open = latest.normalize() + pd.Timedelta(
            hours=SESSION_OPEN[0], minutes=SESSION_OPEN[1]
        )
        if block_start > session_open and block_start.date() == latest.date():
            return (
                "intraday_gap",
                f"Only {block} contiguous candles since an intra-day gap; "
                f"{V1_MINIMUM_CONTIGUOUS_CANDLES} required.",
            )
        return (
            "warmup_incomplete",
            f"Only {block} contiguous candles; "
            f"{V1_MINIMUM_CONTIGUOUS_CANDLES} required.",
        )
    if len(feature_index) == 0 or feature_index[-1] != latest:
        return (
            "feature_row_stale",
            "No feature row exists for the latest completed candle "
            f"{latest.isoformat()}.",
        )
    clock = (latest.hour, latest.minute)
    if not V1_WINDOW_START <= clock <= V1_WINDOW_END:
        return (
            "outside_model_window",
            f"Candle {latest.strftime('%H:%M')} IST is outside the v1 decision "
            "window 13:20-15:20 IST.",
        )
    return None


def validate_feature_columns(
    expected: Sequence[str], actual: Sequence[str]
) -> None:
    if list(expected) != list(actual):
        raise ValueError(
            "Feature columns do not match the model schema. "
            f"Expected {list(expected)}, received {list(actual)}."
        )
