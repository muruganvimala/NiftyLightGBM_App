"""Next-bar open-to-close paper backtest for close-of-bar model predictions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import settings
from src.features.feature_builder import FeatureBuilder
from src.labeling.target_generator import TargetGenerator
from src.training.model_manager import ModelManager


def backtest(
    candles: pd.DataFrame,
    model_path: Path | None = None,
    fee_bps: float = settings.fee_bps,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if fee_bps < 0:
        raise ValueError("fee_bps must be non-negative.")
    bundle = ModelManager(model_path).load()
    data = candles.set_index("timestamp") if "timestamp" in candles.columns else candles
    features = FeatureBuilder().build(data)
    labels = TargetGenerator().build(data).reindex(features.index)
    expected = bundle["feature_names"]
    if set(expected).difference(features.columns):
        raise ValueError("Backtest feature schema does not match the saved model.")
    ordered = features.loc[:, expected]
    encoded = bundle["model"].predict(ordered).astype(int)
    signal_predictions = pd.Series(
        [bundle["classes"][value] for value in encoded], index=ordered.index, name="prediction"
    )
    signal_position = signal_predictions.map({"UP": 1.0, "DOWN": -1.0, "SIDEWAYS": 0.0})
    position = signal_position.shift(1).reindex(data.index)
    predictions = signal_predictions.shift(1).reindex(data.index)
    actual = labels.shift(1).reindex(data.index)
    bar_return = data["close"].div(data["open"]).sub(1)
    turnover = position.diff().abs()
    turnover = turnover.fillna(position.abs())
    net_returns = position * bar_return - turnover * (fee_bps / 10_000)
    results = pd.DataFrame(
        {
            "actual": actual,
            "prediction": predictions,
            "position": position,
            "gross_return": position * bar_return,
            "net_return": net_returns,
            "equity": (1 + net_returns.fillna(0)).cumprod(),
            "signal_timestamp": pd.Series(features.index, index=features.index).shift(1).reindex(data.index),
        },
        index=data.index,
    ).dropna(subset=["net_return"])
    summary = {
        "bars": len(results),
        "total_return": float(results["equity"].iloc[-1] - 1) if len(results) else 0.0,
        "max_drawdown": float(
            (results["equity"] / results["equity"].cummax() - 1).min()
        ) if len(results) else 0.0,
        "win_rate": float((results["net_return"] > 0).mean()) if len(results) else 0.0,
        "fee_bps": fee_bps,
    }
    return results, summary
