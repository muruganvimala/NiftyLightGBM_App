"""Causal intraday context and rolling price structure."""

from __future__ import annotations

import pandas as pd


def build_market_structure_features(
    frame: pd.DataFrame, structure_window: int = 12
) -> pd.DataFrame:
    if structure_window < 2:
        raise ValueError("structure_window must be at least 2.")
    features = pd.DataFrame(index=frame.index)
    index = pd.DatetimeIndex(frame.index)
    features["minute_of_day"] = index.hour * 60 + index.minute
    features["day_of_week"] = index.day_of_week
    minute_of_day = index.hour * 60 + index.minute
    features["session_progress"] = pd.Series(
        (minute_of_day - 9 * 60 - 15) / (6 * 60 + 15), index=index
    ).clip(0, 1)
    for window in (12, 36):
        rolling_high = frame["high"].rolling(window, min_periods=window).max()
        rolling_low = frame["low"].rolling(window, min_periods=window).min()
        features[f"distance_to_high_{window}"] = frame["close"] / rolling_high - 1
        features[f"distance_to_low_{window}"] = frame["close"] / rolling_low - 1
        features[f"rolling_range_{window}"] = (rolling_high - rolling_low) / frame["close"]
        features[f"rolling_support_{window}"] = rolling_low
        features[f"rolling_resistance_{window}"] = rolling_high
        features[f"distance_to_support_{window}"] = frame["close"] / rolling_low - 1
        features[f"distance_to_resistance_{window}"] = rolling_high / frame["close"] - 1
    previous_high = frame["high"].shift(1)
    previous_low = frame["low"].shift(1)
    features["higher_high"] = (frame["high"] > previous_high).astype("int8")
    features["higher_low"] = (frame["low"] > previous_low).astype("int8")
    features["lower_high"] = (frame["high"] < previous_high).astype("int8")
    features["lower_low"] = (frame["low"] < previous_low).astype("int8")

    prior_high = frame["high"].rolling(
        structure_window, min_periods=structure_window
    ).max().shift(1)
    prior_low = frame["low"].rolling(
        structure_window, min_periods=structure_window
    ).min().shift(1)
    bullish_break = frame["close"] > prior_high
    bearish_break = frame["close"] < prior_low
    trend = 0
    trends: list[int] = []
    bullish_bos: list[int] = []
    bearish_bos: list[int] = []
    bullish_choch: list[int] = []
    bearish_choch: list[int] = []
    for up, down in zip(bullish_break.fillna(False), bearish_break.fillna(False), strict=True):
        bullish_bos.append(int(bool(up) and trend >= 0))
        bearish_bos.append(int(bool(down) and trend <= 0))
        bullish_choch.append(int(bool(up) and trend < 0))
        bearish_choch.append(int(bool(down) and trend > 0))
        if up:
            trend = 1
        elif down:
            trend = -1
        trends.append(trend)
    features["structure_trend"] = trends
    features["bullish_bos"] = bullish_bos
    features["bearish_bos"] = bearish_bos
    features["bullish_choch"] = bullish_choch
    features["bearish_choch"] = bearish_choch
    features["liquidity_sweep_high"] = (
        (frame["high"] > prior_high) & (frame["close"] <= prior_high)
    ).fillna(False).astype("int8")
    features["liquidity_sweep_low"] = (
        (frame["low"] < prior_low) & (frame["close"] >= prior_low)
    ).fillna(False).astype("int8")
    return features
