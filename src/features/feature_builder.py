"""Build the model's ordered, leakage-safe feature matrix."""

from __future__ import annotations

import pandas as pd

from src.features.candle_features import build_candle_features
from src.features.market_structure import build_market_structure_features
from src.features.technical_indicators import build_technical_features
from src.utils.validators import validate_ohlcv_columns


class FeatureBuilder:
    def build(self, frame: pd.DataFrame, *, drop_warmup: bool = True) -> pd.DataFrame:
        validate_ohlcv_columns(frame)
        data = frame.copy()
        if "timestamp" in data.columns:
            data = data.set_index("timestamp")
        if not data.index.is_monotonic_increasing:
            raise ValueError("Feature input must be sorted chronologically.")
        block_ids = (
            data.index.to_series().diff()
            .ne(pd.Timedelta(minutes=5))
            .cumsum()
        )
        frames = []
        for _, block in data.groupby(block_ids):
            block_features = pd.concat(
                [
                    build_candle_features(block),
                    build_technical_features(block),
                    build_market_structure_features(block),
                ],
                axis=1,
            )
            frames.append(block_features)
        features = pd.concat(frames).sort_index()
        features = features.replace([float("inf"), -float("inf")], pd.NA)
        if drop_warmup:
            features = features.dropna()
        return features
