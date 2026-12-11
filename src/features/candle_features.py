"""Candle geometry and price-action features."""

from __future__ import annotations

import pandas as pd


def build_candle_features(frame: pd.DataFrame) -> pd.DataFrame:
    features = pd.DataFrame(index=frame.index)
    features["open"] = frame["open"]
    features["high"] = frame["high"]
    features["low"] = frame["low"]
    features["close"] = frame["close"]
    features["candle_body"] = frame["close"] - frame["open"]
    features["candle_body_pct"] = features["candle_body"] / frame["open"]
    features["upper_wick"] = frame["high"] - frame[["open", "close"]].max(axis=1)
    features["lower_wick"] = frame[["open", "close"]].min(axis=1) - frame["low"]
    features["candle_range"] = frame["high"] - frame["low"]
    features["candle_range_pct"] = features["candle_range"] / frame["close"]
    features["is_bullish"] = (frame["close"] > frame["open"]).astype("int8")
    features["is_bearish"] = (frame["close"] < frame["open"]).astype("int8")
    one_bar_return = frame["close"].pct_change()
    features["previous_candle_return"] = one_bar_return.shift(1)
    bullish = frame["close"] > frame["open"]
    bearish = frame["close"] < frame["open"]
    features["consecutive_bullish"] = bullish.groupby(
        (bullish != bullish.shift()).cumsum()
    ).cumsum().where(bullish, 0).astype("int16")
    features["consecutive_bearish"] = bearish.groupby(
        (bearish != bearish.shift()).cumsum()
    ).cumsum().where(bearish, 0).astype("int16")
    previous_high = frame["high"].shift(1)
    previous_low = frame["low"].shift(1)
    previous_open = frame["open"].shift(1)
    previous_close = frame["close"].shift(1)
    features["inside_bar"] = (
        (frame["high"] <= previous_high) & (frame["low"] >= previous_low)
    ).fillna(False).astype("int8")
    features["bullish_engulfing"] = (
        bullish & (frame["open"] <= previous_close)
        & (frame["close"] >= previous_open)
    ).fillna(False).astype("int8")
    features["bearish_engulfing"] = (
        bearish & (frame["open"] >= previous_close)
        & (frame["close"] <= previous_open)
    ).fillna(False).astype("int8")
    for window in (1, 3, 6, 12):
        features[f"return_{window}"] = frame["close"].pct_change(window)
    return features
