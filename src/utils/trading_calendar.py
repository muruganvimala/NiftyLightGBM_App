"""Versioned NSE trading calendar with explicit session dates and types.

The calendar answers one question for any date: is there a trading session, of what
kind, and with which candle grid? It never assumes that every weekday is a session
and never assumes that every weekend is closed.

* Regular sessions are weekdays that are not listed holidays (09:15-15:30 IST).
* ``special_sessions`` list every exception explicitly: full-length special
  sessions (for example a Saturday), Muhurat sessions, shortened sessions.
* Dates outside the stated coverage are *unknown*, never assumed.
* Each entry carries a verification status. A calendar is **verified** only if its
  source and every entry are marked ``verified``. Entries that were merely observed
  in candle data are ``observed`` and are not authoritative.

The calendar content is fingerprinted (``calendar_id``) so that training and live
inference can record exactly which calendar produced a feature row.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from src.utils.logger import get_logger

logger = get_logger(__name__)

IST = "Asia/Kolkata"
CANDLE_MINUTES = 5
REGULAR_OPEN = time(9, 15)
REGULAR_CLOSE = time(15, 30)

REGULAR = "regular"
SPECIAL_FULL = "special_full"
MUHURAT = "muhurat"
SHORTENED = "shortened"
SPECIAL_OTHER = "special"
SESSION_TYPES = frozenset({REGULAR, SPECIAL_FULL, MUHURAT, SHORTENED, SPECIAL_OTHER})
# Only these have the standard 09:15-15:30 grid that v2 features and context assume.
STANDARD_GRID_TYPES = frozenset({REGULAR, SPECIAL_FULL})

STATUS_VERIFIED = "verified"
STATUS_OBSERVED = "observed"
STATUSES = frozenset({STATUS_VERIFIED, STATUS_OBSERVED})

KIND_SESSION = "session"
KIND_CLOSED = "closed"
KIND_UNKNOWN = "unknown"

# Outcomes of ``TradingCalendar.collection_status``.
COLLECT_OK = "ok"
COLLECT_CLOSED = "closed"
COLLECT_NOT_COVERED = "calendar_not_covered"
COLLECT_UNSUPPORTED = "unsupported_session"
COLLECT_UNVERIFIED = "unverified_calendar"

MAX_SCAN_DAYS = 400


class CalendarError(ValueError):
    """The calendar data is malformed, ambiguous or inconsistent."""


def _parse_date(value: Any, label: str) -> date:
    if isinstance(value, date) and not isinstance(value, pd.Timestamp):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise CalendarError(f"{label}: invalid ISO date {value!r}.") from None


def _parse_time(value: Any, label: str) -> time | None:
    if value is None:
        return None
    try:
        parsed = time.fromisoformat(str(value))
    except ValueError:
        raise CalendarError(f"{label}: invalid time {value!r}.") from None
    if parsed.second or parsed.microsecond or (parsed.hour * 60 + parsed.minute) % CANDLE_MINUTES:
        raise CalendarError(f"{label}: time must fall on a {CANDLE_MINUTES}-minute boundary.")
    return parsed


@dataclass(frozen=True)
class SessionSpec:
    """One trading session. ``open_time``/``close_time`` may be unknown for special types."""

    session_date: date
    session_type: str
    open_time: time | None
    close_time: time | None
    status: str
    note: str = ""

    @property
    def standard_grid(self) -> bool:
        return self.session_type in STANDARD_GRID_TYPES

    @property
    def grid_known(self) -> bool:
        return self.open_time is not None and self.close_time is not None

    def expected_index(self) -> pd.DatetimeIndex:
        """Candle stamps (candle open times) of the session. Nothing is fabricated here:
        this is the grid an exchange-complete session would have, used only to validate."""
        if not self.grid_known:
            raise CalendarError(f"{self.session_date}: candle grid of {self.session_type} is unknown.")
        midnight = pd.Timestamp(self.session_date.isoformat(), tz=IST)
        start = midnight + pd.Timedelta(hours=self.open_time.hour, minutes=self.open_time.minute)
        end = midnight + pd.Timedelta(hours=self.close_time.hour, minutes=self.close_time.minute)
        return pd.date_range(start, end - pd.Timedelta(minutes=CANDLE_MINUTES), freq=f"{CANDLE_MINUTES}min")


@dataclass(frozen=True)
class CalendarLookup:
    kind: str
    spec: SessionSpec | None
    reason: str


class TradingCalendar:
    """Explicit, versioned session calendar. Build it with the ``from_*`` constructors."""

    def __init__(
        self,
        *,
        version: str,
        coverage: tuple[date, date] | None,
        holidays: Mapping[date, str],
        special_sessions: Mapping[date, SessionSpec],
        source_status: str,
        content_hash: str,
        require_verified: bool = True,
        source_name: str = "",
    ) -> None:
        self.version = version
        self.coverage = coverage
        self._holidays = dict(holidays)
        self._special = dict(special_sessions)
        self.source_status = source_status
        self.content_hash = content_hash
        self.require_verified = require_verified
        self.source_name = source_name

    # ------------------------------------------------------------------ identity
    @property
    def calendar_id(self) -> str:
        return f"{self.version}:{self.content_hash[:12]}"

    @property
    def verified(self) -> bool:
        return (
            self.source_status == STATUS_VERIFIED
            and all(status == STATUS_VERIFIED for status in self._holidays.values())
            and all(spec.status == STATUS_VERIFIED for spec in self._special.values())
        )

    def unverified_entries(self) -> list[str]:
        items = [f"source:{self.source_status}"] if self.source_status != STATUS_VERIFIED else []
        items += [f"holiday:{d.isoformat()}" for d, s in sorted(self._holidays.items()) if s != STATUS_VERIFIED]
        items += [
            f"{spec.session_type}:{d.isoformat()}"
            for d, spec in sorted(self._special.items())
            if spec.status != STATUS_VERIFIED
        ]
        return items

    @property
    def holidays(self) -> frozenset[date]:
        return frozenset(self._holidays)

    @property
    def special_sessions(self) -> dict[date, SessionSpec]:
        return dict(self._special)

    # ------------------------------------------------------------------- lookups
    def lookup(self, day: date) -> CalendarLookup:
        if self.coverage is not None and not (self.coverage[0] <= day <= self.coverage[1]):
            return CalendarLookup(KIND_UNKNOWN, None, "date outside calendar coverage")
        spec = self._special.get(day)
        if spec is not None:
            return CalendarLookup(KIND_SESSION, spec, f"special session ({spec.session_type})")
        if day in self._holidays:
            return CalendarLookup(KIND_CLOSED, None, "exchange holiday")
        if day.weekday() >= 5:
            return CalendarLookup(KIND_CLOSED, None, "weekend without a listed special session")
        status = STATUS_VERIFIED if self.source_status == STATUS_VERIFIED else STATUS_OBSERVED
        return CalendarLookup(
            KIND_SESSION,
            SessionSpec(day, REGULAR, REGULAR_OPEN, REGULAR_CLOSE, status),
            "regular session",
        )

    def previous_session(self, day: date) -> date | None:
        """Most recent session strictly before ``day``; None if the search leaves coverage."""
        cursor = day - timedelta(days=1)
        for _ in range(MAX_SCAN_DAYS):
            result = self.lookup(cursor)
            if result.kind == KIND_UNKNOWN:
                return None
            if result.kind == KIND_SESSION:
                return cursor
            cursor -= timedelta(days=1)
        return None

    def collection_status(self, day: date) -> tuple[str, SessionSpec | None, str]:
        """Single decision point for collectors, schedulers and builders.

        Returns (status, spec, reason). Only ``COLLECT_OK`` allows collecting or
        building for ``day``; the spec then carries the session hours.
        """
        if self.require_verified and not self.verified:
            return COLLECT_UNVERIFIED, None, f"calendar {self.calendar_id} is not verified"
        result = self.lookup(day)
        if result.kind == KIND_UNKNOWN:
            return COLLECT_NOT_COVERED, None, result.reason
        if result.kind == KIND_CLOSED:
            return COLLECT_CLOSED, None, result.reason
        if not result.spec.standard_grid:
            return COLLECT_UNSUPPORTED, result.spec, f"{result.spec.session_type} sessions are not collected"
        return COLLECT_OK, result.spec, result.reason

    def is_collectable(self, day: date) -> bool:
        return self.collection_status(day)[0] == COLLECT_OK

    def sessions_between(self, start: date, end: date) -> list[SessionSpec]:
        """Calendar sessions in [start, end], chronological. Unknown dates are not included."""
        sessions: list[SessionSpec] = []
        cursor = start
        while cursor <= end:
            result = self.lookup(cursor)
            if result.kind == KIND_SESSION:
                sessions.append(result.spec)
            cursor += timedelta(days=1)
        return sessions

    def metadata(self) -> dict[str, Any]:
        """Identity recorded in collection reports and generated datasets."""
        return {
            "calendar_id": self.calendar_id,
            "calendar_version": self.version,
            "calendar_verified": self.verified,
            "calendar_coverage": (
                None if self.coverage is None
                else [self.coverage[0].isoformat(), self.coverage[1].isoformat()]
            ),
        }

    # -------------------------------------------------------------- constructors
    @classmethod
    def from_dict(cls, payload: Mapping[str, Any], *, require_verified: bool = True) -> TradingCalendar:
        if not isinstance(payload, Mapping):
            raise CalendarError("Calendar payload must be an object.")
        version = str(payload.get("calendar_version", "")).strip()
        if not version:
            raise CalendarError("calendar_version is required.")
        if payload.get("exchange") != "NSE":
            raise CalendarError("exchange must be 'NSE'.")
        if payload.get("timezone") != IST:
            raise CalendarError(f"timezone must be {IST!r}.")
        coverage_raw = payload.get("coverage") or {}
        start = _parse_date(coverage_raw.get("start"), "coverage.start")
        end = _parse_date(coverage_raw.get("end"), "coverage.end")
        if start > end:
            raise CalendarError("coverage.start must not be after coverage.end.")
        regular = payload.get("regular_session") or {}
        if (
            _parse_time(regular.get("open"), "regular_session.open") != REGULAR_OPEN
            or _parse_time(regular.get("close"), "regular_session.close") != REGULAR_CLOSE
        ):
            raise CalendarError("regular_session must be 09:15-15:30.")
        source = payload.get("source") or {}
        source_status = source.get("status")
        if source_status not in STATUSES:
            raise CalendarError(f"source.status must be one of {sorted(STATUSES)}.")
        circular_refs = _parse_circulars(source.get("circulars", []))
        if source_status == STATUS_VERIFIED and not circular_refs:
            raise CalendarError("A verified source must list the circulars it was verified against.")

        holidays = _parse_holidays(payload.get("holidays", []), start, end, circular_refs)
        specials = _parse_special_sessions(payload.get("special_sessions", []), start, end, circular_refs)
        overlap = sorted(set(holidays) & set(specials))
        if overlap:
            raise CalendarError(f"Dates listed as both holiday and special session: {overlap}.")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return cls(
            version=version,
            coverage=(start, end),
            holidays=holidays,
            special_sessions=specials,
            source_status=source_status,
            content_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            require_verified=require_verified,
            source_name=str(source.get("name", "")),
        )

    @classmethod
    def from_file(cls, path: str | Path, *, require_verified: bool = True) -> TradingCalendar:
        text = Path(path).read_text(encoding="utf-8")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as error:
            raise CalendarError(f"Calendar file is not valid JSON: {error}") from None
        return cls.from_dict(payload, require_verified=require_verified)

    @classmethod
    def weekday_rule(
        cls,
        holidays: Iterable[date] = (),
        special_sessions: Iterable[date] = (),
    ) -> TradingCalendar:
        """Legacy rule: weekdays minus ``holidays``. Explicitly unverified and unbounded.

        ``special_sessions`` marks listed weekdays as non-standard sessions. Weekend
        sessions cannot be expressed here; candles on a date this rule treats as
        closed are rejected by the session-context check.
        """
        holiday_set = sorted(set(holidays))
        special_set = sorted(set(special_sessions))
        specials = {
            d: SessionSpec(d, SPECIAL_OTHER, None, None, STATUS_OBSERVED, "legacy special_sessions")
            for d in special_set
        }
        digest = hashlib.sha256(
            json.dumps(
                {"holidays": [d.isoformat() for d in holiday_set],
                 "special": [d.isoformat() for d in special_set]},
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        return cls(
            version="legacy-weekday-rule",
            coverage=None,
            holidays={d: STATUS_OBSERVED for d in holiday_set},
            special_sessions=specials,
            source_status=STATUS_OBSERVED,
            content_hash=digest,
            require_verified=False,
            source_name="weekday rule with configured holidays",
        )


def _parse_circulars(items: Any) -> frozenset[str]:
    """Official circulars the calendar cites. Each needs a reference, ISO date and https URL."""
    if not isinstance(items, list):
        raise CalendarError("source.circulars must be a list.")
    references: set[str] = set()
    for position, item in enumerate(items):
        label = f"source.circulars[{position}]"
        if not isinstance(item, Mapping):
            raise CalendarError(f"{label}: entry must be an object.")
        reference = str(item.get("reference", "")).strip()
        url = str(item.get("url", "")).strip()
        if not reference:
            raise CalendarError(f"{label}: reference is required.")
        _parse_date(item.get("date"), f"{label}.date")
        if not url.startswith("https://"):
            raise CalendarError(f"{label}: url must be an https URL.")
        if reference in references:
            raise CalendarError(f"{label}: duplicate circular reference {reference}.")
        references.add(reference)
    return frozenset(references)


def _check_evidence(item: Mapping, status: str, label: str, circular_refs: frozenset[str]) -> None:
    if status != STATUS_VERIFIED:
        return
    evidence = str(item.get("evidence", "")).strip()
    if not evidence:
        raise CalendarError(f"{label}: a verified entry needs an evidence circular reference.")
    if evidence not in circular_refs:
        raise CalendarError(f"{label}: evidence {evidence!r} is not listed in source.circulars.")


def _parse_holidays(
    items: Any, start: date, end: date, circular_refs: frozenset[str] = frozenset()
) -> dict[date, str]:
    if not isinstance(items, list):
        raise CalendarError("holidays must be a list.")
    result: dict[date, str] = {}
    previous: date | None = None
    for position, item in enumerate(items):
        label = f"holidays[{position}]"
        if not isinstance(item, Mapping):
            raise CalendarError(f"{label}: entry must be an object.")
        day = _parse_date(item.get("date"), label)
        status = item.get("status")
        if status not in STATUSES:
            raise CalendarError(f"{label}: status must be one of {sorted(STATUSES)}.")
        _check_evidence(item, status, label, circular_refs)
        if day in result:
            raise CalendarError(f"{label}: duplicate holiday date {day}.")
        if previous is not None and day < previous:
            raise CalendarError(f"{label}: holidays must be in ascending date order ({day} after {previous}).")
        if not (start <= day <= end):
            raise CalendarError(f"{label}: {day} is outside the coverage window.")
        if day.weekday() >= 5:
            raise CalendarError(f"{label}: {day} is a weekend; list weekend sessions as special sessions.")
        result[day] = status
        previous = day
    return result


def _parse_special_sessions(
    items: Any, start: date, end: date, circular_refs: frozenset[str] = frozenset()
) -> dict[date, SessionSpec]:
    if not isinstance(items, list):
        raise CalendarError("special_sessions must be a list.")
    result: dict[date, SessionSpec] = {}
    previous: date | None = None
    for position, item in enumerate(items):
        label = f"special_sessions[{position}]"
        if not isinstance(item, Mapping):
            raise CalendarError(f"{label}: entry must be an object.")
        day = _parse_date(item.get("date"), label)
        session_type = item.get("session_type")
        if session_type not in SESSION_TYPES - {REGULAR}:
            raise CalendarError(f"{label}: session_type must be one of {sorted(SESSION_TYPES - {REGULAR})}.")
        status = item.get("status")
        if status not in STATUSES:
            raise CalendarError(f"{label}: status must be one of {sorted(STATUSES)}.")
        _check_evidence(item, status, label, circular_refs)
        if day in result:
            raise CalendarError(f"{label}: duplicate special-session date {day}.")
        if previous is not None and day < previous:
            raise CalendarError(f"{label}: special sessions must be in ascending date order ({day} after {previous}).")
        if not (start <= day <= end):
            raise CalendarError(f"{label}: {day} is outside the coverage window.")
        open_time = _parse_time(item.get("open"), f"{label}.open")
        close_time = _parse_time(item.get("close"), f"{label}.close")
        if (open_time is None) != (close_time is None):
            raise CalendarError(f"{label}: open and close must both be given or both be null.")
        if open_time is not None and not open_time < close_time:
            raise CalendarError(f"{label}: open must be before close.")
        if session_type == SPECIAL_FULL and (open_time, close_time) != (REGULAR_OPEN, REGULAR_CLOSE):
            raise CalendarError(f"{label}: special_full must run 09:15-15:30; use 'shortened' otherwise.")
        if session_type == SHORTENED and open_time is None:
            raise CalendarError(f"{label}: shortened sessions need explicit open and close.")
        result[day] = SessionSpec(day, session_type, open_time, close_time, status, str(item.get("note", "")))
        previous = day
    return result


def derive_observed_calendar(candles: pd.DataFrame, start: date, end: date) -> dict[str, Any]:
    """Candidate holidays and special sessions seen in candle data. Never authoritative.

    Weekdays without any candle become holiday *candidates* (an outage looks the same).
    Weekend days with candles, and weekdays whose candles do not form the regular grid,
    become special-session candidates. Review every item against NSE circulars.
    """
    stamps = pd.DatetimeIndex(candles.index)
    stamps = stamps.tz_localize(IST) if stamps.tz is None else stamps.tz_convert(IST)
    by_day = pd.Series(stamps).groupby(stamps.date)
    present = {day: pd.DatetimeIndex(group) for day, group in by_day}
    holidays, specials = [], []
    day = start
    while day <= end:
        index = present.get(day)
        regular = SessionSpec(day, REGULAR, REGULAR_OPEN, REGULAR_CLOSE, STATUS_OBSERVED).expected_index()
        if index is None:
            if day.weekday() < 5:
                holidays.append(day)
        elif index.equals(regular):
            if day.weekday() >= 5:
                specials.append({"date": day, "session_type": SPECIAL_FULL, "bars": len(index)})
        else:
            specials.append({"date": day, "session_type": SPECIAL_OTHER, "bars": len(index)})
        day += timedelta(days=1)
    return {"holidays": holidays, "special_sessions": specials}


@lru_cache(maxsize=8)
def _cached_file_calendar(path: str, mtime_ns: int, require_verified: bool) -> TradingCalendar:
    return TradingCalendar.from_file(path, require_verified=require_verified)


def load_default_calendar(
    path: str | Path | None = None, *, require_verified: bool = True
) -> TradingCalendar:
    """Load the project calendar (``config/nse_calendar.json`` or ``NSE_CALENDAR_PATH``)."""
    if path is None:
        from config.settings import settings

        path = settings.nse_calendar_file
    resolved = Path(path).resolve()
    return _cached_file_calendar(str(resolved), resolved.stat().st_mtime_ns, require_verified)


def parse_dates(value: str | Iterable[date] | None) -> frozenset[date]:
    """Parse comma-separated ISO dates or an iterable of dates."""
    if value is None:
        return frozenset()
    if isinstance(value, str):
        if not value.strip():
            return frozenset()
        try:
            return frozenset(
                date.fromisoformat(item.strip()) for item in value.split(",") if item.strip()
            )
        except ValueError:
            raise CalendarError("Dates must be comma-separated YYYY-MM-DD values.") from None
    return frozenset(value)


_warned_legacy_env = False


def resolve_calendar(
    calendar: TradingCalendar | None = None,
    holidays: str | Iterable[date] | None = None,
    special_sessions: str | Iterable[date] | None = None,
) -> TradingCalendar:
    """The one way components obtain their calendar.

    * ``calendar``: used as given.
    * ``holidays`` / ``special_sessions``: an explicit legacy weekday-rule calendar
      (unverified, unbounded). Intended for tests and analysis only.
    * Neither: the verified project calendar (``config/nse_calendar.json``).

    The ``NSE_HOLIDAYS`` environment variable is no longer consulted; if it is set a
    warning is logged once because the verified calendar is the source of truth.
    """
    global _warned_legacy_env
    special = parse_dates(special_sessions)
    if calendar is not None:
        if holidays is not None or special:
            raise ValueError("Pass either calendar or holidays/special_sessions, not both.")
        return calendar
    if holidays is not None or special:
        return TradingCalendar.weekday_rule(parse_dates(holidays), special)
    from config.settings import settings

    if settings.nse_holidays.strip() and not _warned_legacy_env:
        _warned_legacy_env = True
        logger.warning(
            "NSE_HOLIDAYS is deprecated and ignored; the verified trading calendar is used."
        )
    return load_default_calendar()
