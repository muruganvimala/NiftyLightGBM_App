from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src.angel.derivatives_scheduler import (
    CollectionAlreadyRunningError,
    DerivativesCollectionScheduler,
    _ProcessLock,
)

IST = ZoneInfo("Asia/Kolkata")


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.current = start
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.current += timedelta(seconds=seconds)


class RecordingCollector:
    def __init__(self, clock: FakeClock, duration: timedelta = timedelta(seconds=20)) -> None:
        self.clock = clock
        self.duration = duration
        self.starts: list[datetime] = []
        self.active = 0
        self.max_active = 0
        self.fail_futures_at: set[int] = set()

    def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
        del args, kwargs
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.starts.append(self.clock.current)
        if len(self.starts) in self.fail_futures_at:
            self.active -= 1
            raise RuntimeError("futures unavailable")
        return {"status": "saved"}

    def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
        del args, kwargs
        self.clock.current += self.duration
        self.active = 0
        return {"status": "saved"}


def make(clock: FakeClock, collector: RecordingCollector) -> DerivativesCollectionScheduler:
    return DerivativesCollectionScheduler(
        collector,
        interval_minutes=5,
        delay_seconds=10,
        clock=clock,
        sleeper=clock.sleep,
        holidays="",
    )


def run(scheduler: DerivativesCollectionScheduler, **kwargs: object) -> list[dict]:
    reports: list[dict] = []
    with patch(
        "src.angel.derivatives_scheduler._update_quality_report",
        side_effect=lambda name, values: reports.append({"name": name, **values}),
    ):
        scheduler.run_forever(lock_path=None, **kwargs)
    return reports


class ContinuousSchedulingTests(unittest.TestCase):
    def test_cycles_start_10_seconds_after_each_candle_close(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 9, 15, 1, tzinfo=IST))
        collector = RecordingCollector(clock)
        run(make(clock, collector), max_cycles=3)
        self.assertEqual(
            [value.strftime("%H:%M:%S") for value in collector.starts],
            ["09:20:10", "09:25:10", "09:30:10"],
        )

    def test_cycle_fits_before_next_slot_and_never_overlaps(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 9, 15, 1, tzinfo=IST))
        collector = RecordingCollector(clock, duration=timedelta(seconds=90))
        reports = run(make(clock, collector), max_cycles=3)
        self.assertEqual(collector.max_active, 1)
        self.assertFalse([r for r in reports if r["name"] == "scheduler_runtime"])

    def test_overrun_records_missed_slot_and_resumes_at_next_eligible_slot(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 9, 15, 1, tzinfo=IST))
        collector = RecordingCollector(clock, duration=timedelta(minutes=6))
        reports = run(make(clock, collector), max_cycles=2)
        self.assertEqual(
            [value.strftime("%H:%M:%S") for value in collector.starts],
            ["09:20:10", "09:30:10"],
        )
        runtime = [r for r in reports if r["name"] == "scheduler_runtime"]
        self.assertEqual(runtime[0]["missed_slots_this_cycle"][0]["slot_at"], "2025-01-02T09:25:10+05:30")
        self.assertEqual(runtime[0]["catch_up_requests_made"], 0)

    def test_restart_mid_session_records_missed_slots_without_catch_up(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 10, 2, tzinfo=IST))
        collector = RecordingCollector(clock)
        reports = run(make(clock, collector), max_cycles=1)
        self.assertEqual(len(collector.starts), 1)
        self.assertEqual(collector.starts[0].strftime("%H:%M:%S"), "10:05:10")
        startup = next(r for r in reports if r["recording_context"] == "scheduler_startup")
        self.assertEqual(len(startup["missed_slots_this_cycle"]), 9)
        self.assertEqual(startup["catch_up_requests_made"], 0)

    def test_failed_source_does_not_stop_scheduler(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 9, 15, 1, tzinfo=IST))
        collector = RecordingCollector(clock)
        collector.fail_futures_at = {1}
        run(make(clock, collector), max_cycles=2)
        self.assertEqual(len(collector.starts), 2)

    def test_unexpected_cycle_exception_does_not_stop_scheduler(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 9, 15, 1, tzinfo=IST))
        collector = RecordingCollector(clock)
        scheduler = make(clock, collector)
        calls: list[int] = []

        def flaky(now: datetime) -> dict:
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk")
            return {}

        with patch.object(scheduler, "collect_once", side_effect=flaky):
            run(scheduler, max_cycles=2)
        self.assertEqual(len(calls), 2)

    def test_stop_after_close_exits_after_last_slot(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 15, 21, tzinfo=IST))
        collector = RecordingCollector(clock)
        run(make(clock, collector), stop_after_close=True)
        self.assertEqual(
            [value.strftime("%H:%M:%S") for value in collector.starts],
            ["15:25:10", "15:30:10"],
        )
        self.assertLess(clock.current, datetime(2025, 1, 2, 16, 0, tzinfo=IST))

    def test_stop_after_close_does_not_start_after_market_close(self) -> None:
        clock = FakeClock(datetime(2025, 1, 2, 16, 0, tzinfo=IST))
        collector = RecordingCollector(clock)
        run(make(clock, collector), stop_after_close=True)
        self.assertEqual(collector.starts, [])
        self.assertEqual(clock.sleeps, [])

    def test_no_collection_on_weekend_or_before_open(self) -> None:
        scheduler = make(
            FakeClock(datetime(2025, 1, 4, 10, 0, tzinfo=IST)),
            RecordingCollector(FakeClock(datetime(2025, 1, 4, tzinfo=IST))),
        )
        self.assertEqual(
            scheduler.collect_once(datetime(2025, 1, 4, 10, 0, tzinfo=IST))["status"],
            "outside_market_hours",
        )
        self.assertEqual(
            scheduler.next_collection_time(datetime(2025, 1, 3, 16, 0, tzinfo=IST)),
            datetime(2025, 1, 6, 9, 20, 10, tzinfo=IST),
        )

    def test_process_lock_prevents_second_collector(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "collector.lock"
            with _ProcessLock(path):
                with self.assertRaises(CollectionAlreadyRunningError):
                    with _ProcessLock(path):
                        pass
            with _ProcessLock(path):
                pass


if __name__ == "__main__":
    unittest.main()
