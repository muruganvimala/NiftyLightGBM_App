"""Market-hours scheduler for prospective, read-only NIFTY derivatives data."""

from __future__ import annotations

import os
import time as time_module
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from config.settings import settings
from src.angel.derivatives_data import DerivativesDataCollector, _update_quality_report
from src.angel.index_data import ProspectiveIndexCandleCollector
from src.utils.diagnostics import safe_exception_details
from src.utils.logger import get_logger
from src.utils.trading_calendar import (
    COLLECT_CLOSED,
    COLLECT_NOT_COVERED,
    COLLECT_OK,
    COLLECT_UNSUPPORTED,
    COLLECT_UNVERIFIED,
    SessionSpec,
    TradingCalendar,
    resolve_calendar,
)

IST = ZoneInfo("Asia/Kolkata")
Clock = Callable[[], datetime]
Sleeper = Callable[[float], None]
logger = get_logger(__name__)

RATE_LIMIT_REASON = "provider_rate_limit"


def rate_limit_exhausted(result: Any) -> bool:
    """True only for a final failure whose retries were all confirmed provider rate limits."""
    diagnostic = result.get("api_diagnostic") if isinstance(result, dict) else None
    return (
        isinstance(diagnostic, dict)
        and result.get("status") == "failed"
        and diagnostic.get("retry_reason") == RATE_LIMIT_REASON
        and diagnostic.get("retryable") is True
        and diagnostic.get("attempt") == diagnostic.get("max_retries", -1) + 1
    )

class CollectionAlreadyRunningError(RuntimeError):
    """Raised when another collector process already holds the collection lock."""


class _ProcessLock:
    """Exclusive OS-level lock released automatically if the process dies."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: Any = None

    def __enter__(self) -> "_ProcessLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise CollectionAlreadyRunningError(
                "Another NIFTY collection process is already running."
            ) from None
        self._handle = handle
        return self

    def __exit__(self, *exc_info: object) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


class CalendarCoverageError(RuntimeError):
    """The trading calendar cannot say when the next collection slot is."""


LOCK_PATH = settings.logs_dir / "derivatives_collector.lock"


def _session_datetimes(day: date, spec: SessionSpec) -> tuple[datetime, datetime]:
    return (
        datetime.combine(day, spec.open_time, tzinfo=IST),
        datetime.combine(day, spec.close_time, tzinfo=IST),
    )


class DerivativesCollectionScheduler:
    def __init__(
        self,
        collector: DerivativesDataCollector,
        interval_minutes: int = settings.derivatives_collection_interval_minutes,
        delay_seconds: int = settings.derivatives_collection_delay_seconds,
        expiry: date | None = None,
        holidays: str | None = None,
        clock: Clock | None = None,
        sleeper: Sleeper | None = None,
        index_collector: ProspectiveIndexCandleCollector | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        if interval_minutes < 1:
            raise ValueError("Collection interval must be a positive number of minutes.")
        if delay_seconds < 0:
            raise ValueError("Collection delay cannot be negative.")
        if settings.derivatives_max_staleness_minutes < 1:
            raise ValueError("Maximum derivative staleness must be at least one minute.")
        self.collector = collector
        self.interval_minutes = interval_minutes
        self.delay_seconds = delay_seconds
        self.expiry = expiry
        self.calendar = resolve_calendar(calendar, holidays)
        self.clock = clock or (lambda: datetime.now(IST))
        self.sleeper = sleeper or time_module.sleep
        self.index_collector = index_collector
        self._missed_slots: list[dict[str, str]] = []

    @staticmethod
    def _local_time(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=IST)
        return value.astimezone(IST)

    @classmethod
    def outside_market_hours_result(
        cls,
        now: datetime | None = None,
        delay_seconds: int = settings.derivatives_collection_delay_seconds,
        holidays: str | None = None,
        calendar: TradingCalendar | None = None,
    ) -> dict[str, Any] | None:
        """None when collection may proceed; otherwise a skip result with the reason.

        Dates are judged by the trading calendar only: holidays, ordinary weekends,
        unsupported (Muhurat/shortened) sessions and dates outside the calendar's
        coverage are never collected.
        """
        if delay_seconds < 0:
            raise ValueError("Collection delay cannot be negative.")
        current = cls._local_time(now or datetime.now(IST))
        cal = resolve_calendar(calendar, holidays)
        status, spec, reason = cal.collection_status(current.date())
        if status == COLLECT_OK:
            market_open, market_close = _session_datetimes(current.date(), spec)
            if market_open <= current <= market_close + timedelta(seconds=delay_seconds):
                return None
            reason = "outside the session hours"
        result_status = {
            COLLECT_CLOSED: "outside_market_hours",
            COLLECT_OK: "outside_market_hours",
            COLLECT_NOT_COVERED: COLLECT_NOT_COVERED,
            COLLECT_UNSUPPORTED: COLLECT_UNSUPPORTED,
            COLLECT_UNVERIFIED: COLLECT_UNVERIFIED,
        }[status]
        return {
            "status": result_status,
            "reason": reason,
            "cycle_at": current.isoformat(),
            **cal.metadata(),
            "index": {"status": "skipped"},
            "futures": {"status": "skipped"},
            "options": {"status": "skipped"},
        }

    def next_collection_time(self, now: datetime | None = None) -> datetime:
        current = self._local_time(now or self.clock())
        interval = timedelta(minutes=self.interval_minutes)
        delay = timedelta(seconds=self.delay_seconds)
        for day_offset in range(370):
            day = current.date() + timedelta(days=day_offset)
            status, spec, reason = self.calendar.collection_status(day)
            if status in (COLLECT_NOT_COVERED, COLLECT_UNVERIFIED):
                raise CalendarCoverageError(
                    f"Cannot schedule collection: {day} is not usable ({status}: {reason}) in "
                    f"calendar {self.calendar.calendar_id}."
                )
            if status != COLLECT_OK:
                continue
            day_open, day_close = _session_datetimes(day, spec)
            slot = day_open + interval
            while slot <= day_close:
                due = slot + delay
                if due > current:
                    return due
                slot += interval
        raise RuntimeError("Could not find a future NIFTY collection slot within one year.")

    def collect_once(self, now: datetime | None = None) -> dict[str, Any]:
        current = self._local_time(now or self.clock())
        outside_market_hours = self.outside_market_hours_result(
            now=current,
            delay_seconds=self.delay_seconds,
            calendar=self.calendar,
        )
        if outside_market_hours is not None:
            return outside_market_hours

        result: dict[str, Any] = {
            "status": "completed",
            "cycle_at": current.isoformat(),
            **self.calendar.metadata(),
            "session_type": self.calendar.lookup(current.date()).spec.session_type,
            "futures": {},
            "options": {},
        }
        if self.index_collector is not None:
            try:
                result["index"] = self.index_collector.collect()
            except Exception as exc:
                logger.error(
                    "Index collection failed (%s).",
                    type(exc).__name__,
                )
                result["index"] = {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "failure_stage": getattr(
                        self.index_collector,
                        "failure_stage",
                        "collect_index",
                    ),
                }
                api_diagnostic = getattr(exc, "diagnostic", None)
                if isinstance(api_diagnostic, dict):
                    result["index"]["api_diagnostic"] = api_diagnostic
        circuit_open = rate_limit_exhausted(result.get("index"))
        if circuit_open:
            # Remaining candle/OI requests would hit the same provider limit; options are
            # a different endpoint and are still attempted.
            logger.warning(
                "Rate-limit circuit open for this cycle; skipping futures candle/OI requests."
            )
            result["futures"] = {
                "status": "skipped",
                "skip_reason": "rate_limit_circuit_open",
                "api_requests_made": 0,
            }
        else:
            try:
                result["futures"] = self.collector.fetch_futures(
                    current.date(),
                    current.date(),
                    expiry=self.expiry,
                    prospective=True,
                )
            except Exception as exc:
                logger.error("Futures collection failed (%s).", type(exc).__name__)
                result["futures"] = {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                }
                api_diagnostic = getattr(exc, "diagnostic", None)
                if isinstance(api_diagnostic, dict):
                    result["futures"]["api_diagnostic"] = api_diagnostic
                circuit_open = rate_limit_exhausted(result["futures"])
        result["rate_limit_circuit_open"] = circuit_open
        try:
            result["options"] = self.collector.snapshot_options(expiry=self.expiry)
        except Exception as exc:
            error_type, diagnostic_message, diagnostic_traceback = (
                safe_exception_details(exc)
            )
            failure_stage = (
                getattr(self.collector, "options_failure_stage", None)
                or "snapshot_options"
            )
            logger.error(
                "Options collection failure %s",
                json.dumps(
                    {
                        "event": "options_collection_failure",
                        "collection_at": current.isoformat(),
                        "failure_stage": failure_stage,
                        "exception_type": error_type,
                        "diagnostic_message": diagnostic_message,
                        "traceback": diagnostic_traceback,
                    },
                    sort_keys=True,
                ),
            )
            result["options"] = {
                "status": "failed",
                "error_type": error_type,
                "failure_stage": failure_stage,
                "diagnostic_message": diagnostic_message,
                "collection_at": current.isoformat(),
                "traceback_logged": True,
            }
            timestamp_diagnostics = getattr(
                self.collector, "options_failure_diagnostics", None
            )
            if isinstance(timestamp_diagnostics, dict):
                result["options"]["timestamp_diagnostics"] = (
                    timestamp_diagnostics
                )

        source_results = [result["futures"], result["options"]]
        if "index" in result:
            source_results.append(result["index"])
        source_statuses = [item.get("status", "completed") for item in source_results]
        if all(status in {"failed", "skipped"} for status in source_statuses) and any(
            status == "failed" for status in source_statuses
        ):
            result["status"] = "failed"
        elif any(status in {"failed", "partial", "skipped"} for status in source_statuses):
            result["status"] = "partial"
        else:
            result["status"] = "completed"
        _update_quality_report(
            "last_scheduled_collection",
            {
                "status": result["status"],
                "cycle_at": current.isoformat(),
                **self.calendar.metadata(),
                "session_type": result["session_type"],
                "interval_minutes": self.interval_minutes,
                "futures_status": result["futures"].get("status", "completed"),
                "rate_limit_circuit_open": circuit_open,
                "futures_skip_reason": result["futures"].get("skip_reason"),
                "options_status": result["options"].get("status", "completed"),
                "collection_scope": "this_cycle_only",
                "futures": {
                    key: result["futures"][key]
                    for key in (
                        "price_rows_received",
                        "price_rows_saved",
                        "oi_rows_received",
                        "oi_rows_saved",
                        "retrieved_at",
                        "data_available_at",
                    )
                    if key in result["futures"]
                },
                "options": result["options"],
                **(
                    {
                        "index": {
                            key: result["index"][key]
                            for key in (
                                "status",
                                "trading_date",
                                "received_candles",
                                "completed_candles_received",
                                "incomplete_candles_rejected",
                                "rows_saved",
                                "overlaps",
                                "first_timestamp",
                                "last_timestamp",
                                "retrieved_at",
                                "data_available_at",
                                "missing_interval_count",
                                "missing_intervals",
                                "availability_before_candle_completion",
                                "failure_stage",
                                "error_type",
                                "api_diagnostic",
                            )
                            if key in result["index"]
                        }
                    }
                    if "index" in result
                    else {}
                ),
            },
        )
        return result

    def run_forever(
        self,
        max_cycles: int | None = None,
        stop_after_close: bool = False,
        lock_path: Path | None = LOCK_PATH,
    ) -> None:
        if max_cycles is not None and max_cycles < 1:
            raise ValueError("max_cycles must be positive when provided.")
        if lock_path is None:
            self._run_loop(max_cycles, stop_after_close)
            return
        with _ProcessLock(lock_path):
            self._run_loop(max_cycles, stop_after_close)

    def _run_loop(self, max_cycles: int | None, stop_after_close: bool) -> None:
        cycles = 0
        scheduler_started_at = self._local_time(self.clock())
        if not 10 <= self.delay_seconds <= 30:
            logger.warning(
                "Collection delay %ss is outside the recommended 10-30s window.",
                self.delay_seconds,
            )
        startup_missed = self._missed_slots_before_start(scheduler_started_at)
        scheduled_for = self.next_collection_time(scheduler_started_at)
        session_date = scheduler_started_at.date()
        if stop_after_close and scheduled_for.date() > session_date:
            logger.info("No collection slots remain today; collector not started.")
            return
        if startup_missed:
            self._record_missed_slots(
                startup_missed,
                scheduled_for=None,
                started_at=scheduler_started_at,
                completed_at=scheduler_started_at,
                recording_context="scheduler_startup",
            )
        logger.info(
            "Starting read-only NIFTY market-data collection every %s minutes during market hours.",
            self.interval_minutes,
        )
        while max_cycles is None or cycles < max_cycles:
            current = self._local_time(self.clock())
            wait_seconds = max(0.0, (scheduled_for - current).total_seconds())
            if wait_seconds:
                self.sleeper(wait_seconds)
            started_at = self._local_time(self.clock())
            missed: list[dict[str, str]] = []
            following = self.next_collection_time(scheduled_for)
            while following <= started_at:
                missed.append(
                    {
                        "slot_at": scheduled_for.isoformat(),
                        "reason": "scheduler_woke_after_next_slot",
                    }
                )
                scheduled_for = following
                following = self.next_collection_time(scheduled_for)

            collected_slot = scheduled_for
            try:
                self.collect_once(started_at)
            except Exception as exc:
                logger.error(
                    "Collection cycle for slot %s raised %s; continuing at the next slot.",
                    collected_slot.isoformat(),
                    type(exc).__name__,
                )
            completed_at = self._local_time(self.clock())
            following = self.next_collection_time(scheduled_for)
            while following <= completed_at:
                missed.append(
                    {
                        "slot_at": following.isoformat(),
                        "reason": "previous_collection_overran_slot",
                    }
                )
                scheduled_for = following
                following = self.next_collection_time(scheduled_for)
            if missed:
                self._record_missed_slots(
                    missed,
                    scheduled_for=collected_slot,
                    started_at=started_at,
                    completed_at=completed_at,
                    recording_context="after_collection",
                )
            scheduled_for = following
            cycles += 1
            if stop_after_close and scheduled_for.date() > session_date:
                logger.info("Regular market hours ended; stopping collection.")
                return

    def _missed_slots_before_start(
        self, started_at: datetime
    ) -> list[dict[str, str]]:
        status, spec, _ = self.calendar.collection_status(started_at.date())
        if status != COLLECT_OK:
            return []
        market_open, market_close = _session_datetimes(started_at.date(), spec)
        slot = (
            market_open
            + timedelta(minutes=self.interval_minutes, seconds=self.delay_seconds)
        )
        final_slot = market_close + timedelta(seconds=self.delay_seconds)
        missed: list[dict[str, str]] = []
        while slot <= started_at and slot <= final_slot:
            missed.append(
                {
                    "slot_at": slot.isoformat(),
                    "reason": "scheduler_started_after_slot",
                }
            )
            slot += timedelta(minutes=self.interval_minutes)
        return missed

    def _record_missed_slots(
        self,
        missed: list[dict[str, str]],
        *,
        scheduled_for: datetime | None,
        started_at: datetime,
        completed_at: datetime,
        recording_context: str,
    ) -> None:
        self._missed_slots.extend(missed)
        for item in missed:
            logger.warning(
                "Skipped collection slot %s (%s); no catch-up request will be made.",
                item["slot_at"],
                item["reason"],
            )
        self._missed_slots = self._missed_slots[-1000:]
        _update_quality_report(
            "scheduler_runtime",
            {
                **self.calendar.metadata(),
                "interval_minutes": self.interval_minutes,
                "collected_scheduled_slot": (
                    scheduled_for.isoformat() if scheduled_for else None
                ),
                "last_collection_started_at": (
                    started_at.isoformat()
                    if recording_context == "after_collection"
                    else None
                ),
                "last_collection_completed_at": (
                    completed_at.isoformat()
                    if recording_context == "after_collection"
                    else None
                ),
                "scheduler_started_at": (
                    started_at.isoformat()
                    if recording_context == "scheduler_startup"
                    else None
                ),
                "recording_context": recording_context,
                "missed_slots_this_cycle": missed,
                "missed_slots_recorded_this_run": len(self._missed_slots),
                "missed_slots": list(self._missed_slots),
                "catch_up_requests_made": 0,
            },
        )
