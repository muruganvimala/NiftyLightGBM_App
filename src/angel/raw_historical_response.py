"""Immutable response provenance for a future, separately approved transport.

This module does not send requests or obtain credentials.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json


SAFE_RESPONSE_HEADERS = frozenset(
    {"content-type", "content-encoding", "date", "x-request-id"}
)


class ProvenanceError(ValueError):
    """A captured response or its request context is invalid."""


def _aware(value: datetime, label: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ProvenanceError(f"{label} must be a timezone-aware datetime.")


@dataclass(frozen=True)
class HistoricalRequestContext:
    instrument: str
    series: str
    exchange: str
    symbol_token: str
    mapping_source: str
    interval: str
    from_date: str
    to_date: str
    mapping_observed_at: datetime | None = None

    def __post_init__(self) -> None:
        for label in (
            "instrument", "series", "exchange", "symbol_token",
            "mapping_source", "interval", "from_date", "to_date",
        ):
            value = getattr(self, label)
            if not isinstance(value, str) or not value.strip():
                raise ProvenanceError(f"{label} must be a non-empty string.")
        if not self.symbol_token.isascii() or not self.symbol_token.isdigit():
            raise ProvenanceError("symbol_token must contain only ASCII digits.")
        if self.mapping_observed_at is not None:
            _aware(self.mapping_observed_at, "mapping_observed_at")


@dataclass(frozen=True)
class CapturedHTTPResponse:
    """Entity-body bytes and metadata recorded after the response body was read."""

    raw_body: bytes = field(repr=False)
    http_status: int
    retrieved_at: datetime
    headers: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.raw_body, bytes):
            raise ProvenanceError("raw_body must be immutable bytes.")
        if isinstance(self.http_status, bool) or not isinstance(self.http_status, int):
            raise ProvenanceError("http_status must be an HTTP status integer.")
        if not 100 <= self.http_status <= 599:
            raise ProvenanceError("http_status must be between 100 and 599.")
        _aware(self.retrieved_at, "retrieved_at")
        if not isinstance(self.headers, tuple):
            raise ProvenanceError("headers must be immutable and allowlisted.")
        names: set[str] = set()
        for header in self.headers:
            if not isinstance(header, tuple) or len(header) != 2:
                raise ProvenanceError("Each response header must be a name/value pair.")
            name, value = header
            if not isinstance(name, str) or not isinstance(value, str):
                raise ProvenanceError("Response header names and values must be strings.")
            if name.lower() not in SAFE_RESPONSE_HEADERS or name.lower() in names:
                raise ProvenanceError("Response headers must be unique and allowlisted.")
            names.add(name.lower())
        object.__setattr__(self, "sha256", hashlib.sha256(self.raw_body).hexdigest())


@dataclass(frozen=True)
class HistoricalResponseRecord:
    request: HistoricalRequestContext
    response: CapturedHTTPResponse
    api_status: bool | None
    original_timestamps: tuple[str, ...] | None
    parse_error: str | None
    provider: str = field(default="angel_one", init=False)

    def require_success(self) -> None:
        if not 200 <= self.response.http_status < 300:
            raise ProvenanceError(f"HTTP response failed with status {self.response.http_status}.")
        if self.parse_error is not None:
            raise ProvenanceError(f"Response parsing failed: {self.parse_error}.")
        if self.api_status is not True:
            raise ProvenanceError("Angel API response did not indicate success.")


def record_response(
    request: HistoricalRequestContext, response: CapturedHTTPResponse
) -> HistoricalResponseRecord:
    """Inspect already-captured bytes while retaining failures and original data."""
    api_status: bool | None = None
    timestamps: tuple[str, ...] | None = None
    parse_error: str | None = None
    try:
        payload = json.loads(response.raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        parse_error = "invalid_json"
    else:
        if not isinstance(payload, dict) or not isinstance(payload.get("status"), bool):
            parse_error = "invalid_envelope"
        else:
            api_status = payload["status"]
            if api_status:
                rows = payload.get("data")
                if not isinstance(rows, list):
                    parse_error = "invalid_data"
                elif any(
                    not isinstance(row, list)
                    or len(row) != 6
                    or not isinstance(row[0], str)
                    or not row[0].strip()
                    for row in rows
                ):
                    parse_error = "invalid_candle_rows"
                else:
                    timestamps = tuple(row[0] for row in rows)
    return HistoricalResponseRecord(request, response, api_status, timestamps, parse_error)


def record_responses(
    observations: Sequence[tuple[HistoricalRequestContext, CapturedHTTPResponse]],
) -> tuple[HistoricalResponseRecord, ...]:
    """Preserve each captured response separately, including failures."""
    if not observations:
        raise ProvenanceError("No captured responses were supplied.")
    return tuple(record_response(request, response) for request, response in observations)
