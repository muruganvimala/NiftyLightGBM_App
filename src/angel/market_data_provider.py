"""Fail-closed Angel One adapter and offline raw-response mapping."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
import hashlib
import json
import math
from typing import Protocol

from src.market_data import (
    Candle,
    EvidenceStatus,
    ProviderCapabilities,
    TimestampConvention,
    require_native_history,
)


class HistoricalFetcher(Protocol):
    """The existing fetcher's public call shape, without importing its settings."""

    def fetch(
        self,
        symbol_token: str,
        start_date: date,
        end_date: date,
        exchange: str,
        from_time: time | None = None,
    ) -> object: ...


class AngelAdapterError(ValueError):
    """An Angel response or its provenance cannot be mapped safely."""


class AngelOneMarketDataProvider:
    """Adapter shell; fetching remains disabled until its evidence gaps are resolved."""

    def __init__(self, fetcher: HistoricalFetcher) -> None:
        self._fetcher = fetcher

    def capabilities(
        self, instrument: str, series: str, interval: timedelta
    ) -> ProviderCapabilities:
        return ProviderCapabilities()

    def fetch_history(
        self,
        instrument: str,
        series: str,
        interval: timedelta,
        start: datetime,
        end: datetime,
    ) -> Sequence[Candle]:
        require_native_history(self.capabilities(instrument, series, interval))
        raise AngelAdapterError(
            "Historical fetcher does not expose raw response bytes, raw timestamps "
            "and per-response retrieval times; fetching is disabled."
        )


def _price(value: object, field: str, *, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise AngelAdapterError(f"{field} must be a finite number.")
    try:
        number = float(value)
    except (ValueError, OverflowError) as exc:
        raise AngelAdapterError(f"{field} must be a finite number.") from exc
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        raise AngelAdapterError(f"{field} must be finite and {'non-negative' if allow_zero else 'positive'}.")
    return number


def map_raw_response(
    raw_response: bytes,
    *,
    instrument: str,
    series: str,
    interval: timedelta,
    retrieved_at: datetime,
) -> tuple[Candle, ...]:
    """Map supplied response bytes for offline inspection, not feature use."""
    for label, value in (("instrument", instrument), ("series", series)):
        if not isinstance(value, str) or not value.strip():
            raise AngelAdapterError(f"{label} must be a non-empty string.")
    if not isinstance(interval, timedelta) or interval <= timedelta(0):
        raise AngelAdapterError("interval must be positive.")
    if (
        not isinstance(retrieved_at, datetime)
        or retrieved_at.tzinfo is None
        or retrieved_at.utcoffset() is None
    ):
        raise AngelAdapterError("retrieved_at must be a timezone-aware observation time.")
    if not isinstance(raw_response, bytes):
        raise AngelAdapterError("raw_response must contain the original response bytes.")
    try:
        response = json.loads(raw_response)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AngelAdapterError("Invalid JSON response.") from exc
    if not isinstance(response, dict) or response.get("status") is not True:
        raise AngelAdapterError("Angel response does not indicate success.")
    data = response.get("data")
    if not isinstance(data, list) or not data:
        raise AngelAdapterError("Angel response does not contain candle rows.")

    response_hash = hashlib.sha256(raw_response).hexdigest()
    candles: list[Candle] = []
    for row in data:
        if not isinstance(row, list) or len(row) != 6:
            raise AngelAdapterError("Angel candle row must contain six fields.")
        raw_timestamp, open_value, high_value, low_value, close_value, volume_value = row
        if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
            raise AngelAdapterError("Candle raw timestamp must be a non-empty string.")
        open_ = _price(open_value, "open")
        high = _price(high_value, "high")
        low = _price(low_value, "low")
        close = _price(close_value, "close")
        if high < max(open_, close, low) or low > min(open_, close, high):
            raise AngelAdapterError("Invalid OHLC relationship.")
        volume = None if volume_value is None else _price(volume_value, "volume", allow_zero=True)
        candles.append(
            Candle(
                provider="angel_one",
                instrument=instrument,
                series=series,
                interval=interval,
                raw_timestamp=raw_timestamp,
                timestamp_timezone=None,
                timezone_status=EvidenceStatus.UNKNOWN,
                timestamp_convention=TimestampConvention.UNKNOWN,
                convention_status=EvidenceStatus.UNKNOWN,
                timestamp=None,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
                retrieved_at=retrieved_at,
                raw_response_sha256=response_hash,
            )
        )
    return tuple(candles)
