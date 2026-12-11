"""Resample candles without filling or fabricating absent observations."""

from __future__ import annotations

import pandas as pd

from src.utils.validators import validate_ohlcv_columns


def resample_ohlcv(frame: pd.DataFrame, interval: str = "5min") -> pd.DataFrame:
    validate_ohlcv_columns(frame)
    data = frame.copy()
    if "timestamp" in data.columns:
        data = data.set_index("timestamp")
    data = data.sort_index()
    output = data.resample(interval, label="left", closed="left").agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }
    )
    return output.dropna(subset=["open", "high", "low", "close"])
