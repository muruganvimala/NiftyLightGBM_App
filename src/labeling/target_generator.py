"""Generate next-candle direction labels without exposing future data as features."""

from __future__ import annotations

import pandas as pd

from config.settings import settings

UP = "UP"
DOWN = "DOWN"
SIDEWAYS = "SIDEWAYS"
CLASS_ORDER = (DOWN, SIDEWAYS, UP)


class TargetGenerator:
    def __init__(self, sideways_threshold: float = settings.sideways_threshold) -> None:
        if sideways_threshold < 0:
            raise ValueError("sideways_threshold must be non-negative.")
        self.sideways_threshold = sideways_threshold

    def build(self, frame: pd.DataFrame) -> pd.Series:
        """Label row t by close[t+1]/close[t]-1; final row has no known target."""
        data = frame.set_index("timestamp") if "timestamp" in frame.columns else frame
        if "close" not in data.columns:
            raise ValueError("Target generation requires a close column.")
        next_return = data["close"].shift(-1).div(data["close"]).sub(1)
        labels = pd.Series(pd.NA, index=data.index, dtype="object", name="target")
        if isinstance(data.index, pd.DatetimeIndex):
            valid_next = pd.Series(
                [
                    position + 1 < len(data.index)
                    and data.index[position + 1] - timestamp
                    == pd.Timedelta(minutes=5)
                    for position, timestamp in enumerate(data.index)
                ],
                index=data.index,
                dtype=bool,
            )
        else:
            valid_next = pd.Series(
                [position < len(data.index) - 1 for position in range(len(data.index))],
                index=data.index,
                dtype=bool,
            )
        next_return = next_return.where(valid_next)
        labels.loc[next_return > self.sideways_threshold] = UP
        labels.loc[next_return < -self.sideways_threshold] = DOWN
        labels.loc[next_return.abs() <= self.sideways_threshold] = SIDEWAYS
        return labels

    def build_numeric(self, frame: pd.DataFrame) -> pd.Series:
        labels = self.build(frame)
        mapping = {DOWN: 0, SIDEWAYS: 1, UP: 2}
        return labels.map(mapping).astype("Int64").rename("target")
