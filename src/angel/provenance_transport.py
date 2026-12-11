"""Capture an already-returned HTTP response without issuing requests."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from src.angel.market_data_provider import map_raw_response
from src.angel.raw_historical_response import (
    SAFE_RESPONSE_HEADERS,
    CapturedHTTPResponse,
    HistoricalRequestContext,
    HistoricalResponseRecord,
    ProvenanceError,
    record_response,
)
from src.market_data import Candle


class HTTPResponse(Protocol):
    """The response attributes needed before any JSON decoding."""

    @property
    def content(self) -> bytes: ...

    @property
    def status_code(self) -> int: ...

    @property
    def headers(self) -> Mapping[str, str]: ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class CapturedAttempt:
    request: HistoricalRequestContext
    response: CapturedHTTPResponse

    def parse(self) -> HistoricalResponseRecord:
        return record_response(self.request, self.response)

    def map_five_minute_candles(self) -> tuple[Candle, ...]:
        """Map a captured FIVE_MINUTE request for offline inspection only."""
        if self.request.interval != "FIVE_MINUTE":
            raise ProvenanceError("Only a FIVE_MINUTE request can use this mapping.")
        record = self.parse()
        record.require_success()
        candles = map_raw_response(
            record.response.raw_body,
            instrument=record.request.instrument,
            series=record.request.series,
            interval=timedelta(minutes=5),
            retrieved_at=record.response.retrieved_at,
        )
        if any(c.raw_response_sha256 != record.response.sha256 for c in candles):
            raise ProvenanceError("Mapped candle response hash does not match the capture.")
        return candles


def capture_attempt(
    request: HistoricalRequestContext,
    response: HTTPResponse,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> CapturedAttempt:
    """Capture one response attempt; the caller owns request and retry handling."""
    body = response.content
    retrieved_at = clock()
    headers: list[tuple[str, str]] = []
    for name, value in response.headers.items():
        if not isinstance(name, str):
            raise ProvenanceError("Response header names must be strings.")
        if name.lower() in SAFE_RESPONSE_HEADERS:
            headers.append((name, value))
    capture = CapturedHTTPResponse(
        raw_body=body,
        http_status=response.status_code,
        retrieved_at=retrieved_at,
        headers=tuple(headers),
    )
    return CapturedAttempt(request=request, response=capture)
