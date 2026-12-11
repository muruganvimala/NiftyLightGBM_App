"""Offline tests: the verified TradingCalendar drives every data-pipeline component."""

from __future__ import annotations

import json
import unittest
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

import main as main_module
from src.angel.derivatives_data import DerivativesDataCollector, DerivativesDataError
import src.angel.derivatives_data as derivatives_module
from src.angel.derivatives_scheduler import (
    CalendarCoverageError,
    DerivativesCollectionScheduler,
)
from src.angel.historical_data import save_historical_dataset, trading_windows_complete
from src.angel.index_data import (
    IST,
    ProspectiveIndexCandleCollector,
    ProspectiveIndexDataError,
)
from src.features.feature_builder_v2 import build_v2_features
from src.features.availability import AvailabilityPolicy
from src.preprocessing.data_cleaner import DataCleaner
from src.preprocessing.dataset_builder import audit_missing_intervals, prepare_ml_dataset
from src.utils.trading_calendar import (
    COLLECT_NOT_COVERED,
    COLLECT_UNSUPPORTED,
    TradingCalendar,
    load_default_calendar,
    resolve_calendar,
)
from tests.test_incremental_collection import FakeSDK, IndexMaster, make_client

ROOT = Path(__file__).resolve().parents[1]
CALENDAR_FILE = ROOT / "config" / "nse_calendar.json"
CAL = load_default_calendar()
CAL_ID = "nse-verified-2024-12-09_2026-01-02-r2:c531174167a9"
SATURDAY = "2025-02-01"
HOLI = "2025-03-14"
MUHURAT = "2025-10-21"


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=IST)


def stamp(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="Asia/Kolkata")


def session_frame(day: str, base: float = 100.0, bars: int = 75, start: str = "09:15") -> pd.DataFrame:
    index = pd.date_range(f"{day} {start}", periods=bars, freq="5min", tz="Asia/Kolkata", name="timestamp")
    close = base + 0.5 * np.sin(np.arange(bars) / 6.0) + np.arange(bars) * 0.01
    open_ = np.r_[close[0], close[:-1]]
    return pd.DataFrame(
        {"open": open_, "high": np.maximum(open_, close) + 0.2, "low": np.minimum(open_, close) - 0.2,
         "close": close, "volume": 1.0},
        index=index,
    )


class FakeCollector:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch_futures(self, *args: object, **kwargs: object) -> dict[str, str]:
        self.calls.append("futures")
        return {"status": "saved"}

    def snapshot_options(self, *args: object, **kwargs: object) -> dict[str, str]:
        self.calls.append("options")
        return {"status": "saved"}


def scheduler(collector=None, **kwargs) -> DerivativesCollectionScheduler:
    return DerivativesCollectionScheduler(
        collector or FakeCollector(), interval_minutes=5, delay_seconds=10, **kwargs
    )


class CalendarResolutionTests(unittest.TestCase):
    def test_default_is_the_verified_project_calendar(self) -> None:
        calendar = resolve_calendar()
        self.assertEqual(calendar.calendar_id, CAL_ID)
        self.assertTrue(calendar.verified)

    def test_explicit_calendar_is_shared_and_legacy_holidays_are_explicit(self) -> None:
        self.assertIs(resolve_calendar(CAL), CAL)
        legacy = resolve_calendar(holidays="2025-01-02")
        self.assertEqual(legacy.version, "legacy-weekday-rule")
        self.assertFalse(legacy.verified)
        with self.assertRaises(ValueError):
            resolve_calendar(CAL, holidays="2025-01-02")

    def test_nse_holidays_environment_setting_is_ignored_with_a_warning(self) -> None:
        import src.utils.trading_calendar as module

        fake_settings = SimpleNamespace(nse_holidays="2025-01-02", nse_calendar_file=CALENDAR_FILE)
        module._warned_legacy_env = False
        with patch("config.settings.settings", fake_settings), self.assertLogs(
            "src.utils.trading_calendar", level="WARNING"
        ) as logs:
            calendar = resolve_calendar()
        self.assertEqual(calendar.calendar_id, CAL_ID)
        self.assertEqual(calendar.lookup(date(2025, 1, 2)).kind, "session")
        self.assertTrue(any("NSE_HOLIDAYS" in line for line in logs.output))

    def test_collection_status_classifies_every_date_kind(self) -> None:
        cases = {
            "2025-01-02": "ok",
            HOLI: "closed",
            "2025-01-04": "closed",
            "2025-01-05": "closed",
            SATURDAY: "ok",
            MUHURAT: COLLECT_UNSUPPORTED,
            "2026-01-05": COLLECT_NOT_COVERED,
            "2024-12-06": COLLECT_NOT_COVERED,
        }
        for day, expected in cases.items():
            self.assertEqual(CAL.collection_status(date.fromisoformat(day))[0], expected, day)
        unverified = TradingCalendar.from_file(CALENDAR_FILE, require_verified=True)
        raw = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
        raw["holidays"][0]["status"] = "observed"
        stale = TradingCalendar.from_dict(raw)
        self.assertEqual(stale.collection_status(date(2025, 1, 2))[0], "unverified_calendar")
        self.assertTrue(unverified.is_collectable(date(2025, 1, 2)))


class SchedulerCalendarTests(unittest.TestCase):
    def test_regular_trading_weekday(self) -> None:
        sched = scheduler()
        self.assertIsNone(sched.outside_market_hours_result(now=at("2025-01-02T10:00:00")))
        self.assertEqual(sched.next_collection_time(at("2025-01-02T09:19:00")), at("2025-01-02T09:20:10"))
        after_close = sched.outside_market_hours_result(now=at("2025-01-02T16:00:00"))
        self.assertEqual(after_close["status"], "outside_market_hours")
        self.assertEqual(after_close["calendar_id"], CAL_ID)

    def test_nse_holiday_and_ordinary_weekend_are_not_collected(self) -> None:
        collector = FakeCollector()
        sched = scheduler(collector)
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            for day in (HOLI, "2025-01-25", "2025-01-26"):
                result = sched.collect_once(at(f"{day}T10:00:10"))
                self.assertEqual(result["status"], "outside_market_hours", day)
        self.assertEqual(collector.calls, [])
        self.assertEqual(sched.next_collection_time(at("2025-03-13T15:45:00")), at("2025-03-17T09:20:10"))

    def test_saturday_special_session_is_collected(self) -> None:
        collector = FakeCollector()
        sched = scheduler(collector)
        self.assertEqual(sched.next_collection_time(at("2025-01-31T15:45:00")), at(f"{SATURDAY}T09:20:10"))
        self.assertEqual(sched.next_collection_time(at(f"{SATURDAY}T15:45:00")), at("2025-02-03T09:20:10"))
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = sched.collect_once(at(f"{SATURDAY}T09:20:10"))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["session_type"], "special_full")
        self.assertEqual(collector.calls, ["futures", "options"])
        started = sched._missed_slots_before_start(at(f"{SATURDAY}T09:30:30"))
        self.assertEqual([m["slot_at"][11:19] for m in started], ["09:20:10", "09:25:10", "09:30:10"])
        self.assertEqual(sched._missed_slots_before_start(at("2025-01-25T09:30:30")), [])

    def test_muhurat_session_is_not_collected(self) -> None:
        collector = FakeCollector()
        sched = scheduler(collector)
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = sched.collect_once(at(f"{MUHURAT}T13:50:10"))
        self.assertEqual(result["status"], "unsupported_session")
        self.assertEqual(collector.calls, [])
        self.assertEqual(sched.next_collection_time(at("2025-10-20T16:00:00")), at("2025-10-23T09:20:10"))
        self.assertEqual(main_module.COLLECTION_EXIT_CODES["unsupported_session"], 0)

    def test_dates_after_coverage_are_not_collected_and_cannot_be_scheduled(self) -> None:
        collector = FakeCollector()
        sched = scheduler(collector)
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            result = sched.collect_once(at("2026-01-05T10:00:10"))
        self.assertEqual(result["status"], "calendar_not_covered")
        self.assertEqual(collector.calls, [])
        self.assertEqual(sched.next_collection_time(at("2026-01-02T10:00:00")), at("2026-01-02T10:00:10"))
        with self.assertRaisesRegex(CalendarCoverageError, "calendar_not_covered"):
            sched.next_collection_time(at("2026-01-02T16:00:00"))

    def test_unverified_calendar_blocks_collection(self) -> None:
        raw = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
        raw["special_sessions"][0]["status"] = "observed"
        sched = scheduler(calendar=TradingCalendar.from_dict(raw))
        result = sched.outside_market_hours_result(now=at("2025-01-02T10:00:00"), calendar=sched.calendar)
        self.assertEqual(result["status"], "unverified_calendar")
        self.assertEqual(main_module.COLLECTION_EXIT_CODES["unverified_calendar"], 1)

    def test_scheduler_accepts_a_shared_calendar_or_legacy_holidays_not_both(self) -> None:
        self.assertIs(scheduler(calendar=CAL).calendar, CAL)
        self.assertEqual(scheduler(holidays="2025-01-02").calendar.version, "legacy-weekday-rule")
        with self.assertRaises(ValueError):
            scheduler(calendar=CAL, holidays="2025-01-02")

    def test_cli_exit_codes_for_calendar_outcomes(self) -> None:
        args = SimpleNamespace(expiry=None, once=True, delay_seconds=10, interval_minutes=5, stop_after_close=False)
        for day, expected in (("2026-01-05T10:00:10", 1), (f"{MUHURAT}T13:50:10", 0), (f"{HOLI}T10:00:10", 0)):
            skipped = DerivativesCollectionScheduler.outside_market_hours_result(now=at(day), delay_seconds=10)
            with (
                patch.object(DerivativesCollectionScheduler, "outside_market_hours_result", return_value=skipped),
                patch.object(main_module, "AngelClient") as client_factory,
                patch("builtins.print"),
            ):
                self.assertEqual(main_module.command_collect_derivatives(args), expected, day)
            client_factory.assert_not_called()

    def test_options_snapshot_command_is_gated_by_the_calendar(self) -> None:
        args = SimpleNamespace(expiry=None, refresh_master=False)

        class FakeDateTime(datetime):
            current = date(2025, 3, 14)

            @classmethod
            def now(cls, tz=None):
                return datetime.combine(cls.current, time(10, 0), tzinfo=tz)

        for day, should_run in ((date(2025, 3, 14), False), (date(2026, 1, 5), False), (date(2025, 2, 1), True)):
            FakeDateTime.current = day
            with (
                patch.object(main_module, "datetime", FakeDateTime),
                patch.object(main_module, "AngelClient") as client_factory,
                patch.object(main_module, "DerivativesDataCollector") as collector_factory,
                patch("builtins.print"),
            ):
                collector_factory.return_value.snapshot_options.return_value = {"status": "saved"}
                main_module.command_snapshot_options(args)
            self.assertEqual(client_factory.called, should_run, day)


class DirectDerivativesCalendarTests(unittest.TestCase):
    def test_closed_unsupported_and_uncovered_sessions_refuse_before_side_effects(self) -> None:
        for day in ("2025-03-14", "2025-02-02", "2025-10-21", "2026-01-05"):
            current = at(f"{day}T10:00:00")

            class Frozen(datetime):
                @classmethod
                def now(cls, tz=None):
                    return current if tz is None else current.astimezone(tz)

            client, master = MagicMock(), MagicMock()
            collector = DerivativesDataCollector(client, master, calendar=CAL)
            with (
                patch.object(derivatives_module, "datetime", Frozen),
                patch.object(derivatives_module, "ensure_futures_availability_timestamps") as futures_storage,
                patch.object(derivatives_module, "ensure_options_availability_timestamp") as options_storage,
            ):
                with self.assertRaises(DerivativesDataError, msg=day):
                    collector.fetch_futures(current.date(), current.date(), prospective=True)
                with self.assertRaises(DerivativesDataError, msg=day):
                    collector.fetch_futures(current.date(), current.date())
                with self.assertRaises(DerivativesDataError, msg=day):
                    collector.snapshot_options()
            futures_storage.assert_not_called()
            options_storage.assert_not_called()
            master.resolve_nifty_future.assert_not_called()
            master.resolve_nifty_options.assert_not_called()
            client.request.assert_not_called()

    def test_special_session_is_allowed_and_unverified_calendar_is_refused(self) -> None:
        derivatives_module.validate_prospective_session(CAL, date(2025, 2, 1))
        with self.assertRaisesRegex(DerivativesDataError, "unverified_calendar"):
            derivatives_module.validate_prospective_session(
                TradingCalendar.weekday_rule(), date(2025, 2, 3)
            )
        with self.assertRaisesRegex(DerivativesDataError, "current IST session"):
            derivatives_module.validate_futures_collection(
                CAL, date(2025, 1, 31), date(2025, 1, 31),
                at("2025-02-01T10:00:00"), prospective=True
            )

    def test_futures_cli_refuses_before_authentication(self) -> None:
        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return at("2025-03-14T10:00:00")

        args = SimpleNamespace(start="2025-03-14", end="2025-03-14", expiry=None, refresh_master=False)
        with (
            patch.object(main_module, "datetime", Frozen),
            patch.object(main_module, "AngelClient") as client,
        ):
            with self.assertRaises(DerivativesDataError):
                main_module.command_fetch_futures(args)
        client.assert_not_called()


class IndexCollectorCalendarTests(unittest.TestCase):
    def collector(self, directory: str, now: datetime, sdk: FakeSDK, calendar: TradingCalendar | None = None):
        return ProspectiveIndexCandleCollector(
            client=make_client(sdk),
            master=IndexMaster(),
            storage_path=Path(directory) / "index" / "prospective.csv",
            quality_path=Path(directory) / "quality.json",
            clock=lambda: now,
            calendar=calendar,
        )

    def run_at(self, now: datetime, universe: list[str], calendar: TradingCalendar | None = None):
        sdk = FakeSDK()
        sdk.universe = [pd.Timestamp(value, tz=IST) for value in universe]
        with TemporaryDirectory() as directory:
            collector = self.collector(directory, now, sdk, calendar)
            with patch("src.angel.angel_client.time.sleep"):
                try:
                    result = collector.collect()
                    error = None
                except ProspectiveIndexDataError as exc:
                    result, error = None, exc
            quality = json.loads((Path(directory) / "quality.json").read_text(encoding="utf-8"))
            path = Path(directory) / "index" / "prospective.csv"
            rows = pd.read_csv(path, dtype=str) if path.exists() else None
        return result, error, quality["latest_collection"], rows, sdk

    def test_saturday_special_session_is_collected_with_calendar_identity(self) -> None:
        universe = [f"{SATURDAY} 09:15", f"{SATURDAY} 09:20", f"{SATURDAY} 09:25"]
        result, error, quality, rows, _ = self.run_at(at(f"{SATURDAY}T09:30:10"), universe)
        self.assertIsNone(error)
        self.assertEqual(result["rows_saved"], 3)
        self.assertEqual(result["calendar_id"], CAL_ID)
        self.assertTrue(result["calendar_verified"])
        self.assertEqual(quality["calendar_id"], CAL_ID)
        self.assertEqual(len(rows), 3)

    def test_missing_candles_are_reported_never_created(self) -> None:
        universe = [f"{SATURDAY} 09:15", f"{SATURDAY} 09:25"]
        result, _, quality, rows, _ = self.run_at(at(f"{SATURDAY}T09:30:10"), universe)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing_intervals"], [f"{SATURDAY}T09:20:00+05:30"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(quality["calendar_id"], CAL_ID)

    def test_holiday_weekend_muhurat_and_uncovered_dates_are_refused_without_requests(self) -> None:
        cases = (
            (f"{HOLI}T10:00:10", "exchange holiday"),
            ("2025-01-25T10:00:10", "weekend without a listed special session"),
            (f"{MUHURAT}T13:50:10", "unsupported_session"),
            ("2026-01-05T10:00:10", "calendar_not_covered"),
        )
        for text, pattern in cases:
            with self.subTest(when=text):
                result, error, quality, rows, sdk = self.run_at(at(text), [text[:10] + " 09:15"])
                self.assertIsNone(result)
                self.assertIn(pattern, str(error))
                self.assertEqual(sdk.candle_params, [])
                self.assertIsNone(rows)
                self.assertEqual(quality["calendar_id"], CAL_ID)

    def test_shared_calendar_instance_is_used(self) -> None:
        sdk = FakeSDK()
        with TemporaryDirectory() as directory:
            collector = self.collector(directory, at("2025-01-02T10:00:10"), sdk, CAL)
        self.assertIs(collector.calendar, CAL)


class HistoricalSessionSelectionTests(unittest.TestCase):
    def test_resume_logic_uses_calendar_sessions(self) -> None:
        saturday_full = session_frame(SATURDAY)
        self.assertEqual(
            trading_windows_complete(saturday_full, date(2025, 2, 1), date(2025, 2, 1)),
            ([(date(2025, 2, 1), date(2025, 2, 1))], []),
        )
        _, incomplete = trading_windows_complete(saturday_full.iloc[:10], date(2025, 2, 1), date(2025, 2, 1))
        self.assertEqual(len(incomplete), 1)
        empty = pd.DataFrame()
        for day in (HOLI, "2025-02-02", MUHURAT):
            complete, incomplete = trading_windows_complete(empty, date.fromisoformat(day), date.fromisoformat(day))
            self.assertEqual((len(complete), incomplete), (1, []), day)
        complete, incomplete = trading_windows_complete(empty, date(2025, 2, 3), date(2025, 2, 3))
        self.assertEqual((complete, len(incomplete)), ([], 1))

    def test_dates_outside_coverage_are_never_skipped_as_complete(self) -> None:
        complete, incomplete = trading_windows_complete(
            session_frame("2026-01-05"), date(2026, 1, 5), date(2026, 1, 5)
        )
        self.assertEqual((complete, len(incomplete)), ([], 1))

    def test_audit_selects_sessions_and_grids_from_the_calendar(self) -> None:
        monday = session_frame("2025-02-03").drop(stamp("2025-02-03 11:00"))
        frame = pd.concat([session_frame("2025-01-31"), session_frame(SATURDAY), monday])
        before = frame.copy()
        audit = audit_missing_intervals(frame)
        pd.testing.assert_frame_equal(frame, before)
        self.assertEqual(audit["missing_intervals_by_trading_day"], {"2025-02-03": 1})
        self.assertEqual(audit["missing_weekdays_not_in_holidays"], [])
        self.assertEqual(audit["observed_session_types"], {"regular": 2, "special_full": 1})
        self.assertEqual(audit["non_session_dates_with_candles"], [])
        self.assertEqual(audit["calendar_id"], CAL_ID)
        self.assertTrue(audit["calendar_verified"])

    def test_audit_reports_missing_holiday_muhurat_and_uncovered_dates(self) -> None:
        frame = pd.concat([
            session_frame("2025-03-12"),
            session_frame(HOLI, bars=3),
            session_frame("2025-03-17"),
        ])
        audit = audit_missing_intervals(frame)
        self.assertEqual(audit["missing_weekdays_not_in_holidays"], ["2025-03-13"])
        self.assertEqual(audit["non_session_dates_with_candles"], [HOLI])
        self.assertEqual(audit["calendar_holidays_in_range"], [HOLI])
        muhurat = session_frame(MUHURAT, bars=12, start="13:45")
        self.assertEqual(audit_missing_intervals(muhurat)["missing_intervals_by_trading_day"], {})
        gap = audit_missing_intervals(muhurat.drop(muhurat.index[3]))
        self.assertEqual(gap["missing_intervals_by_trading_day"], {MUHURAT: 1})
        beyond = audit_missing_intervals(session_frame("2026-01-05"))
        self.assertEqual(beyond["observed_dates_outside_calendar_coverage"], ["2026-01-05"])
        self.assertEqual(beyond["missing_weekdays_not_in_holidays"], [])

    def test_cleaner_coverage_report_uses_the_calendar(self) -> None:
        frame = pd.concat([session_frame("2025-03-12"), session_frame(HOLI, bars=3), session_frame("2025-03-17")])
        report = DataCleaner().validate_coverage(frame)
        self.assertEqual(report.missing_weekday_sessions, (date(2025, 3, 13),))
        self.assertEqual(report.non_session_dates_with_candles, (date(2025, 3, 14),))
        self.assertEqual(report.calendar_id, CAL_ID)
        saturday = DataCleaner().validate_coverage(pd.concat([session_frame("2025-01-31"), session_frame(SATURDAY)]))
        self.assertEqual((saturday.intraday_gaps, saturday.missing_weekday_sessions), (0, ()))
        self.assertEqual(saturday.non_session_dates_with_candles, ())
        gap = DataCleaner().validate_coverage(session_frame(SATURDAY).drop(stamp(f"{SATURDAY} 10:00")))
        self.assertEqual(gap.intraday_gaps, 1)
        beyond = DataCleaner().validate_coverage(session_frame("2026-01-05"))
        self.assertEqual(beyond.observed_dates_outside_calendar_coverage, (date(2026, 1, 5),))

    def test_dataset_builder_records_calendar_id_and_keeps_saturday_rows(self) -> None:
        frame = pd.concat([session_frame("2025-01-31"), session_frame(SATURDAY, 101), session_frame("2025-02-03", 102)])
        with TemporaryDirectory() as directory:
            raw = Path(directory) / "raw.csv"
            output = Path(directory) / "processed" / "dataset.csv"
            frame.to_csv(raw, index_label="timestamp")
            raw_before = raw.read_bytes()
            dataset, report, _ = prepare_ml_dataset(raw, output)
            self.assertEqual(raw.read_bytes(), raw_before)
            self.assertTrue(output.exists())
        self.assertEqual(report["calendar_id"], CAL_ID)
        self.assertTrue(report["calendar_verified"])
        self.assertEqual(report["missing_interval_audit"]["observed_session_types"], {"regular": 2, "special_full": 1})
        self.assertIn(date(2025, 2, 1), set(dataset.index.tz_convert("Asia/Kolkata").date))

    def test_historical_save_report_carries_calendar_identity(self) -> None:
        downloaded = pd.concat([session_frame("2025-01-31"), session_frame(SATURDAY)])
        with TemporaryDirectory() as directory:
            report = save_historical_dataset(Path(directory) / "nifty_5min.csv", downloaded)
        self.assertEqual(report["calendar_id"], CAL_ID)
        self.assertEqual(report["missing_trading_sessions"], [])
        self.assertEqual(report["non_session_dates_with_candles"], [])


class CalendarIdPropagationTests(unittest.TestCase):
    def test_scheduler_quality_sections_and_results_record_the_calendar_id(self) -> None:
        recorded: dict[str, dict] = {}

        def capture(section: str, values: dict) -> None:
            recorded[section] = values

        sched = scheduler()
        with patch("src.angel.derivatives_scheduler._update_quality_report", capture):
            result = sched.collect_once(at(f"{SATURDAY}T09:20:10"))
            sched._record_missed_slots(
                [{"slot_at": "x", "reason": "r"}],
                scheduled_for=None,
                started_at=at(f"{SATURDAY}T09:30:30"),
                completed_at=at(f"{SATURDAY}T09:30:30"),
                recording_context="scheduler_startup",
            )
        self.assertEqual(result["calendar_id"], CAL_ID)
        self.assertEqual(recorded["last_scheduled_collection"]["calendar_id"], CAL_ID)
        self.assertEqual(recorded["last_scheduled_collection"]["session_type"], "special_full")
        self.assertEqual(recorded["scheduler_runtime"]["calendar_id"], CAL_ID)

    def test_derivatives_collector_metadata_and_explicit_calendar(self) -> None:
        collector = DerivativesDataCollector(SimpleNamespace(), SimpleNamespace(), calendar=CAL)
        self.assertEqual(collector._calendar_metadata(), CAL.metadata())
        self.assertEqual(collector._calendar_metadata()["calendar_id"], CAL_ID)
        self.assertEqual(
            DerivativesDataCollector(SimpleNamespace(), SimpleNamespace())._calendar_metadata()["calendar_id"], CAL_ID
        )

    def test_v2_feature_row_carries_the_calendar_id(self) -> None:
        candles = pd.concat([session_frame("2025-01-30", 100), session_frame("2025-01-31", 101),
                             session_frame(SATURDAY, 102), session_frame("2025-02-03", 103)])
        result = build_v2_features(candles, stamp("2025-02-03 10:00"), availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertTrue(result.available)
        self.assertEqual(result.calendar_id, CAL_ID)
        self.assertTrue(result.calendar_verified)
        self.assertEqual(
            result.session_context.context_session_dates, (date(2025, 1, 31), date(2025, 2, 1))
        )
        self.assertEqual(result.prior_levels.session_date, date(2025, 2, 1))

    def test_v2_context_still_excludes_muhurat_with_the_default_calendar(self) -> None:
        candles = pd.concat([
            session_frame("2025-10-16"), session_frame("2025-10-17"), session_frame("2025-10-20"),
            session_frame(MUHURAT, bars=12, start="13:45"), session_frame("2025-10-23"),
        ])
        result = build_v2_features(candles, stamp("2025-10-23 10:00"), availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, "special_session")
        self.assertEqual(result.calendar_id, CAL_ID)

    def test_v2_after_coverage_remains_calendar_not_covered(self) -> None:
        candles = pd.concat([session_frame("2025-12-31"), session_frame("2026-01-01"),
                             session_frame("2026-01-02"), session_frame("2026-01-05")])
        result = build_v2_features(candles, stamp("2026-01-05 10:00"), availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertEqual(result.reason_code, "calendar_not_covered")
        self.assertEqual(result.calendar_id, CAL_ID)


if __name__ == "__main__":
    unittest.main()
