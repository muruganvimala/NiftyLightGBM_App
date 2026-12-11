"""Provider-neutral candle contracts and offline validation.

No broker integration or calendar assumptions are made in this module.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
import math
import re
from typing import Protocol


class EvidenceStatus(str, Enum):
    VERIFIED = "verified"
    ASSUMED = "assumed"
    UNKNOWN = "unknown"


class TimestampConvention(str, Enum):
    START = "start"
    END = "end"
    UNKNOWN = "unknown"


class CapabilityStatus(str, Enum):
    VERIFIED = "verified"
    UNKNOWN = "unknown"
    NOT_SUPPORTED = "not_supported"


@dataclass(frozen=True)
class ProviderCapabilities:
    """Capabilities scoped to the instrument, series and interval requested."""

    native_historical: CapabilityStatus = CapabilityStatus.UNKNOWN
    native_live_candles: CapabilityStatus = CapabilityStatus.UNKNOWN
    live_quotes: CapabilityStatus = CapabilityStatus.UNKNOWN


class CapabilityError(ValueError):
    """A requested provider capability is not verified."""


def require_native_history(capabilities: ProviderCapabilities) -> None:
    if capabilities.native_historical is not CapabilityStatus.VERIFIED:
        raise CapabilityError(
            "Native historical candle capability is not verified: "
            f"{capabilities.native_historical!r}."
        )


@dataclass(frozen=True)
class Candle:
    """One provider observation; timestamp is normalized only with verified semantics."""

    provider: str
    instrument: str
    series: str
    interval: timedelta
    raw_timestamp: str
    timestamp_timezone: str | None
    timezone_status: EvidenceStatus
    timestamp_convention: TimestampConvention
    convention_status: EvidenceStatus
    timestamp: datetime | None
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    retrieved_at: datetime
    raw_response_sha256: str


class IMarketDataProvider(Protocol):
    """Contract only; implementations must not imply unsupported capabilities."""

    def capabilities(
        self, instrument: str, series: str, interval: timedelta
    ) -> ProviderCapabilities: ...

    def fetch_history(
        self,
        instrument: str,
        series: str,
        interval: timedelta,
        start: datetime,
        end: datetime,
    ) -> Sequence[Candle]: ...


class CandleValidationError(ValueError):
    """Candle data or its expected timestamp grid is invalid."""


def _utc(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise CandleValidationError(f"{label} must be a timezone-aware datetime.")
    return value.astimezone(timezone.utc)


def _number(value: float, label: str, *, positive: bool) -> None:
    if isinstance(value, bool):
        raise CandleValidationError(f"{label} must be a finite number.")
    try:
        valid = math.isfinite(value) and (value > 0 if positive else value >= 0)
    except (TypeError, OverflowError):
        valid = False
    if not valid:
        constraint = "positive" if positive else "non-negative"
        raise CandleValidationError(f"{label} must be finite and {constraint}.")


def validate_candles(
    candles: Sequence[Candle], *, expected_timestamps: Sequence[datetime]
) -> None:
    """Reject invalid rows and any difference from an explicit expected grid.

    The caller must supply the complete, authoritative grid for the requested
    scope; no session, timezone or missing candle is inferred here.
    """
    if not expected_timestamps:
        raise CandleValidationError("The expected timestamp grid must not be empty.")
    expected = [_utc(value, "Expected timestamp") for value in expected_timestamps]
    if any(left >= right for left, right in zip(expected, expected[1:])):
        raise CandleValidationError("Expected timestamps must be unique and ordered.")

    seen: set[datetime] = set()
    previous: datetime | None = None
    identity: tuple[str, str, str, timedelta, TimestampConvention] | None = None
    for row in candles:
        for label in ("provider", "instrument", "series", "raw_timestamp"):
            value = getattr(row, label)
            if not isinstance(value, str) or not value.strip():
                raise CandleValidationError(f"{label} must be a non-empty string.")
        if not isinstance(row.interval, timedelta) or row.interval <= timedelta(0):
            raise CandleValidationError("Candle interval must be positive.")
        if (
            row.timezone_status is not EvidenceStatus.VERIFIED
            or not isinstance(row.timestamp_timezone, str)
            or not row.timestamp_timezone.strip()
            or row.convention_status is not EvidenceStatus.VERIFIED
            or (
                row.timestamp_convention is not TimestampConvention.START
                and row.timestamp_convention is not TimestampConvention.END
            )
        ):
            raise CandleValidationError("Candle timestamp semantics are not verified.")
        if row.timestamp is None:
            raise CandleValidationError("Candle timestamp has not been normalized.")
        instant = _utc(row.timestamp, "Candle timestamp")
        _utc(row.retrieved_at, "Retrieval timestamp")
        if not isinstance(row.raw_response_sha256, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", row.raw_response_sha256
        ):
            raise CandleValidationError("Raw response SHA-256 must be 64 hexadecimal characters.")
        for label in ("open", "high", "low", "close"):
            _number(getattr(row, label), label, positive=True)
        if row.high < max(row.open, row.close, row.low) or row.low > min(
            row.open, row.close, row.high
        ):
            raise CandleValidationError("Invalid OHLC relationship.")
        if row.volume is not None:
            _number(row.volume, "volume", positive=False)

        row_identity = (
            row.provider, row.instrument, row.series, row.interval, row.timestamp_convention
        )
        if identity is None:
            identity = row_identity
        elif row_identity != identity:
            raise CandleValidationError(
                "Candle batch mixes providers, instruments, series, intervals or conventions."
            )
        if instant in seen:
            raise CandleValidationError(f"Duplicate candle timestamp: {instant.isoformat()}.")
        if previous is not None and instant < previous:
            raise CandleValidationError(f"Out-of-order candle timestamp: {instant.isoformat()}.")
        seen.add(instant)
        previous = instant

    expected_set = set(expected)
    missing = expected_set - seen
    unexpected = seen - expected_set
    if missing or unexpected:
        raise CandleValidationError(
            f"Candle grid mismatch: {len(missing)} missing and "
            f"{len(unexpected)} unexpected timestamps."
        )
