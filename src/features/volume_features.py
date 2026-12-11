"""Volume and activity features."""

from __future__ import annotations

import pandas as pd


def build_volume_features(frame: pd.DataFrame) -> pd.DataFrame:
    volume = frame["volume"]
    features = pd.DataFrame(index=frame.index)
    features["volume"] = volume
    volume_change = volume.pct_change(fill_method=None)
    features["volume_change"] = volume_change.mask(
        volume.eq(0) & volume.shift().eq(0), 0.0
    ).replace([float("inf"), -float("inf")], pd.NA)
    for window in (20, 50):
        average = volume.rolling(window, min_periods=window).mean()
        deviation = volume.rolling(window, min_periods=window).std()
        features[f"volume_sma_{window}"] = average
        ratio = volume / average.mask(average.eq(0))
        features[f"volume_ratio_{window}"] = ratio.mask(
            average.eq(0) & volume.eq(0), 0.0
        )
        zscore = (volume - average) / deviation.mask(deviation.eq(0))
        features[f"volume_zscore_{window}"] = zscore.mask(
            deviation.eq(0) & volume.eq(average), 0.0
        )
    return features
