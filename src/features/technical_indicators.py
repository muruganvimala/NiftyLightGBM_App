"""Causal technical indicators calculated from current and prior candles."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    loss = -delta.clip(upper=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    relative_strength = gain / loss.replace(0, np.nan)
    result = 100 - (100 / (1 + relative_strength))
    result = result.where(loss.ne(0), 100.0)
    return result.mask(gain.eq(0) & loss.eq(0), 50.0)


def _adx(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = frame["high"], frame["low"], frame["close"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    true_range = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = true_range.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean() / atr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean() / atr.replace(0, np.nan)
    denominator = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / denominator
    return dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def build_technical_features(frame: pd.DataFrame) -> pd.DataFrame:
    features = pd.DataFrame(index=frame.index)
    close = frame["close"]
    for period in (5, 9, 20, 50):
        ema = close.ewm(span=period, min_periods=period, adjust=False).mean()
        features[f"ema_{period}"] = ema
        features[f"close_to_ema_{period}"] = close / ema - 1
    for period in (7, 14):
        features[f"rsi_{period}"] = _rsi(close, period)
    for period in (3, 6, 12, 24):
        features[f"roc_{period}"] = close.pct_change(period)
    macd_fast = close.ewm(span=12, min_periods=12, adjust=False).mean()
    macd_slow = close.ewm(span=26, min_periods=26, adjust=False).mean()
    features["macd"] = macd_fast - macd_slow
    features["macd_signal"] = features["macd"].ewm(
        span=9, min_periods=9, adjust=False
    ).mean()
    features["macd_histogram"] = features["macd"] - features["macd_signal"]
    features["rsi_14"] = _rsi(close, 14)
    previous_close = close.shift()
    true_range = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - previous_close).abs(),
            (frame["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    features["atr_14"] = true_range.ewm(
        alpha=1 / 14, min_periods=14, adjust=False
    ).mean()
    features["atr_pct"] = features["atr_14"] / close
    middle = close.rolling(20, min_periods=20).mean()
    deviation = close.rolling(20, min_periods=20).std()
    features["bollinger_middle"] = middle
    features["bollinger_upper"] = middle + 2 * deviation
    features["bollinger_lower"] = middle - 2 * deviation
    features["bollinger_width"] = (
        features["bollinger_upper"] - features["bollinger_lower"]
    ) / middle
    features["bollinger_percent_b"] = (
        (close - features["bollinger_lower"])
        / (features["bollinger_upper"] - features["bollinger_lower"]).replace(0, np.nan)
    )
    features["adx_14"] = _adx(frame, 14)
    return features
