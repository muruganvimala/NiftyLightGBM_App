"""Generate a current next-candle classification from completed candles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import settings
from src.features.feature_builder import FeatureBuilder
from src.training.model_manager import ModelManager
from src.utils.validators import (
    V1_MINIMUM_CONTIGUOUS_CANDLES,
    assess_v1_availability,
    contiguous_block_length,
    validate_feature_columns,
)

IST = "Asia/Kolkata"


def _to_ist(value: pd.Timestamp) -> pd.Timestamp:
    if value.tzinfo is None:
        return value.tz_localize(IST)
    return value.tz_convert(IST)


def predict_latest(
    candles: pd.DataFrame,
    model_path: Path | None = None,
    current_time: pd.Timestamp | None = None,
) -> dict[str, Any]:
    bundle = ModelManager(model_path).load()
    features = FeatureBuilder().build(candles)
    latest_timestamp = _to_ist(pd.Timestamp(candles.index[-1]))
    now = _to_ist(pd.Timestamp.now(tz=IST) if current_time is None else pd.Timestamp(current_time))
    if latest_timestamp > now:
        raise ValueError("Latest candle timestamp is in the future.")
    if latest_timestamp + pd.Timedelta(minutes=5) > now:
        raise ValueError("Latest candle is not yet complete.")
    age = now - latest_timestamp
    if age > pd.Timedelta(minutes=settings.max_prediction_age_minutes):
        raise ValueError(
            f"Latest candle is stale ({age.total_seconds() / 60:.1f} minutes old; "
            f"maximum {settings.max_prediction_age_minutes} minutes)."
        )
    candle_index = pd.DatetimeIndex([_to_ist(pd.Timestamp(v)) for v in candles.index])
    feature_index = pd.DatetimeIndex([_to_ist(pd.Timestamp(v)) for v in features.index])
    unavailable = assess_v1_availability(candle_index, feature_index)
    if unavailable is not None:
        reason_code, message = unavailable
        return {
            "status": "unavailable",
            "available": False,
            "reason_code": reason_code,
            "message": message,
            "latest_completed_candle_timestamp": latest_timestamp.isoformat(),
            "contiguous_candles": contiguous_block_length(candle_index),
            "required_contiguous_candles": V1_MINIMUM_CONTIGUOUS_CANDLES,
            "model_window": "13:20-15:20 IST",
        }
    expected = bundle["feature_names"]
    missing = set(expected).difference(features.columns)
    if missing:
        raise ValueError(f"Feature builder is missing model columns: {sorted(missing)}")
    ordered = features.loc[:, expected]
    validate_feature_columns(expected, list(ordered.columns))
    latest = ordered.iloc[[-1]]
    encoded = int(bundle["model"].predict(latest)[0])
    probabilities = bundle["model"].predict_proba(latest)[0]
    classes = bundle["classes"]
    if encoded < 0 or encoded >= len(classes):
        raise ValueError(f"Model returned unknown encoded class {encoded}.")
    class_names = {"DOWN": "DOWN", "SIDEWAYS": "SIDEWAYS", "UP": "UP"}
    probability_map = {}
    for class_id, probability in zip(classes, probabilities, strict=True):
        name = (
            class_names[("DOWN", "SIDEWAYS", "UP")[int(class_id)]]
            if isinstance(class_id, (int, float))
            else str(class_id)
        )
        probability_map[name] = float(probability)
    predicted_name = (
        class_names[("DOWN", "SIDEWAYS", "UP")[encoded]]
        if all(isinstance(value, (int, float)) for value in classes)
        else str(classes[encoded])
    )
    max_probability = float(probabilities.max())
    return {
        "timestamp": latest_timestamp.isoformat(),
        "latest_completed_candle_timestamp": latest_timestamp.isoformat(),
        "prediction": predicted_name,
        "probabilities": probability_map,
        "probabilities_sum": float(probabilities.sum()),
        "maximum_probability": max_probability,
        "sideways_threshold": settings.sideways_threshold,
    }
