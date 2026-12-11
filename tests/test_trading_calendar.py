"""Offline tests for the versioned NSE trading calendar and calendar-aware session context."""

from __future__ import annotations

import copy
import json
import unittest
from datetime import date, time
from pathlib import Path

import numpy as np
import pandas as pd

from src.features.feature_builder_v2 import build_v2_features
from src.features.availability import AvailabilityPolicy
from src.features.session_context import (
    CALENDAR_NOT_COVERED,
    DUPLICATE_OR_UNORDERED,
    INSUFFICIENT_HISTORY,
    NON_TRADING_DAY,
    SESSION_INCOMPLETE,
    SPECIAL_SESSION,
    UNLISTED_SESSION_DATA,
    UNVERIFIED_CALENDAR,
    build_session_context,
)
from src.utils.trading_calendar import (
    KIND_CLOSED,
    KIND_SESSION,
    KIND_UNKNOWN,
    CalendarError,
    SessionSpec,
    TradingCalendar,
    derive_observed_calendar,
    load_default_calendar,
)

IST = "Asia/Kolkata"
ROOT = Path(__file__).resolve().parents[1]
CALENDAR_FILE = ROOT / "config" / "nse_calendar.json"
OHLC = ["open", "high", "low", "close"]
PREVIOUS_OBSERVED_CALENDAR_ID = "nse-observed-2024-12-09_2026-01-02-r1:05810070c435"

# Official evidence transcribed from the five NSE circulars (not from candle data).
OFFICIAL_CIRCULARS = {
    "NSE/CMTR/59722": ("2023-12-12", "https://nsearchives.nseindia.com/content/circulars/CMTR59722.pdf"),
    "NSE/CMTR/65587": ("2024-12-13", "https://nsearchives.nseindia.com/content/circulars/CMTR65587.pdf"),
    "NSE/CMTR/65729": ("2024-12-23", "https://nsearchives.nseindia.com/content/circulars/CMTR65729.pdf"),
    "NSE/CMTR/70319": ("2025-09-22", "https://nsearchives.nseindia.com/content/circulars/CMTR70319.pdf"),
    "NSE/CMTR/71775": ("2025-12-12", "https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf"),
}
# Official trading holidays inside the coverage window 2024-12-09..2026-01-02 that fall on weekdays.
# 2024: 25 Dec. 2025 list minus 21 Oct (Diwali Laxmi Pujan, held as a Muhurat session). 2026: none before 26 Jan.
OFFICIAL_HOLIDAYS_IN_COVERAGE = frozenset(
    date.fromisoformat(value)
    for value in (
        "2024-12-25", "2025-02-26", "2025-03-14", "2025-03-31", "2025-04-10", "2025-04-14", "2025-04-18",
        "2025-05-01", "2025-08-15", "2025-08-27", "2025-10-02", "2025-10-22", "2025-11-05", "2025-12-25",
    )
)


def d(value: str) -> date:
    return date.fromisoformat(value)


def stamp(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz=IST)


def priced(day: str, base: float, bars: int = 75, start: str = "09:15", spread: float = 0.2) -> pd.DataFrame:
    index = pd.date_range(f"{day} {start}", periods=bars, freq="5min", tz=IST)
    close = base + 0.5 * np.sin(np.arange(bars) / 6.0)
    open_ = np.r_[close[0], close[:-1]]
    return pd.DataFrame(
        {"open": open_, "high": np.maximum(open_, close) + spread,
         "low": np.minimum(open_, close) - spread, "close": close, "volume": 0.0},
        index=index,
    )


TEST_CIRCULAR = "TEST/1"


def payload(holidays=(), specials=(), status="verified", source_status=None) -> dict:
    evidence = {"evidence": TEST_CIRCULAR} if status == "verified" else {}
    effective_source = source_status or status
    return {
        "calendar_version": "test-calendar-r1",
        "exchange": "NSE",
        "timezone": IST,
        "coverage": {"start": "2024-12-30", "end": "2025-01-31"},
        "regular_session": {"open": "09:15", "close": "15:30"},
        "source": {
            "name": "synthetic test calendar",
            "status": effective_source,
            "circulars": [
                {"reference": TEST_CIRCULAR, "date": "2024-12-01", "url": "https://example.invalid/test.pdf"}
            ],
        },
        "holidays": [{"date": h, "status": status, **evidence} for h in holidays],
        "special_sessions": [
            {"date": s[0], "session_type": s[1], "open": s[2], "close": s[3], "status": status, **evidence}
            for s in specials
        ],
    }


def calendar(holidays=(), specials=(), status="verified", require_verified=True) -> TradingCalendar:
    return TradingCalendar.from_dict(payload(holidays, specials, status), require_verified=require_verified)


def wide_synthetic_calendar(open_date: date | None = None) -> TradingCalendar:
    data = payload()
    start, end = date(2024, 1, 1), date(2027, 12, 31)
    if open_date is not None:
        start, end = min(start, open_date), max(end, open_date)
        if open_date.weekday() >= 5:
            data["special_sessions"] = [{
                "date": open_date.isoformat(), "session_type": "special_full",
                "open": "09:15", "close": "15:30", "status": "verified",
                "evidence": TEST_CIRCULAR,
            }]
    data["coverage"] = {"start": start.isoformat(), "end": end.isoformat()}
    return TradingCalendar.from_dict(data)


SATURDAY = ("2025-01-04", "special_full", "09:15", "15:30")


class CalendarLookupTests(unittest.TestCase):
    def test_regular_holiday_weekend_and_special_sessions(self) -> None:
        cal = calendar(
            holidays=["2025-01-02"],
            specials=[SATURDAY, ("2025-01-06", "muhurat", "13:45", "14:45"),
                      ("2025-01-07", "shortened", "09:15", "12:30")],
        )
        self.assertEqual(cal.lookup(d("2025-01-03")).spec.session_type, "regular")
        self.assertEqual(cal.lookup(d("2025-01-02")).kind, KIND_CLOSED)
        self.assertEqual(cal.lookup(d("2025-01-05")).kind, KIND_CLOSED)
        saturday = cal.lookup(d("2025-01-04"))
        self.assertEqual((saturday.kind, saturday.spec.session_type), (KIND_SESSION, "special_full"))
        self.assertTrue(saturday.spec.standard_grid)
        for day, kind in (("2025-01-06", "muhurat"), ("2025-01-07", "shortened")):
            spec = cal.lookup(d(day)).spec
            self.assertEqual(spec.session_type, kind)
            self.assertFalse(spec.standard_grid)

    def test_previous_session_is_the_calendar_session_not_the_previous_weekday(self) -> None:
        cal = calendar(holidays=["2025-01-02"], specials=[SATURDAY])
        self.assertEqual(cal.previous_session(d("2025-01-03")), d("2025-01-01"))
        self.assertEqual(cal.previous_session(d("2025-01-06")), d("2025-01-04"))
        self.assertEqual(cal.previous_session(d("2025-01-04")), d("2025-01-03"))
        plain = calendar()
        self.assertEqual(plain.previous_session(d("2025-01-06")), d("2025-01-03"))
        self.assertEqual(plain.previous_session(d("2025-01-03")), d("2025-01-02"))

    def test_dates_outside_coverage_are_unknown_never_assumed(self) -> None:
        cal = calendar()
        for day in ("2024-12-29", "2025-02-03"):
            self.assertEqual(cal.lookup(d(day)).kind, KIND_UNKNOWN)
        self.assertIsNone(cal.previous_session(d("2024-12-30")))
        self.assertEqual(cal.previous_session(d("2024-12-31")), d("2024-12-30"))

    def test_expected_grids_do_not_fabricate_candles(self) -> None:
        cal = calendar(specials=[SATURDAY, ("2025-01-06", "shortened", "09:15", "12:30"),
                                 ("2025-01-07", "muhurat", None, None)])
        regular = cal.lookup(d("2025-01-03")).spec.expected_index()
        self.assertEqual((len(regular), regular[0], regular[-1]),
                         (75, stamp("2025-01-03 09:15"), stamp("2025-01-03 15:25")))
        self.assertEqual(len(cal.lookup(d("2025-01-04")).spec.expected_index()), 75)
        short = cal.lookup(d("2025-01-06")).spec.expected_index()
        self.assertEqual((len(short), short[-1]), (39, stamp("2025-01-06 12:25")))
        with self.assertRaises(CalendarError):
            cal.lookup(d("2025-01-07")).spec.expected_index()


class Candidate2026PolicyTests(unittest.TestCase):
    """Exercise the observed session types without extending the real calendar."""

    @staticmethod
    def candidate() -> TradingCalendar:
        data = payload(
            holidays=["2026-01-15"],
            specials=[
                ("2026-02-01", "special_full", "09:15", "15:30"),
                ("2026-11-08", "muhurat", None, None),
            ],
        )
        data["coverage"] = {"start": "2026-01-03", "end": "2026-12-10"}
        return TradingCalendar.from_dict(data)

    def test_synthetic_candidate_enforces_session_types_and_order(self) -> None:
        cal = self.candidate()
        self.assertEqual(cal.collection_status(d("2026-01-15"))[0], "closed")
        sunday = cal.lookup(d("2026-02-01")).spec
        self.assertEqual((sunday.session_type, sunday.open_time, sunday.close_time),
                         ("special_full", time(9, 15), time(15, 30)))
        self.assertEqual(cal.collection_status(d("2026-02-01"))[0], "ok")
        self.assertEqual(cal.previous_session(d("2026-02-02")), d("2026-02-01"))
        self.assertEqual(cal.collection_status(d("2026-11-08"))[0], "unsupported_session")
        self.assertEqual(cal.previous_session(d("2026-11-09")), d("2026-11-08"))
        self.assertEqual(cal.collection_status(d("2026-12-11"))[0], "calendar_not_covered")

    def test_muhurat_is_neither_context_nor_skipped(self) -> None:
        candles = pd.concat([
            priced("2026-11-06", 100),
            priced("2026-11-08", 101, bars=1, start="14:20"),
            priced("2026-11-09", 102, bars=10),
        ])
        result = build_session_context(
            candles, stamp("2026-11-09 10:00"),
            calendar=self.candidate(), required_sessions=1,
        )
        self.assertEqual(result.reason_code, SPECIAL_SESSION)

    def test_production_coverage_and_identity_remain_fail_closed(self) -> None:
        actual = load_default_calendar()
        self.assertEqual(actual.calendar_id, "nse-verified-2024-12-09_2026-01-02-r2:c531174167a9")
        self.assertNotEqual(self.candidate().calendar_id, actual.calendar_id)
        for day in ("2026-01-03", "2026-01-15", "2026-02-01", "2026-11-08", "2026-12-10"):
            self.assertEqual(actual.collection_status(d(day))[0], "calendar_not_covered")


class CalendarLoaderTests(unittest.TestCase):
    def test_malformed_calendars_are_rejected(self) -> None:
        def mutate(change):
            data = payload(holidays=["2025-01-02", "2025-01-08"], specials=[SATURDAY])
            change(data)
            return data

        cases = {
            "duplicate holiday": (lambda p: p["holidays"].append(copy.deepcopy(p["holidays"][-1])), "duplicate holiday"),
            "unsorted holidays": (lambda p: p["holidays"].reverse(), "ascending date order"),
            "duplicate special date": (
                lambda p: p["special_sessions"].append(copy.deepcopy(p["special_sessions"][0])),
                "duplicate special-session",
            ),
            "unsorted specials": (
                lambda p: p["special_sessions"].insert(
                    0, {"date": "2025-01-11", "session_type": "special_full", "open": "09:15",
                        "close": "15:30", "status": "verified", "evidence": TEST_CIRCULAR}),
                "ascending date order",
            ),
            "date both holiday and special": (
                lambda p: p.update(special_sessions=[
                    {"date": "2025-01-08", "session_type": "special_full", "open": "09:15",
                     "close": "15:30", "status": "verified", "evidence": TEST_CIRCULAR}]),
                "both holiday and special",
            ),
            "weekend holiday": (
                lambda p: p["holidays"].append(
                    {"date": "2025-01-11", "status": "verified", "evidence": TEST_CIRCULAR}), "is a weekend"),
            "holiday outside coverage": (
                lambda p: p["holidays"].append(
                    {"date": "2025-02-05", "status": "verified", "evidence": TEST_CIRCULAR}),
                "outside the coverage"),
            "special outside coverage": (
                lambda p: p["special_sessions"].append(
                    {"date": "2025-02-08", "session_type": "special_full", "open": "09:15",
                     "close": "15:30", "status": "verified", "evidence": TEST_CIRCULAR}),
                "outside the coverage",
            ),
            "bad status": (lambda p: p["holidays"][0].update(status="trusted"), "status must be"),
            "regular as special": (lambda p: p["special_sessions"][0].update(session_type="regular"), "session_type"),
            "bad date": (lambda p: p["holidays"][0].update(date="02-01-2025"), "invalid ISO date"),
            "open without close": (lambda p: p["special_sessions"][0].update(close=None), "both be given"),
            "open after close": (
                lambda p: p["special_sessions"][0].update(open="15:30", close="09:15"), "before close"),
            "off-grid time": (lambda p: p["special_sessions"][0].update(open="09:17"), "5-minute boundary"),
            "special_full wrong hours": (lambda p: p["special_sessions"][0].update(open="10:00"), "special_full"),
            "shortened without times": (
                lambda p: p["special_sessions"][0].update(session_type="shortened", open=None, close=None),
                "explicit open and close",
            ),
            "wrong exchange": (lambda p: p.update(exchange="BSE"), "exchange"),
            "wrong timezone": (lambda p: p.update(timezone="UTC"), "timezone"),
            "missing version": (lambda p: p.update(calendar_version=""), "calendar_version"),
            "coverage reversed": (
                lambda p: p.update(coverage={"start": "2025-02-01", "end": "2025-01-01"}), "must not be after"),
            "wrong regular hours": (
                lambda p: p.update(regular_session={"open": "09:00", "close": "15:30"}), "09:15-15:30"),
            "bad source status": (lambda p: p["source"].update(status="maybe"), "source.status"),
            "holidays not a list": (lambda p: p.update(holidays={"2025-01-02": "verified"}), "must be a list"),
            "verified source without circulars": (
                lambda p: p["source"].update(circulars=[]), "must list the circulars"),
            "circular without reference": (
                lambda p: p["source"]["circulars"][0].update(reference=""), "reference is required"),
            "circular without https url": (
                lambda p: p["source"]["circulars"][0].update(url="http://example.invalid/x.pdf"), "https URL"),
            "circular with bad date": (
                lambda p: p["source"]["circulars"][0].update(date="December 2024"), "invalid ISO date"),
            "duplicate circular": (
                lambda p: p["source"]["circulars"].append(copy.deepcopy(p["source"]["circulars"][0])),
                "duplicate circular"),
            "verified holiday without evidence": (
                lambda p: p["holidays"][0].pop("evidence"), "needs an evidence"),
            "verified special without evidence": (
                lambda p: p["special_sessions"][0].pop("evidence"), "needs an evidence"),
            "evidence not a listed circular": (
                lambda p: p["holidays"][0].update(evidence="NSE/CMTR/00000"), "not listed in source.circulars"),
        }
        for name, (change, pattern) in cases.items():
            with self.subTest(case=name), self.assertRaisesRegex(CalendarError, pattern):
                TradingCalendar.from_dict(mutate(change))

    def test_calendar_id_is_reproducible_and_content_sensitive(self) -> None:
        first = TradingCalendar.from_dict(payload(["2025-01-02"], [SATURDAY]))
        again = TradingCalendar.from_dict(payload(["2025-01-02"], [SATURDAY]))
        reordered = payload(["2025-01-02"], [SATURDAY])
        reordered = {key: reordered[key] for key in reversed(list(reordered))}
        self.assertEqual(first.calendar_id, again.calendar_id)
        self.assertEqual(first.calendar_id, TradingCalendar.from_dict(reordered).calendar_id)
        self.assertTrue(first.calendar_id.startswith("test-calendar-r1:"))
        self.assertNotEqual(first.calendar_id, TradingCalendar.from_dict(payload(["2025-01-03"], [SATURDAY])).calendar_id)
        self.assertNotEqual(first.calendar_id, TradingCalendar.from_dict(payload(["2025-01-02"], [])).calendar_id)
        self.assertNotEqual(
            first.calendar_id,
            TradingCalendar.weekday_rule([d("2025-01-02")]).calendar_id,
        )

    def test_verification_requires_source_and_every_entry(self) -> None:
        self.assertTrue(calendar(["2025-01-02"], [SATURDAY]).verified)
        observed = calendar(["2025-01-02"], [SATURDAY], status="observed")
        self.assertFalse(observed.verified)
        self.assertEqual(
            observed.unverified_entries(),
            ["source:observed", "holiday:2025-01-02", "special_full:2025-01-04"],
        )
        mixed = payload(["2025-01-02"], [SATURDAY])
        mixed["special_sessions"][0]["status"] = "observed"
        self.assertFalse(TradingCalendar.from_dict(mixed).verified)
        self.assertFalse(TradingCalendar.weekday_rule().verified)

    def test_derive_observed_calendar_lists_candidates_only(self) -> None:
        candles = pd.concat([
            priced("2025-01-01", 100),           # Wed regular
            priced("2025-01-03", 100),           # Fri regular (Thu 2nd missing)
            priced("2025-01-04", 100),           # Sat full grid
            priced("2025-01-06", 100, bars=17),  # Mon partial
        ])
        found = derive_observed_calendar(candles, d("2025-01-01"), d("2025-01-07"))
        self.assertEqual(found["holidays"], [d("2025-01-02"), d("2025-01-07")])
        self.assertEqual(
            found["special_sessions"],
            [{"date": d("2025-01-04"), "session_type": "special_full", "bars": 75},
             {"date": d("2025-01-06"), "session_type": "special", "bars": 17}],
        )

    def test_project_calendar_file_is_verified_with_official_evidence(self) -> None:
        cal = TradingCalendar.from_file(CALENDAR_FILE)
        self.assertTrue(cal.require_verified)
        self.assertTrue(cal.verified)
        self.assertEqual(cal.unverified_entries(), [])
        self.assertEqual(cal.version, "nse-verified-2024-12-09_2026-01-02-r2")
        self.assertEqual(cal.coverage, (d("2024-12-09"), d("2026-01-02")))
        self.assertEqual(cal.source_status, "verified")
        raw = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
        for entry in (*raw["holidays"], *raw["special_sessions"]):
            self.assertEqual(entry["status"], "verified", entry["date"])
            self.assertIn(entry["evidence"], OFFICIAL_CIRCULARS, entry["date"])
        self.assertEqual(
            {c["reference"]: (c["date"], c["url"]) for c in raw["source"]["circulars"]},
            OFFICIAL_CIRCULARS,
        )
        for circular in raw["source"]["circulars"]:
            self.assertRegex(circular["sha256"], r"^[0-9a-f]{64}$")

    def test_project_calendar_holidays_equal_the_official_lists(self) -> None:
        cal = load_default_calendar()
        self.assertEqual(cal.holidays, OFFICIAL_HOLIDAYS_IN_COVERAGE)
        self.assertEqual(len(cal.holidays), 14)
        self.assertNotIn(d("2025-10-21"), cal.holidays)
        self.assertEqual(set(cal.special_sessions), {d("2025-02-01"), d("2025-10-21")})
        for day in ("2025-01-01", "2025-12-24", "2025-12-26", "2026-01-01", "2026-01-02"):
            self.assertEqual(cal.lookup(d(day)).spec.session_type, "regular", day)
        raw = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
        self.assertEqual(
            {h["date"]: h["evidence"] for h in raw["holidays"]},
            {**{day: "NSE/CMTR/59722" for day in ("2024-12-25",)},
             **{day.isoformat(): "NSE/CMTR/65587" for day in OFFICIAL_HOLIDAYS_IN_COVERAGE if day.year == 2025}},
        )

    def test_special_saturday_session_is_represented_per_circular_65729(self) -> None:
        cal = load_default_calendar()
        saturday = cal.lookup(d("2025-02-01"))
        self.assertEqual(saturday.kind, KIND_SESSION)
        spec = saturday.spec
        self.assertEqual((spec.session_type, spec.open_time, spec.close_time, spec.status),
                         ("special_full", time(9, 15), time(15, 30), "verified"))
        self.assertTrue(spec.standard_grid)
        grid = spec.expected_index()
        self.assertEqual((len(grid), grid[0], grid[-1]), (75, stamp("2025-02-01 09:15"), stamp("2025-02-01 15:25")))
        self.assertEqual(cal.lookup(d("2025-02-02")).kind, KIND_CLOSED)
        self.assertEqual(cal.previous_session(d("2025-02-03")), d("2025-02-01"))
        self.assertEqual(cal.previous_session(d("2025-02-01")), d("2025-01-31"))
        # End to end with the project calendar and synthetic candles.
        candles = pd.concat([priced("2025-01-31", 100), priced("2025-02-01", 110), priced("2025-02-03", 105, 20)])
        result = build_session_context(candles, stamp("2025-02-03 10:50"))
        self.assertTrue(result.available)
        self.assertTrue(result.calendar_verified)
        self.assertEqual(result.context_session_dates, (d("2025-01-31"), d("2025-02-01")))

    def test_muhurat_session_hours_are_13_45_to_14_45_per_circular_70319(self) -> None:
        cal = load_default_calendar()
        muhurat = cal.lookup(d("2025-10-21"))
        self.assertEqual(muhurat.kind, KIND_SESSION)
        spec = muhurat.spec
        self.assertEqual((spec.session_type, spec.open_time, spec.close_time, spec.status),
                         ("muhurat", time(13, 45), time(14, 45), "verified"))
        self.assertFalse(spec.standard_grid)
        grid = spec.expected_index()
        self.assertEqual((len(grid), grid[0], grid[-1]), (12, stamp("2025-10-21 13:45"), stamp("2025-10-21 14:40")))
        self.assertEqual(cal.lookup(d("2025-10-22")).kind, KIND_CLOSED)

    def test_muhurat_stays_out_of_context_and_is_never_skipped_with_the_project_calendar(self) -> None:
        cal = load_default_calendar()
        muhurat_day = priced("2025-10-21", 105, bars=12, start="13:45")
        full = pd.concat([priced("2025-10-16", 100), priced("2025-10-17", 101), priced("2025-10-20", 102)])
        # Even with complete regular sessions before it, the session after Muhurat is refused.
        for decision, current in (("2025-10-23 10:50", priced("2025-10-23", 103, 20)),
                                  ("2025-10-24 10:50", priced("2025-10-24", 104, 20))):
            earlier = priced("2025-10-23", 103) if decision.startswith("2025-10-24") else None
            frames = [full, muhurat_day] + ([earlier] if earlier is not None else []) + [current]
            result = build_session_context(pd.concat(frames), stamp(decision), calendar=cal)
            self.assertFalse(result.available, decision)
            self.assertEqual(result.reason_code, SPECIAL_SESSION, decision)
        self.assertEqual(
            build_session_context(
                pd.concat([full, muhurat_day]), stamp("2025-10-21 13:55"), calendar=cal
            ).reason_code,
            SPECIAL_SESSION,
        )
        self.assertEqual(
            build_v2_features(
                pd.concat([full, muhurat_day, priced("2025-10-23", 103)]), stamp("2025-10-23 10:00"), calendar=cal,
                availability_policy=AvailabilityPolicy("historical_assume_close")
            ).reason_code,
            SPECIAL_SESSION,
        )

    def test_dates_after_the_coverage_end_remain_not_covered(self) -> None:
        cal = load_default_calendar()
        self.assertEqual(cal.coverage[1], d("2026-01-02"))
        self.assertEqual(cal.lookup(d("2026-01-02")).kind, KIND_SESSION)
        for day in ("2026-01-03", "2026-01-05", "2026-01-26", "2026-02-02"):
            self.assertEqual(cal.lookup(d(day)).kind, KIND_UNKNOWN, day)
        self.assertEqual(cal.lookup(d("2024-12-08")).kind, KIND_UNKNOWN)
        candles = pd.concat([priced("2025-12-31", 100), priced("2026-01-01", 101),
                             priced("2026-01-02", 102), priced("2026-01-05", 103, 20)])
        after = build_session_context(candles, stamp("2026-01-05 10:50"))
        self.assertEqual(after.reason_code, CALENDAR_NOT_COVERED)
        last_covered = build_session_context(candles, stamp("2026-01-02 09:25"))
        self.assertTrue(last_covered.available)
        self.assertEqual(last_covered.context_session_dates, (d("2025-12-31"), d("2026-01-01")))
        self.assertEqual(
            build_v2_features(candles, stamp("2026-01-05 10:50"), availability_policy=AvailabilityPolicy("historical_assume_close")).reason_code, CALENDAR_NOT_COVERED
        )

    def test_calendar_identity_changes_with_content_and_version(self) -> None:
        raw = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
        base = TradingCalendar.from_dict(raw)
        self.assertEqual(base.calendar_id, load_default_calendar().calendar_id)
        self.assertTrue(base.calendar_id.startswith("nse-verified-2024-12-09_2026-01-02-r2:"))
        self.assertNotEqual(base.calendar_id, PREVIOUS_OBSERVED_CALENDAR_ID)
        self.assertNotEqual(base.calendar_id.split(":")[0], PREVIOUS_OBSERVED_CALENDAR_ID.split(":")[0])
        versioned = copy.deepcopy(raw)
        versioned["calendar_version"] = "nse-verified-2024-12-09_2026-01-02-r3"
        changed_version = TradingCalendar.from_dict(versioned)
        self.assertNotEqual(base.calendar_id, changed_version.calendar_id)
        self.assertNotEqual(base.content_hash, changed_version.content_hash)
        edited = copy.deepcopy(raw)
        edited["special_sessions"][1]["close"] = "14:50"
        self.assertNotEqual(base.content_hash, TradingCalendar.from_dict(edited).content_hash)
        removed = copy.deepcopy(raw)
        removed["holidays"].pop()
        self.assertNotEqual(base.content_hash, TradingCalendar.from_dict(removed).content_hash)
        reordered = {key: raw[key] for key in reversed(list(raw))}
        self.assertEqual(base.calendar_id, TradingCalendar.from_dict(reordered).calendar_id)
        stale = copy.deepcopy(raw)
        stale["holidays"][0]["status"] = "observed"
        self.assertFalse(TradingCalendar.from_dict(stale).verified)


class CalendarContextTests(unittest.TestCase):
    def test_friday_followed_by_a_normal_monday(self) -> None:
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110), priced("2025-01-06", 120, 20)])
        result = build_session_context(candles, stamp("2025-01-06 10:50"), calendar=calendar())
        self.assertTrue(result.available)
        self.assertEqual(result.context_session_dates, (d("2025-01-02"), d("2025-01-03")))
        self.assertTrue(result.calendar_verified)
        self.assertEqual(result.calendar_id, calendar().calendar_id)

    def test_saturday_special_session_followed_by_monday(self) -> None:
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110),
                             priced("2025-01-04", 120), priced("2025-01-06", 125, 20)])
        result = build_session_context(candles, stamp("2025-01-06 10:50"), calendar=calendar(specials=[SATURDAY]))
        self.assertTrue(result.available)
        self.assertEqual(result.context_session_dates, (d("2025-01-03"), d("2025-01-04")))
        self.assertTrue(result.context.index.is_monotonic_increasing)
        self.assertEqual(len(result.context), 150)
        saturday_now = build_session_context(candles, stamp("2025-01-04 10:00"), calendar=calendar(specials=[SATURDAY]))
        self.assertTrue(saturday_now.available)
        self.assertEqual(saturday_now.context_session_dates, (d("2025-01-02"), d("2025-01-03")))

    def test_missing_special_session_entry_is_refused_not_mislabelled(self) -> None:
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110),
                             priced("2025-01-04", 120), priced("2025-01-06", 125, 20)])
        for refused in (
            build_session_context(candles, stamp("2025-01-06 10:50"), calendar=calendar()),
            build_session_context(candles, stamp("2025-01-06 10:50"), holidays=""),
        ):
            self.assertFalse(refused.available)
            self.assertEqual(refused.reason_code, UNLISTED_SESSION_DATA)
        self.assertEqual(
            build_session_context(candles, stamp("2025-01-04 10:50"), calendar=calendar()).reason_code,
            NON_TRADING_DAY,
        )

    def test_regular_holiday_is_skipped_and_holiday_candles_are_refused(self) -> None:
        cal = calendar(holidays=["2025-01-02"])
        candles = pd.concat([priced("2024-12-31", 100), priced("2025-01-01", 105), priced("2025-01-03", 110, 20)])
        result = build_session_context(candles, stamp("2025-01-03 10:50"), calendar=cal)
        self.assertEqual(result.context_session_dates, (d("2024-12-31"), d("2025-01-01")))
        with_holiday_data = pd.concat([candles, priced("2025-01-02", 108, 5)]).sort_index()
        self.assertEqual(
            build_session_context(with_holiday_data, stamp("2025-01-03 10:50"), calendar=cal).reason_code,
            UNLISTED_SESSION_DATA,
        )
        self.assertEqual(
            build_session_context(candles, stamp("2025-01-02 09:25"), calendar=cal).reason_code,
            "no_current_candles",
        )
        on_holiday = pd.concat([candles, priced("2025-01-02", 108, 3)]).sort_index()
        self.assertEqual(
            build_session_context(on_holiday, stamp("2025-01-02 09:25"), calendar=cal).reason_code,
            NON_TRADING_DAY,
        )

    def test_muhurat_session_is_never_context_and_never_skipped(self) -> None:
        cal = calendar(specials=[("2025-01-06", "muhurat", "13:45", "14:45")])
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110),
                             priced("2025-01-06", 115, bars=12, start="13:45"),
                             priced("2025-01-07", 120, 20)])
        after = build_session_context(candles, stamp("2025-01-07 10:50"), calendar=cal)
        self.assertEqual(after.reason_code, SPECIAL_SESSION)
        self.assertEqual(after.assessments[0].session_date, d("2025-01-06"))
        during = build_session_context(candles, stamp("2025-01-06 13:55"), calendar=cal)
        self.assertEqual(during.reason_code, SPECIAL_SESSION)
        unknown_grid = calendar(specials=[("2025-01-06", "muhurat", None, None)])
        self.assertEqual(
            build_session_context(candles, stamp("2025-01-07 10:50"), calendar=unknown_grid).reason_code,
            SPECIAL_SESSION,
        )

    def test_shortened_session_is_refused_without_fabricating_candles(self) -> None:
        cal = calendar(specials=[("2025-01-03", "shortened", "09:15", "12:30")])
        short = priced("2025-01-03", 110, bars=39)
        candles = pd.concat([priced("2025-01-01", 100), priced("2025-01-02", 105), short,
                             priced("2025-01-06", 120, 20)])
        before = candles.copy()
        after = build_session_context(candles, stamp("2025-01-06 10:50"), calendar=cal)
        self.assertEqual(after.reason_code, SPECIAL_SESSION)
        self.assertEqual(after.assessments[0].bars, 39)
        current = build_session_context(candles, stamp("2025-01-03 10:00"), calendar=cal)
        self.assertEqual(current.reason_code, SPECIAL_SESSION)
        pd.testing.assert_frame_equal(candles, before)
        incomplete = pd.concat([priced("2025-01-01", 100), priced("2025-01-02", 105),
                                priced("2025-01-03", 110, bars=38), priced("2025-01-06", 120, 20)])
        self.assertEqual(
            build_session_context(incomplete, stamp("2025-01-06 10:50"), calendar=cal).reason_code,
            SPECIAL_SESSION,
        )
        short_regular_day = pd.concat([priced("2025-01-01", 100), priced("2025-01-02", 105, bars=39),
                                       priced("2025-01-03", 110, 20)])
        self.assertEqual(
            build_session_context(short_regular_day, stamp("2025-01-03 10:50"), calendar=calendar()).reason_code,
            SESSION_INCOMPLETE,
        )

    def test_duplicate_and_misordered_candles_are_refused(self) -> None:
        cal = calendar(specials=[SATURDAY])
        saturday = priced("2025-01-04", 120)
        for prior in (pd.concat([saturday, saturday.iloc[[10]]]), pd.concat([saturday.iloc[10:], saturday.iloc[:10]])):
            candles = pd.concat([priced("2025-01-03", 110), prior, priced("2025-01-06", 125, 20)])
            self.assertEqual(
                build_session_context(candles, stamp("2025-01-06 10:50"), calendar=cal).reason_code,
                DUPLICATE_OR_UNORDERED,
            )
        self.assertEqual(
            build_session_context(pd.concat([priced("2025-01-04", 120)]), stamp("2025-01-04 10:00"),
                                  calendar=cal).reason_code,
            INSUFFICIENT_HISTORY,
        )

    def test_unverified_calendar_is_refused_unless_explicitly_allowed(self) -> None:
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110), priced("2025-01-06", 120, 20)])
        strict = calendar(status="observed")
        refused = build_session_context(candles, stamp("2025-01-06 10:50"), calendar=strict)
        self.assertEqual(refused.reason_code, UNVERIFIED_CALENDAR)
        self.assertFalse(refused.calendar_verified)
        self.assertEqual(refused.calendar_id, strict.calendar_id)
        allowed = build_session_context(
            candles, stamp("2025-01-06 10:50"), calendar=calendar(status="observed", require_verified=False)
        )
        self.assertTrue(allowed.available)
        self.assertFalse(allowed.calendar_verified)
        verified_default = build_session_context(
            pd.concat([priced("2025-01-01", 100), priced("2025-01-02", 101), priced("2025-01-03", 102, 20)]),
            stamp("2025-01-03 10:50"),
        )
        self.assertTrue(verified_default.available)
        self.assertTrue(verified_default.calendar_verified)

    def test_coverage_limits_are_enforced(self) -> None:
        candles = pd.concat([priced("2025-02-03", 100, 5)])
        self.assertEqual(
            build_session_context(candles, stamp("2025-02-03 09:35"), calendar=calendar()).reason_code,
            CALENDAR_NOT_COVERED,
        )
        early = pd.concat([priced("2024-12-30", 100), priced("2024-12-31", 105, 5)])
        self.assertEqual(
            build_session_context(early, stamp("2024-12-31 09:35"), calendar=calendar()).reason_code,
            CALENDAR_NOT_COVERED,
        )

    def test_calendar_and_legacy_arguments_are_mutually_exclusive(self) -> None:
        candles = pd.concat([priced("2025-01-03", 100, 5)])
        for extra in ({"holidays": ""}, {"special_sessions": "2025-01-02"}):
            with self.assertRaises(ValueError):
                build_session_context(candles, stamp("2025-01-03 09:35"), calendar=calendar(), **extra)


class CalendarFeatureLevelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110),
                                  priced("2025-01-04", 120), priced("2025-01-06", 125)])
        self.cal = calendar(specials=[SATURDAY])

    def test_previous_session_levels_and_gap_come_from_the_saturday_session(self) -> None:
        result = build_v2_features(self.candles, stamp("2025-01-06 10:00"), calendar=self.cal, availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertTrue(result.available)
        saturday = self.candles.loc["2025-01-04"]
        friday = self.candles.loc["2025-01-03"]
        monday_open = float(self.candles.loc[stamp("2025-01-06 09:15"), "open"])
        levels = result.prior_levels
        self.assertEqual(levels.session_date, d("2025-01-04"))
        self.assertEqual((levels.high, levels.low, levels.close),
                         (float(saturday["high"].max()), float(saturday["low"].min()), float(saturday["close"].iloc[-1])))
        self.assertNotEqual(levels.high, float(friday["high"].max()))
        sat_close = float(saturday["close"].iloc[-1])
        self.assertAlmostEqual(result.features["overnight_gap_pct"].iloc[0], monday_open / sat_close - 1)
        self.assertAlmostEqual(result.overnight_shift, monday_open - sat_close)
        row = result.features.iloc[0]
        close_now = float(self.candles.loc[stamp("2025-01-06 10:00"), "close"])
        self.assertAlmostEqual(row["dist_prev_high"], close_now / levels.high - 1)
        self.assertAlmostEqual(row["dist_prev_close"], close_now / sat_close - 1)
        self.assertEqual(result.session_context.context_session_dates, (d("2025-01-03"), d("2025-01-04")))
        self.assertEqual(result.session_context.calendar_id, self.cal.calendar_id)

    def test_weekday_only_rule_cannot_silently_use_friday(self) -> None:
        result = build_v2_features(self.candles, stamp("2025-01-06 10:00"), holidays="", availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, UNLISTED_SESSION_DATA)
        self.assertTrue(result.features.empty)

    def test_friday_to_monday_without_special_sessions_uses_friday(self) -> None:
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110), priced("2025-01-06", 125)])
        result = build_v2_features(candles, stamp("2025-01-06 10:00"), calendar=calendar(), availability_policy=AvailabilityPolicy("historical_assume_close"))
        friday = candles.loc["2025-01-03"]
        self.assertEqual(result.prior_levels.session_date, d("2025-01-03"))
        self.assertEqual(result.prior_levels.close, float(friday["close"].iloc[-1]))

    def test_saturday_can_itself_be_a_decision_session(self) -> None:
        result = build_v2_features(self.candles, stamp("2025-01-04 10:00"), calendar=self.cal, availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertTrue(result.available)
        self.assertEqual(result.features["day_of_week"].iloc[0], 5.0)
        self.assertEqual(result.prior_levels.session_date, d("2025-01-03"))

    def test_session_after_muhurat_is_refused_by_the_feature_builder(self) -> None:
        cal = calendar(specials=[("2025-01-06", "muhurat", "13:45", "14:45")])
        candles = pd.concat([priced("2025-01-02", 100), priced("2025-01-03", 110),
                             priced("2025-01-06", 115, bars=12, start="13:45"), priced("2025-01-07", 120)])
        result = build_v2_features(candles, stamp("2025-01-07 10:00"), calendar=cal, availability_policy=AvailabilityPolicy("historical_assume_close"))
        self.assertFalse(result.available)
        self.assertEqual(result.reason_code, SPECIAL_SESSION)


if __name__ == "__main__":
    unittest.main()
