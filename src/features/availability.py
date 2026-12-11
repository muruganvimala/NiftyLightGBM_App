"""Explicit availability assumptions for historical and recorded candles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

AvailabilityMode = Literal["recorded", "historical_assume_close"]


@dataclass(frozen=True)
class AvailabilityPolicy:
    """Recorded arrival by default; historical mode models a fixed close delay."""

    mode: AvailabilityMode = "recorded"
    historical_delay: pd.Timedelta = pd.Timedelta(0)

    def __post_init__(self) -> None:
        if self.mode not in ("recorded", "historical_assume_close"):
            raise ValueError(f"Unknown availability mode: {self.mode!r}.")
        delay = pd.Timedelta(self.historical_delay)
        if pd.isna(delay) or delay < pd.Timedelta(0):
            raise ValueError("historical_delay must be a non-negative duration.")
        if self.mode == "recorded" and delay != pd.Timedelta(0):
            raise ValueError("historical_delay is only valid for historical mode.")
        object.__setattr__(self, "historical_delay", delay)


def effective_readiness(
    index: pd.DatetimeIndex,
    recorded: pd.Series | None,
    policy: AvailabilityPolicy,
) -> tuple[pd.Series, str]:
    """Return readiness for a decision, not a fabricated arrival timestamp."""
    end = pd.Series(index + pd.Timedelta(minutes=5), index=index)
    if recorded is None:
        if policy.mode == "historical_assume_close":
            return end + policy.historical_delay, "historical_assumption"
        return pd.Series(pd.NaT, index=index, dtype=end.dtype), "recorded"
    parsed = pd.to_datetime(recorded, errors="coerce", utc=True).dt.tz_convert(index.tz)
    if (recorded.notna() & parsed.isna()).any():
        raise ValueError("data_available_at contains invalid timestamps.")
    if (parsed.notna() & (parsed < end)).any():
        raise ValueError("data_available_at cannot precede the candle close.")
    return parsed, "recorded"
