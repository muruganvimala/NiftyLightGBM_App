"""Select prior complete sessions as context for a future v2 feature pipeline.

This module only selects and validates candles. It calculates no indicators
or features and persists no state.

Sessions come from an explicit, versioned ``TradingCalendar`` (see
``src/utils/trading_calendar.py``): regular days, holidays, special Saturday
sessions, Muhurat and shortened sessions are listed rather than assumed. The
"previous session" is always the most recent calendar session, never merely the
previous weekday.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from src.utils.trading_calendar import (
    KIND_CLOSED,
    KIND_UNKNOWN,
    SessionSpec,
    TradingCalendar,
    parse_dates,  # noqa: F401  (re-exported for existing importers)
    resolve_calendar,
)

IST = "Asia/Kolkata"
CANDLE_STEP = pd.Timedelta(minutes=5)
SESSION_OPEN_MINUTES = 9 * 60 + 15
SESSION_BARS = 75  # 09:15 .. 15:25 stamps
OHLC = ("open", "high", "low", "close")
DEFAULT_CONTEXT_SESSIONS = 2
DEFAULT_MAX_GAP_DAYS = 5

AVAILABLE = "available"
UNAVAILABLE = "unavailable"

# Reason codes
NO_CURRENT_CANDLES = "no_current_candles"
NON_TRADING_DAY = "non_trading_day"
CURRENT_SESSION_INVALID = "current_session_invalid"
INSUFFICIENT_HISTORY = "insufficient_history"
SESSION_INCOMPLETE = "session_incomplete"
DUPLICATE_OR_UNORDERED = "duplicate_or_unordered"
SPECIAL_SESSION = "special_session"
MAX_GAP_EXCEEDED = "max_gap_exceeded"
CALENDAR_NOT_COVERED = "calendar_not_covered"
UNVERIFIED_CALENDAR = "unverified_calendar"
UNLISTED_SESSION_DATA = "unlisted_session_data"


@dataclass(frozen=True)
class SessionAssessment:
    session_date: date
    bars: int
    accepted: bool
    reason_code: str | None
    message: str


@dataclass(frozen=True)
class SessionContext:
    status: str
    reason_code: str | None
    message: str
    decision_timestamp: pd.Timestamp | None
    current_session_date: date | None
    context_session_dates: tuple[date, ...]
    context: pd.DataFrame
    current: pd.DataFrame
    assessments: tuple[SessionAssessment, ...] = field(default_factory=tuple)
    calendar_id: str | None = None
    calendar_verified: bool = False

    @property
    def available(self) -> bool:
        return self.status == AVAILABLE


def _to_ist_index(index: pd.Index) -> pd.DatetimeIndex:
    stamps = pd.DatetimeIndex(index)
    if stamps.tz is None:
        return stamps.tz_localize(IST)
    return stamps.tz_convert(IST)


def _unavailable(
    reason: str,
    message: str,
    decision: pd.Timestamp | None,
    current_date: date | None,
    current: pd.DataFrame,
    assessments: list[SessionAssessment],
    calendar: TradingCalendar | None = None,
) -> SessionContext:
    return SessionContext(
        status=UNAVAILABLE,
        reason_code=reason,
        message=message,
        decision_timestamp=decision,
        current_session_date=current_date,
        context_session_dates=(),
        context=current.iloc[0:0],
        current=current,
        assessments=tuple(assessments),
        calendar_id=None if calendar is None else calendar.calendar_id,
        calendar_verified=False if calendar is None else calendar.verified,
    )


def _assess_prior(day: date, frame: pd.DataFrame | None, spec: SessionSpec) -> SessionAssessment:
    if frame is None or frame.empty:
        return SessionAssessment(day, 0, False, INSUFFICIENT_HISTORY, "No candles.")
    bars = len(frame)
    if not spec.standard_grid:
        return SessionAssessment(
            day, bars, False, SPECIAL_SESSION,
            f"{spec.session_type} session is not used as context.",
        )
    index = frame.index
    if index.has_duplicates or not index.is_monotonic_increasing:
        return SessionAssessment(
            day, bars, False, DUPLICATE_OR_UNORDERED, "Duplicate or out-of-order candles."
        )
    expected = spec.expected_index()
    if not index.equals(expected):
        return SessionAssessment(
            day,
            bars,
            False,
            SESSION_INCOMPLETE,
            f"Expected {len(expected)} candles {expected[0]:%H:%M}-{expected[-1]:%H:%M} IST, found {bars}.",
        )
    if not _valid_ohlc(frame):
        return SessionAssessment(
            day, bars, False, SESSION_INCOMPLETE, "Invalid OHLC values or relationships."
        )
    return SessionAssessment(day, bars, True, None, "Complete session.")


def _valid_ohlc(frame: pd.DataFrame) -> bool:
    if any(
        column not in frame.columns or not pd.api.types.is_numeric_dtype(frame[column])
        for column in OHLC
    ):
        return False
    values = frame.loc[:, list(OHLC)].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(values).all() or (values <= 0).any():
        return False
    open_, high, low, close = values.T
    return bool(
        (high >= open_).all() and (high >= close).all()
        and (low <= open_).all() and (low <= close).all()
        and (high >= low).all()
    )


def build_session_context(
    candles: pd.DataFrame,
    decision_timestamp: pd.Timestamp,
    *,
    required_sessions: int = DEFAULT_CONTEXT_SESSIONS,
    max_gap_days: int = DEFAULT_MAX_GAP_DAYS,
    holidays: str | Iterable[date] | None = None,
    special_sessions: str | Iterable[date] = frozenset(),
    calendar: TradingCalendar | None = None,
) -> SessionContext:
    """Split candles into today's bars and the previous complete sessions.

    `decision_timestamp` is the stamp of the latest completed candle. Candles
    stamped after it are discarded, so no future candle can enter either part.

    Sessions come from a ``TradingCalendar``:
    * ``calendar=`` an explicit calendar (preferred);
    * ``holidays=``/``special_sessions=`` the legacy weekday rule (unverified);
    * neither: the project default calendar (``config/nse_calendar.json``), which
      must be verified, otherwise every decision is refused (``unverified_calendar``).

    The chain is strict: each required prior session must be the most recent
    calendar session before the previous one, a standard-grid session (regular or
    special full-length), complete, free of duplicates, and no calendar gap may
    exceed `max_gap_days`. Muhurat, shortened and other special sessions are never
    used as context and never skipped over. Candles that exist on a date the
    calendar marks as closed are refused (``unlisted_session_data``) because they
    may be an unlisted session. Nothing is sorted, de-duplicated or filled.
    """
    if required_sessions < 1:
        raise ValueError("required_sessions must be at least 1.")
    cal = resolve_calendar(calendar, holidays, special_sessions)
    decision = pd.Timestamp(decision_timestamp)
    decision = (
        decision.tz_localize(IST) if decision.tzinfo is None else decision.tz_convert(IST)
    )
    frame = candles.copy()
    frame.index = _to_ist_index(frame.index)
    frame = frame.loc[frame.index <= decision]
    current_date = decision.date()
    assessments: list[SessionAssessment] = []

    def refuse(reason: str, message: str) -> SessionContext:
        return _unavailable(reason, message, decision, current_date, today, assessments, cal)

    today = frame.loc[frame.index.normalize() == pd.Timestamp(current_date.isoformat(), tz=IST)]
    if today.empty:
        return refuse(NO_CURRENT_CANDLES, "No candles for the decision session.")
    if cal.require_verified and not cal.verified:
        return refuse(
            UNVERIFIED_CALENDAR,
            f"Calendar {cal.calendar_id} is not verified against NSE "
            f"({len(cal.unverified_entries())} unverified entries).",
        )
    current_lookup = cal.lookup(current_date)
    if current_lookup.kind == KIND_UNKNOWN:
        return refuse(CALENDAR_NOT_COVERED, f"{current_date} is outside the calendar coverage.")
    if current_lookup.kind == KIND_CLOSED:
        return refuse(NON_TRADING_DAY, f"{current_date} is not a trading day ({current_lookup.reason}).")
    current_spec = current_lookup.spec
    if not current_spec.standard_grid:
        return refuse(
            SPECIAL_SESSION,
            f"{current_date} is a {current_spec.session_type} session; v2 features are not defined for it.",
        )
    expected_today = current_spec.expected_index()
    expected_today = expected_today[expected_today <= decision]
    if (
        today.index.has_duplicates
        or not today.index.is_monotonic_increasing
        or not today.index.equals(expected_today)
        or today.index[-1] != decision
    ):
        return refuse(
            CURRENT_SESSION_INVALID,
            "Current session has missing, duplicate or out-of-order candles, "
            "or does not end at the decision candle.",
        )
    if not _valid_ohlc(today):
        return refuse(CURRENT_SESSION_INVALID, "Current session has invalid OHLC values or relationships.")

    history = frame.loc[frame.index.normalize() < pd.Timestamp(current_date.isoformat(), tz=IST)]
    by_day = {
        day: group
        for day, group in history.groupby(history.index.date, sort=False)
    }
    chosen: list[date] = []
    cursor = current_date
    for _ in range(required_sessions):
        prior = cal.previous_session(cursor)
        if prior is None:
            return refuse(
                CALENDAR_NOT_COVERED,
                f"No session before {cursor} inside the calendar coverage.",
            )
        if (cursor - prior).days > max_gap_days:
            return refuse(
                MAX_GAP_EXCEEDED,
                f"Gap of {(cursor - prior).days} calendar days between {prior} "
                f"and {cursor} exceeds {max_gap_days}.",
            )
        assessment = _assess_prior(prior, by_day.get(prior), cal.lookup(prior).spec)
        assessments.append(assessment)
        if not assessment.accepted:
            return refuse(
                assessment.reason_code or INSUFFICIENT_HISTORY,
                f"Prior session {prior} rejected: {assessment.message}",
            )
        chosen.append(prior)
        cursor = prior
    chosen.sort()
    for day in by_day:
        if day >= chosen[0] and cal.lookup(day).kind == KIND_CLOSED:
            return refuse(
                UNLISTED_SESSION_DATA,
                f"Candles exist on {day}, which calendar {cal.calendar_id} marks as closed; "
                "it may be an unlisted session.",
            )
    context = pd.concat([by_day[day] for day in chosen])
    return SessionContext(
        status=AVAILABLE,
        reason_code=None,
        message=f"{len(chosen)} prior complete sessions selected.",
        decision_timestamp=decision,
        current_session_date=current_date,
        context_session_dates=tuple(chosen),
        context=context,
        current=today,
        assessments=tuple(assessments),
        calendar_id=cal.calendar_id,
        calendar_verified=cal.verified,
    )
