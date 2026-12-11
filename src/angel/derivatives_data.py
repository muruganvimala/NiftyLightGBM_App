"""Read-only collection and persistence for NIFTY futures and option quotes."""

from __future__ import annotations

import json
import math
import uuid
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from config.settings import settings
from src.angel.angel_client import AngelClient
from src.angel.historical_data import (
    HistoricalDataFetcher,
    backup_and_atomic_replace,
)
from src.angel.instrument_master import InstrumentMaster
from src.angel.incremental import (
    checkpoint_is_current,
    incremental_from_time,
    persisted_checkpoint,
)
from src.utils.logger import get_logger
from src.utils.trading_calendar import COLLECT_OK, TradingCalendar, resolve_calendar

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
FIVE_MINUTES = pd.Timedelta(minutes=5)
MARKET_QUOTE_MAX_TOKENS = 50
# exchFeedTime has whole-second resolution; a lead of at most one tick over the
# local retrieval clock is quantization/clock noise. Anything larger is rejected.
FEED_TIMESTAMP_RESOLUTION = pd.Timedelta(seconds=1)
FUTURES_PRICE_PATH = settings.raw_dir / "futures" / "nifty_futures_5min.csv"
FUTURES_OI_PATH = settings.raw_dir / "futures" / "nifty_futures_oi_5min.csv"
OPTIONS_SNAPSHOT_PATH = settings.raw_dir / "options" / "nifty_options_snapshots.csv"
QUALITY_REPORT_PATH = settings.reports_dir / "nifty_derivatives_data_quality.json"
MAX_STALENESS = pd.Timedelta(
    minutes=settings.derivatives_max_staleness_minutes
)


class DerivativesDataError(RuntimeError):
    """Raised when a derivatives response cannot be safely validated."""


def validate_prospective_session(calendar: TradingCalendar, day: date) -> None:
    if not calendar.verified:
        raise DerivativesDataError(f"unverified_calendar: {calendar.calendar_id}")
    status, _, reason = calendar.collection_status(day)
    if status != COLLECT_OK:
        raise DerivativesDataError(f"{status}: {day.isoformat()}: {reason}")


def validate_futures_collection(
    calendar: TradingCalendar, start: date, end: date, now: datetime, prospective: bool
) -> None:
    if start > end:
        raise ValueError("start_date must be on or before end_date.")
    if now.tzinfo is None:
        raise ValueError("Collection time must be timezone-aware.")
    today = now.astimezone(IST).date()
    if end > today:
        raise DerivativesDataError("Future futures-collection dates are not supported.")
    if prospective and (start != today or end != today):
        raise DerivativesDataError("Prospective futures collection must target the current IST session.")
    if start <= today <= end:
        validate_prospective_session(calendar, today)


def _option_availability_floor(frame: pd.DataFrame) -> pd.Series:
    required = {"snapshot_id", "source_timestamp", "capture_completed_at"}
    missing = required.difference(frame.columns)
    if missing:
        raise DerivativesDataError(
            f"Saved option snapshots lack required fields: {sorted(missing)}"
        )

    timestamps: dict[str, pd.Series] = {}
    for column in ("source_timestamp", "capture_completed_at"):
        parsed = pd.to_datetime(frame[column], errors="coerce", utc=True)
        if parsed.isna().any():
            raise DerivativesDataError(
                f"Saved option snapshots contain invalid {column} values."
            )
        timestamps[column] = parsed
    for column in (
        "source_trade_timestamp",
        "retrieved_at",
        "underlying_source_timestamp",
        "underlying_retrieved_at",
    ):
        if column not in frame:
            continue
        raw = frame[column]
        present = raw.notna() & raw.astype(str).str.strip().ne("")
        parsed = pd.to_datetime(raw.where(present), errors="coerce", utc=True)
        if (present & parsed.isna()).any():
            raise DerivativesDataError(
                f"Saved option snapshots contain invalid {column} values."
            )
        timestamps[column] = parsed

    row_floor = pd.concat(timestamps, axis=1).max(axis=1)
    return row_floor.groupby(frame["snapshot_id"], sort=False).transform("max")


def _ist_timestamp(value: Any) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise DerivativesDataError("SmartAPI returned an invalid exchange timestamp.")
    if timestamp.tzinfo is None:
        return timestamp.tz_localize(IST)
    return timestamp.tz_convert(IST)


def _parse_quote_timestamp(
    value: Any,
    field: str = "exchFeedTime",
    *,
    allow_missing: bool = False,
) -> pd.Timestamp:
    if not isinstance(value, str) or not value.strip():
        if allow_missing:
            return pd.NaT
        raise DerivativesDataError(f"Market quote is missing {field}.")
    normalized = value.strip().lower()
    if normalized in {"0", "0.0", "none", "null", "nan", "nat"}:
        if allow_missing:
            return pd.NaT
        raise DerivativesDataError(f"Market quote is missing {field}.")
    parsed = pd.to_datetime(
        value.strip(), format="%d-%b-%Y %H:%M:%S", errors="coerce"
    )
    if pd.isna(parsed):
        parsed = pd.to_datetime(value.strip(), errors="coerce")
    if pd.isna(parsed):
        if allow_missing:
            return pd.NaT
        raise DerivativesDataError(
            f"Market quote {field} has an unsupported format."
        )
    timestamp = _ist_timestamp(parsed)
    if allow_missing and timestamp.date() == date(1970, 1, 1):
        return pd.NaT
    return timestamp


def _timestamp_age_diagnostics(
    values: list[Any],
    reference: pd.Timestamp,
    max_staleness: pd.Timedelta,
) -> tuple[dict[str, Any], pd.Series, pd.Series]:
    timestamps = pd.to_datetime(pd.Series(values), errors="coerce", utc=True)
    ages = reference - timestamps
    valid_ages = ages.dropna().dt.total_seconds()
    stale_ages = ages[ages > max_staleness].dropna().dt.total_seconds()
    return (
        {
            "timestamp_min_utc": (
                timestamps.min().isoformat() if timestamps.notna().any() else None
            ),
            "timestamp_max_utc": (
                timestamps.max().isoformat() if timestamps.notna().any() else None
            ),
            "missing_or_invalid_count": int(timestamps.isna().sum()),
            "stale_count": int((ages > max_staleness).sum()),
            "future_count": int((timestamps > reference).sum()),
            "age_min_seconds": (
                float(valid_ages.min()) if not valid_ages.empty else None
            ),
            "age_max_seconds": (
                float(valid_ages.max()) if not valid_ages.empty else None
            ),
            "stale_age_min_seconds": (
                float(stale_ages.min()) if not stale_ages.empty else None
            ),
            "stale_age_max_seconds": (
                float(stale_ages.max()) if not stale_ages.empty else None
            ),
        },
        timestamps,
        ages,
    )


def validate_snapshot_timestamps(
    frame: pd.DataFrame,
    underlying: dict[str, Any],
    capture_started_at: datetime | pd.Timestamp,
    capture_completed_at: datetime | pd.Timestamp,
    max_staleness: pd.Timedelta = MAX_STALENESS,
    timestamp_parse_errors: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Diagnose causal option timestamps; only exchange-feed age gates freshness."""
    completed = _ist_timestamp(capture_completed_at).tz_convert("UTC")
    started = _ist_timestamp(capture_started_at).tz_convert("UTC")
    feed_stats, feed_times, feed_ages = _timestamp_age_diagnostics(
        frame["source_timestamp"].tolist(), completed, max_staleness
    )
    trade_values = (
        frame["source_trade_timestamp"].tolist()
        if "source_trade_timestamp" in frame
        else [pd.NaT] * len(frame)
    )
    trade_stats, trade_times, trade_ages = _timestamp_age_diagnostics(
        trade_values, completed, max_staleness
    )
    underlying_stats, underlying_times, _ = (
        _timestamp_age_diagnostics(
            [underlying.get("source_timestamp")], completed, max_staleness
        )
    )
    retrieval_stats, retrieval_times, _ = _timestamp_age_diagnostics(
        frame["retrieved_at"].tolist(), completed, max_staleness
    )
    underlying_retrieved_at = pd.to_datetime(
        [underlying.get("retrieved_at")], errors="coerce", utc=True
    )
    underlying_retrieval_after_capture = bool(
        underlying_retrieved_at.notna().all()
        and (underlying_retrieved_at[0] > completed)
    )
    retrieval_after_capture = retrieval_times > completed
    feed_after_retrieval = (
        feed_times
        > retrieval_times + pd.Timedelta(minutes=1)
    )
    trade_after_retrieval = trade_times > retrieval_times
    underlying_age_at_retrieval = (
        underlying_retrieved_at[0] - underlying_times[0]
        if underlying_retrieved_at.notna().all()
        and underlying_times.notna().all()
        else pd.NaT
    )
    option_types = frame["option_type"].astype(str).str.upper()
    feed_stale = feed_ages > max_staleness
    trade_stale = trade_ages > max_staleness
    underlying_stale = bool(underlying_stats["stale_count"])
    stale_rows = feed_stale | underlying_stale
    legacy_stale_rows = stale_rows | trade_stale
    future_rows = (
        (feed_times > completed)
        | (trade_times > completed)
        | bool(underlying_stats["future_count"])
    )
    by_option_type: dict[str, dict[str, int]] = {}
    for option_type in ("CE", "PE"):
        selected = option_types.eq(option_type)
        by_option_type[option_type] = {
            "contracts_received": int(selected.sum()),
            "stale_feed_timestamp_count": int((feed_stale & selected).sum()),
            "stale_trade_timestamp_count": int((trade_stale & selected).sum()),
            "stale_quote_observation_count": int((stale_rows & selected).sum()),
            "legacy_any_timestamp_stale_count": int(
                (legacy_stale_rows & selected).sum()
            ),
            "missing_or_invalid_feed_timestamp_count": int(
                (feed_times.isna() & selected).sum()
            ),
            "missing_trade_timestamp_count": int(
                (trade_times.isna() & selected).sum()
            ),
        }

    parse_errors = timestamp_parse_errors or []
    reasons: list[str] = []
    if feed_stats["missing_or_invalid_count"]:
        reasons.append("missing or invalid option exchange-feed timestamp")
    if feed_stats["stale_count"]:
        reasons.append("stale option exchange-feed timestamp")
    if underlying_stats["missing_or_invalid_count"]:
        reasons.append("missing or invalid underlying exchange-feed timestamp")
    if underlying_stale:
        reasons.append("stale underlying exchange-feed timestamp")
    if feed_stats["future_count"]:
        reasons.append("future-dated option exchange-feed timestamp")
    if trade_stats["future_count"]:
        reasons.append("future-dated option trade timestamp")
    if underlying_stats["future_count"]:
        reasons.append("future-dated underlying exchange-feed timestamp")
    if retrieval_after_capture.any() or underlying_retrieval_after_capture:
        reasons.append("retrieval timestamp is after snapshot capture completion")
    if feed_after_retrieval.any():
        reasons.append(
            "option exchange-feed timestamp is over one minute after retrieval"
        )
    if parse_errors:
        reasons.append("one or more option timestamps could not be parsed")

    option_retrieval_valid = retrieval_times.notna()
    underlying_retrieval_valid = bool(underlying_retrieved_at.notna().all())
    if not option_retrieval_valid.all() or not underlying_retrieval_valid:
        reasons.append("missing or invalid retrieval timestamp")
    if started > completed:
        reasons.append("capture start is after capture completion")

    return {
        "valid": not reasons,
        "failure_reasons": list(dict.fromkeys(reasons)),
        "total_contracts_expected": int(len(frame)),
        "total_contracts_received": int(len(frame)),
        "by_option_type": by_option_type,
        "underlying_stale_observation_count": int(
            underlying_stats["stale_count"]
        ),
        "stale_quote_observation_count": int(stale_rows.sum()),
        "legacy_any_timestamp_stale_observation_count": int(
            legacy_stale_rows.sum()
        ),
        "future_dated_observation_count": int(future_rows.sum()),
        "stale_trade_only_observation_count": int(
            (trade_stale & ~feed_stale & (not underlying_stale)).sum()
        ),
        "staleness_threshold_seconds": float(max_staleness.total_seconds()),
        "timezone_policy": (
            "Naive quote timestamps are localized to Asia/Kolkata; "
            "timezone-aware timestamps are converted to UTC for age checks."
        ),
        "freshness_fields": [
            "source_timestamp (option exchange feed)",
            "underlying_source_timestamp (underlying exchange feed)",
        ],
        "trade_timestamp_policy": (
            "Recorded and checked for future dates, but an old last-trade time "
            "does not make a fresh exchange-feed quote stale."
        ),
        "capture_started_at": started.isoformat(),
        "capture_completed_at": completed.isoformat(),
        "timestamps": {
            "option_feed": feed_stats,
            "option_trade": trade_stats,
            "underlying_feed": {
                **underlying_stats,
                "source_timestamp": (
                    underlying_times[0].isoformat()
                    if underlying_times.notna().all()
                    else None
                ),
                "retrieved_at": (
                    underlying_retrieved_at[0].isoformat()
                    if underlying_retrieved_at.notna().all()
                    else None
                ),
                "age_at_retrieval_seconds": (
                    float(underlying_age_at_retrieval.total_seconds())
                    if pd.notna(underlying_age_at_retrieval)
                    else None
                ),
            },
            "option_retrieval": {
                **retrieval_stats,
                "retrieval_min_utc": (
                    retrieval_times.min().isoformat()
                    if retrieval_times.notna().any()
                    else None
                ),
                "retrieval_max_utc": (
                    retrieval_times.max().isoformat()
                    if retrieval_times.notna().any()
                    else None
                ),
                "feed_after_retrieval_over_one_minute_count": int(
                    feed_after_retrieval.sum()
                ),
                "trade_after_retrieval_count": int(
                    trade_after_retrieval.sum()
                ),
                "retrieval_after_capture_count": int(
                    retrieval_after_capture.sum()
                ),
            },
        },
        "timestamp_parse_errors": parse_errors,
    }


def _persist_rows(
    path: Path,
    incoming: pd.DataFrame,
    keys: list[str],
    compare_columns: list[str],
) -> tuple[int, int]:
    if incoming.empty:
        return 0, 0
    data = incoming.copy()
    for column in data.columns:
        if pd.api.types.is_datetime64_any_dtype(data[column]):
            data[column] = data[column].map(
                lambda value: value.isoformat() if pd.notna(value) else None
            )
    if data[keys].isna().any().any() or data.duplicated(keys).any():
        raise DerivativesDataError("Incoming derivatives records have missing or duplicate keys.")
    existing = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame()
    overlap = 0
    if not existing.empty:
        if "data_available_at" in data.columns and "data_available_at" not in existing:
            if {
                "source_timestamp",
                "capture_completed_at",
                "snapshot_id",
            }.issubset(existing.columns):
                availability = _option_availability_floor(existing)
                existing["data_available_at"] = (
                    availability.dt.tz_convert(IST).map(lambda value: value.isoformat())
                )
            elif {"timestamp", "retrieved_at"}.issubset(existing.columns):
                market_times = pd.to_datetime(
                    existing["timestamp"], errors="coerce", utc=True
                )
                retrieved = pd.to_datetime(
                    existing["retrieved_at"], errors="coerce", utc=True
                )
                if market_times.isna().any() or retrieved.isna().any():
                    raise DerivativesDataError(
                        f"Existing derivatives file has invalid market/retrieval timestamps: {path.name}"
                    )
                availability = pd.concat(
                    [
                        retrieved.rename("retrieved_at"),
                        (market_times + FIVE_MINUTES).rename("candle_complete_at"),
                    ],
                    axis=1,
                ).max(axis=1)
                existing["data_available_at"] = (
                    availability.dt.tz_convert(IST).map(lambda value: value.isoformat())
                )
            elif "retrieved_at" in existing:
                retrieved = pd.to_datetime(
                    existing["retrieved_at"], errors="coerce", utc=True
                )
                if retrieved.isna().any():
                    raise DerivativesDataError(
                        f"Existing derivatives file has invalid retrieval timestamps: {path.name}"
                    )
                existing["data_available_at"] = existing["retrieved_at"]
            else:
                raise DerivativesDataError(
                    f"Existing derivatives file lacks retrieval timestamps: {path.name}"
                )
        for column in (
            "underlying_price",
            "underlying_source_timestamp",
            "underlying_retrieved_at",
            "change_in_open_interest",
            "oi_change_interval_minutes",
        ):
            if column in data.columns and column not in existing:
                existing[column] = ""
        missing_columns = set(data.columns).difference(existing.columns)
        if missing_columns:
            raise DerivativesDataError(
                f"Existing derivatives file has an incompatible schema: {sorted(missing_columns)}"
            )
        combined = pd.concat([existing, data], ignore_index=True, sort=False)
        for _, group in combined.groupby(keys, dropna=False, sort=False):
            if len(group) < 2:
                continue
            overlap += len(group) - 1
            reference = group.iloc[0]
            for _, candidate in group.iloc[1:].iterrows():
                for column in compare_columns:
                    first, second = reference[column], candidate[column]
                    first_missing = pd.isna(first) or first == ""
                    second_missing = pd.isna(second) or second == ""
                    if first_missing and second_missing:
                        continue
                    if first_missing != second_missing:
                        raise DerivativesDataError(
                            f"Conflicting duplicate derivative record in {path.name}."
                        )
                    try:
                        equal = math.isclose(float(first), float(second), rel_tol=1e-10, abs_tol=1e-10)
                    except (TypeError, ValueError):
                        equal = str(first) == str(second)
                    if not equal:
                        raise DerivativesDataError(
                            f"Conflicting duplicate derivative record in {path.name}."
                        )
        combined = combined.drop_duplicates(keys, keep="first")
    else:
        combined = data
    sort_columns = list(
        dict.fromkeys(
            column
            for column in ("timestamp", "capture_completed_at", *keys)
            if column in combined
        )
    )
    combined = combined.sort_values(sort_columns, kind="stable").reset_index(drop=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    combined.to_csv(temporary, index=False)
    backup_and_atomic_replace(path, temporary)
    return len(data), overlap


def _update_quality_report(section: str, values: dict[str, Any]) -> None:
    QUALITY_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {}
    if QUALITY_REPORT_PATH.exists():
        report = json.loads(QUALITY_REPORT_PATH.read_text(encoding="utf-8"))
    now = datetime.now(IST)
    if section == "source_quality_audit":
        values = {
            **values,
            "audit_scope": "point-in-time snapshot of derivative files at audit time",
            "audited_at": now.isoformat(),
        }
    elif "source_quality_audit" in report:
        audit = report["source_quality_audit"]
        audit.setdefault(
            "audit_scope",
            "point-in-time snapshot of derivative files at audit time",
        )
        audit.setdefault("audited_at", None)
        if audit["audited_at"] is None:
            audit.setdefault("audit_timestamp_status", "not recorded for this audit")
    report["timezone"] = "Asia/Kolkata"
    report["updated_at"] = now.isoformat()
    report[section] = values
    temporary = QUALITY_REPORT_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    backup_and_atomic_replace(QUALITY_REPORT_PATH, temporary)


def _write_csv_with_backup(path: Path, frame: pd.DataFrame) -> Path | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(temporary, index=False)
    return backup_and_atomic_replace(path, temporary)


def ensure_futures_availability_timestamps(
    path: Path,
) -> dict[str, Any]:
    """Migrate collected futures rows using their recorded retrieval timestamps."""
    if not path.exists():
        return {"status": "unavailable", "rows": 0}
    frame = pd.read_csv(path, dtype=str)
    if "timestamp" not in frame or "retrieved_at" not in frame:
        raise DerivativesDataError(
            f"Saved futures records lack market/retrieval timestamps: {path.name}"
        )
    market_times = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True)
    retrieved = pd.to_datetime(frame["retrieved_at"], errors="coerce", utc=True)
    if market_times.isna().any() or retrieved.isna().any():
        raise DerivativesDataError(
            f"Saved futures records have invalid market/retrieval timestamps: {path.name}"
        )
    floor = pd.concat(
        [
            retrieved.rename("retrieved_at"),
            (market_times + FIVE_MINUTES).rename("candle_complete_at"),
        ],
        axis=1,
    ).max(axis=1)
    if "data_available_at" in frame:
        raw_available = frame["data_available_at"]
        present = raw_available.notna() & raw_available.astype(str).str.strip().ne("")
        available = pd.to_datetime(
            raw_available.where(present), errors="coerce", utc=True
        )
        if (present & available.isna()).any():
            raise DerivativesDataError(
                f"Saved futures records have invalid availability timestamps: {path.name}"
            )
        available = available.where(available.notna(), floor)
    else:
        available = floor
    available = pd.concat(
        [available.rename("saved"), floor.rename("required")], axis=1
    ).max(axis=1)
    changed = (
        "data_available_at" not in frame
        or available.isna().any()
        or (
            pd.to_datetime(frame.get("data_available_at", floor), errors="coerce", utc=True)
            != available
        ).any()
    )
    if not changed:
        return {"status": "already_present", "rows": len(frame)}
    frame["data_available_at"] = available.dt.tz_convert(IST).map(
        lambda value: value.isoformat()
    )
    backup = _write_csv_with_backup(path, frame)
    return {
        "status": "migrated",
        "rows": len(frame),
        "backup_path": str(backup) if backup else None,
    }


def ensure_options_availability_timestamp(
    path: Path = OPTIONS_SNAPSHOT_PATH,
) -> dict[str, Any]:
    """Persist availability and explicitly unknown fields for older snapshots."""
    if not path.exists():
        return {"status": "unavailable", "rows": 0}
    frame = pd.read_csv(path, dtype=str)
    required = {"snapshot_id", "symbol_token", "source_timestamp", "capture_completed_at"}
    missing = required.difference(frame.columns)
    if missing:
        raise DerivativesDataError(
            f"Saved option snapshots lack required fields: {sorted(missing)}"
        )
    if frame.duplicated(["snapshot_id", "symbol_token"]).any():
        raise DerivativesDataError("Saved option snapshots contain duplicate contract records.")
    availability_floor = _option_availability_floor(frame)
    if "data_available_at" in frame:
        raw_available = frame["data_available_at"]
        present = raw_available.notna() & raw_available.astype(str).str.strip().ne("")
        existing_available = pd.to_datetime(
            raw_available.where(present), errors="coerce", utc=True
        )
        if (present & existing_available.isna()).any():
            raise DerivativesDataError(
                "Saved option snapshots contain invalid availability timestamps."
            )
        existing_available = existing_available.where(
            existing_available.notna(), availability_floor
        )
    else:
        existing_available = availability_floor
    available = pd.concat(
        [
            existing_available.rename("saved"),
            availability_floor.rename("required"),
        ],
        axis=1,
    ).max(axis=1)
    available = available.groupby(frame["snapshot_id"], sort=False).transform("max")
    changed = (
        "data_available_at" not in frame
        or existing_available.isna().any()
        or (existing_available != available).any()
    )
    if changed:
        frame["data_available_at"] = available.dt.tz_convert(IST).map(
            lambda value: value.isoformat()
        )
    for column in (
        "underlying_price",
        "underlying_source_timestamp",
        "underlying_retrieved_at",
        "change_in_open_interest",
        "oi_change_interval_minutes",
    ):
        if column not in frame:
            frame[column] = ""
            changed = True
    if not changed:
        return {
            "status": "already_present",
            "rows": len(frame),
            "snapshot_count": int(frame["snapshot_id"].nunique()),
        }
    backup_path = _write_csv_with_backup(path, frame)
    return {
        "status": "migrated",
        "rows": len(frame),
        "snapshot_count": int(frame["snapshot_id"].nunique()),
        "backup_path": str(backup_path) if backup_path else None,
    }


def ensure_derivatives_storage_schema() -> dict[str, Any]:
    return {
        "futures_prices": ensure_futures_availability_timestamps(FUTURES_PRICE_PATH),
        "futures_open_interest": ensure_futures_availability_timestamps(FUTURES_OI_PATH),
        "options": ensure_options_availability_timestamp(OPTIONS_SNAPSHOT_PATH),
    }


class DerivativesDataCollector:
    def __init__(
        self,
        client: AngelClient,
        master: InstrumentMaster | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        self.client = client
        self.master = master or InstrumentMaster()
        self._calendar = calendar
        self.options_failure_stage: str | None = None
        self.options_failure_diagnostics: dict[str, Any] | None = None

    def _calendar_metadata(self) -> dict[str, Any]:
        """Identity of the trading calendar recorded with every quality report."""
        if self._calendar is None:
            self._calendar = resolve_calendar()
        return self._calendar.metadata()

    def fetch_futures(
        self,
        start_date: date,
        end_date: date,
        expiry: date | None = None,
        refresh_master: bool = False,
        prospective: bool = False,
    ) -> dict[str, Any]:
        if self._calendar is None:
            self._calendar = resolve_calendar()
        validate_futures_collection(
            self._calendar, start_date, end_date, datetime.now(IST), prospective
        )
        ensure_futures_availability_timestamps(FUTURES_PRICE_PATH)
        ensure_futures_availability_timestamps(FUTURES_OI_PATH)
        contract = self.master.resolve_nifty_future(expiry, refresh=refresh_master)
        price_from: time | None = None
        oi_from: time | None = None
        request_mode = "full_session"
        planned_at = datetime.now(IST)
        if (
            prospective
            and settings.incremental_collection_enabled
            and start_date == end_date == planned_at.date()
        ):
            price_cp = persisted_checkpoint(
                FUTURES_PRICE_PATH, start_date, "contract_token", contract["token"]
            )
            oi_cp = persisted_checkpoint(
                FUTURES_OI_PATH, start_date, "contract_token", contract["token"]
            )
            if checkpoint_is_current(price_cp, planned_at) and checkpoint_is_current(
                oi_cp, planned_at
            ):
                quality = {
                    "status": "completed",
                    "request_mode": "skipped_checkpoint_current",
                    "contract_symbol": contract["symbol"],
                    "contract_token": contract["token"],
                    "contract_expiry": contract["expiry"],
                    "price_checkpoint": price_cp.isoformat(),
                    "oi_checkpoint": oi_cp.isoformat(),
                    "price_rows_received": 0,
                    "price_rows_saved": 0,
                    "oi_rows_received": 0,
                    "oi_rows_saved": 0,
                    "api_requests_made": 0,
                    "prospective_freshness_enforced": prospective,
                }
                quality.update(self._calendar_metadata())
                _update_quality_report("futures", quality)
                return quality
            price_from = incremental_from_time(price_cp)
            if price_cp is not None:
                oi_start = min(price_cp, oi_cp) if oi_cp is not None else price_cp
                oi_from = incremental_from_time(oi_start)
                request_mode = "incremental"
        fetch_kwargs: dict[str, Any] = {"exchange": "NFO"}
        if price_from is not None:
            fetch_kwargs["from_time"] = price_from
        candles = HistoricalDataFetcher(self.client).fetch(
            contract["token"],
            start_date,
            end_date,
            **fetch_kwargs,
        )
        if candles.empty:
            raise DerivativesDataError("Angel One returned no NIFTY futures candles.")
        received_candle_count = len(candles)
        retrieved_at = pd.Timestamp(datetime.now(IST))
        candle_times = pd.to_datetime(candles["timestamp"], errors="raise", utc=True).dt.tz_convert(IST)
        if (candle_times > retrieved_at + pd.Timedelta(seconds=30)).any():
            raise DerivativesDataError("Angel One returned a future-dated NIFTY futures candle.")
        complete = candle_times + FIVE_MINUTES <= retrieved_at
        incomplete_candles = int((~complete).sum())
        candles = candles.loc[complete].copy()
        candles["timestamp"] = candle_times.loc[complete]
        if candles.empty:
            raise DerivativesDataError("No completed NIFTY futures candles were returned.")
        if prospective:
            latest_close = candles["timestamp"].max() + FIVE_MINUTES
            if retrieved_at - latest_close > MAX_STALENESS:
                raise DerivativesDataError(
                    "Latest completed NIFTY futures candle exceeds the configured staleness limit."
                )
        if candles["timestamp"].duplicated().any() or not candles["timestamp"].is_monotonic_increasing:
            raise DerivativesDataError("NIFTY futures candles are duplicated or out of order.")
        ohlc = candles[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
        if not pd.notna(ohlc).all() or not pd.Series(ohlc.ravel()).map(math.isfinite).all():
            raise DerivativesDataError("NIFTY futures OHLCV contains missing or non-finite values.")
        invalid = (
            (candles["high"] < candles[["open", "close", "low"]].max(axis=1))
            | (candles["low"] > candles[["open", "close", "high"]].min(axis=1))
            | (candles["volume"] < 0)
        )
        if invalid.any():
            raise DerivativesDataError("NIFTY futures contain invalid OHLC relationships or volume.")

        retrieved_at_text = retrieved_at.isoformat()
        price_rows = candles.copy()
        price_rows["contract_token"] = contract["token"]
        price_rows["contract_symbol"] = contract["symbol"]
        price_rows["expiry"] = contract["expiry"]
        price_rows["retrieved_at"] = retrieved_at_text
        price_rows["data_available_at"] = retrieved_at_text
        price_inserted, price_overlaps = _persist_rows(
            FUTURES_PRICE_PATH,
            price_rows,
            ["timestamp", "contract_token"],
            ["open", "high", "low", "close", "volume", "contract_symbol", "expiry"],
        )

        oi_rows = self._fetch_open_interest(
            contract,
            start_date,
            end_date,
            from_time=oi_from,
        )
        if not oi_rows.empty:
            oi_times = pd.to_datetime(oi_rows["timestamp"], errors="raise", utc=True).dt.tz_convert(IST)
            if (oi_times > retrieved_at + pd.Timedelta(seconds=30)).any():
                raise DerivativesDataError("Angel One returned future-dated futures open interest.")
            oi_rows = oi_rows.loc[oi_times + FIVE_MINUTES <= retrieved_at].copy()
            oi_rows["timestamp"] = oi_times.loc[oi_rows.index]
        oi_inserted = oi_overlaps = 0
        if not oi_rows.empty:
            oi_inserted, oi_overlaps = _persist_rows(
                FUTURES_OI_PATH,
                oi_rows,
                ["timestamp", "contract_token"],
                ["open_interest", "contract_symbol", "expiry"],
            )
        price_intraday_missing_intervals = self._missing_intraday_intervals(candles)
        price_outside_regular_session_rows = int(
            (
                (candles["timestamp"].dt.time < time(9, 15))
                | (candles["timestamp"].dt.time > time(15, 30))
            ).sum()
        )
        oi_missing_timestamps = (
            int(len(candles) - candles["timestamp"].isin(oi_rows["timestamp"]).sum())
            if not oi_rows.empty
            else len(candles)
        )
        quality = {
            "status": (
                "partial"
                if (
                    price_intraday_missing_intervals > 0
                    or price_outside_regular_session_rows > 0
                    or oi_missing_timestamps > 0
                )
                else "completed"
            ),
            "contract_symbol": contract["symbol"],
            "contract_token": contract["token"],
            "contract_expiry": contract["expiry"],
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "request_mode": request_mode,
            "price_request_from_time": (price_from or time(9, 15)).strftime("%H:%M"),
            "oi_request_from_time": (oi_from or time(9, 15)).strftime("%H:%M"),
            "api_requests_made": 2,
            "price_rows_received": received_candle_count,
            "price_rows_saved": price_inserted,
            "price_overlaps": price_overlaps,
            "incomplete_candles_rejected": incomplete_candles,
            "price_actual_start": candles["timestamp"].min().isoformat(),
            "price_actual_end": candles["timestamp"].max().isoformat(),
            "price_session_rows": {
                str(day): {
                    "count": int(len(group)),
                    "first_timestamp": group["timestamp"].min().isoformat(),
                    "last_timestamp": group["timestamp"].max().isoformat(),
                }
                for day, group in candles.groupby(candles["timestamp"].dt.date)
            },
            "price_duplicate_timestamps": 0,
            "price_missing_ohlcv_values": 0,
            "price_invalid_ohlc_rows": 0,
            "price_intraday_missing_intervals": price_intraday_missing_intervals,
            "price_outside_regular_session_rows": price_outside_regular_session_rows,
            "price_zero_volume_rows": int(candles["volume"].eq(0).sum()),
            "oi_rows_received": len(oi_rows),
            "oi_rows_saved": oi_inserted,
            "oi_overlaps": oi_overlaps,
            "oi_missing_timestamps": oi_missing_timestamps,
            "retrieved_at": retrieved_at_text,
            "data_available_at": retrieved_at_text,
            "prospective_freshness_enforced": prospective,
            "historical_contract_note": (
                "This is one explicitly resolved contract, not a continuous or rolled futures series."
            ),
        }
        quality.update(self._calendar_metadata())
        _update_quality_report("futures", quality)
        return quality

    @staticmethod
    def _missing_intraday_intervals(candles: pd.DataFrame) -> int:
        missing = 0
        by_session = candles.groupby(candles["timestamp"].dt.date)
        for _, session in by_session:
            differences = session["timestamp"].diff().dropna()
            missing += int(
                (differences.div(FIVE_MINUTES).floordiv(1).sub(1).clip(lower=0)).sum()
            )
        return missing

    def _fetch_open_interest(
        self,
        contract: dict[str, str],
        start_date: date,
        end_date: date,
        from_time: time | None = None,
    ) -> pd.DataFrame:
        if from_time is not None and start_date != end_date:
            raise ValueError("from_time is only valid for a single-day request.")
        windows = HistoricalDataFetcher._date_windows(start_date, end_date, 7)
        records: list[dict[str, Any]] = []
        for window_start, window_end in windows:
            params = {
                "exchange": "NFO",
                "symboltoken": contract["token"],
                "interval": "FIVE_MINUTE",
                "fromdate": datetime.combine(
                    window_start, from_time or time(9, 15), tzinfo=IST
                ).strftime("%Y-%m-%d %H:%M"),
                "todate": datetime.combine(
                    window_end, time(15, 30), tzinfo=IST
                ).strftime("%Y-%m-%d %H:%M"),
            }
            response = self.client.request(self.client.client.getOIData, params)
            data = response.get("data") if isinstance(response, dict) else None
            if not isinstance(data, list):
                raise DerivativesDataError(
                    f"Historical OI response is malformed for {window_start} through {window_end}."
                )
            retrieved_at = datetime.now(IST).isoformat()
            for row in data:
                if not isinstance(row, dict) or "time" not in row or "oi" not in row:
                    raise DerivativesDataError("Historical OI response contains a malformed record.")
                oi = pd.to_numeric(row["oi"], errors="coerce")
                if pd.isna(oi) or not math.isfinite(float(oi)) or float(oi) < 0:
                    raise DerivativesDataError("Historical OI response contains invalid open interest.")
                records.append(
                    {
                        "timestamp": _ist_timestamp(row["time"]),
                        "open_interest": float(oi),
                        "contract_token": contract["token"],
                        "contract_symbol": contract["symbol"],
                        "expiry": contract["expiry"],
                        "retrieved_at": retrieved_at,
                        "data_available_at": retrieved_at,
                    }
                )
        if not records:
            logger.warning("No historical OI records were returned for the selected NIFTY future.")
            return pd.DataFrame(
                columns=[
                    "timestamp",
                    "open_interest",
                    "contract_token",
                    "contract_symbol",
                    "expiry",
                    "retrieved_at",
                    "data_available_at",
                ]
            )
        frame = pd.DataFrame(records).sort_values("timestamp", kind="stable")
        if frame["timestamp"].duplicated().any():
            raise DerivativesDataError("Historical OI response contains duplicate timestamps.")
        return frame

    def snapshot_options(
        self,
        expiry: date | None = None,
        refresh_master: bool = False,
    ) -> dict[str, Any]:
        if self._calendar is None:
            self._calendar = resolve_calendar()
        self.options_failure_stage = "validate_calendar"
        validate_prospective_session(self._calendar, datetime.now(IST).date())
        self.options_failure_diagnostics = None
        self.options_failure_stage = "validate_saved_snapshot_storage"
        ensure_options_availability_timestamp(OPTIONS_SNAPSHOT_PATH)
        self.options_failure_stage = "resolve_option_contracts"
        contracts = self.master.resolve_nifty_options(expiry, refresh=refresh_master)
        snapshot_id = str(uuid.uuid4())
        capture_started_at = datetime.now(IST)
        self.options_failure_stage = "fetch_underlying_quote"
        underlying = self._fetch_underlying_quote(
            expected_contract_count=len(contracts)
        )
        records: list[dict[str, Any]] = []
        missing_tokens: list[str] = []
        timestamp_parse_errors: list[dict[str, str]] = []
        for start in range(0, len(contracts), MARKET_QUOTE_MAX_TOKENS):
            batch = contracts[start : start + MARKET_QUOTE_MAX_TOKENS]
            tokens = [str(contract["token"]) for contract in batch]
            self.options_failure_stage = "request_option_quote_batch"
            response = self.client.request(
                self.client.client.getMarketData,
                "FULL",
                {"NFO": tokens},
            )
            self.options_failure_stage = "validate_option_quote_batch"
            payload = response.get("data") if isinstance(response, dict) else None
            if not isinstance(payload, dict) or not isinstance(payload.get("fetched"), list):
                raise DerivativesDataError("FULL market quote response has an unsupported shape.")
            fetched = payload["fetched"]
            unfetched = payload.get("unfetched", [])
            if unfetched:
                missing_tokens.extend(
                    str(item.get("symbolToken", "unknown"))
                    if isinstance(item, dict)
                    else str(item)
                    for item in unfetched
                )
            by_token = {
                str(item.get("symbolToken")): item
                for item in fetched
                if isinstance(item, dict)
            }
            if len(by_token) != len(fetched):
                raise DerivativesDataError(
                    "FULL market quote response contains malformed or duplicate contract records."
                )
            if set(by_token).difference(tokens):
                raise DerivativesDataError(
                    "FULL market quote response contains a token outside the requested batch."
                )
            retrieved_at = datetime.now(IST)
            for contract in batch:
                token = str(contract["token"])
                quote = by_token.get(token)
                if quote is None:
                    missing_tokens.append(token)
                    continue
                if "opnInterest" not in quote or "tradeVolume" not in quote:
                    raise DerivativesDataError("FULL market quote lacks OI or traded-volume fields.")
                open_interest = pd.to_numeric(quote["opnInterest"], errors="coerce")
                trade_volume = pd.to_numeric(quote["tradeVolume"], errors="coerce")
                if (
                    pd.isna(open_interest)
                    or pd.isna(trade_volume)
                    or not math.isfinite(float(open_interest))
                    or not math.isfinite(float(trade_volume))
                    or float(open_interest) < 0
                    or float(trade_volume) < 0
                ):
                    raise DerivativesDataError("FULL market quote contains invalid OI or volume.")
                try:
                    feed_time = _parse_quote_timestamp(quote.get("exchFeedTime"))
                except DerivativesDataError as exc:
                    feed_time = pd.NaT
                    timestamp_parse_errors.append(
                        {
                            "field": "exchFeedTime",
                            "option_type": str(contract["option_type"]),
                            "reason": str(exc),
                        }
                    )
                trade_time = _parse_quote_timestamp(
                    quote.get("exchTradeTime"),
                    "exchTradeTime",
                    allow_missing=True,
                )
                records.append(
                    {
                        "snapshot_id": snapshot_id,
                        "symbol_token": token,
                        "symbol": str(contract["symbol"]),
                        "expiry": str(contract["expiry"]),
                        "strike": float(contract["strike"]),
                        "option_type": str(contract["option_type"]),
                        "expected_contract_count": len(contracts),
                        "source_timestamp": feed_time,
                        "source_trade_timestamp": trade_time,
                        "retrieved_at": retrieved_at,
                        "open_interest": float(open_interest),
                        "trade_volume": float(trade_volume),
                        "last_price": pd.to_numeric(quote.get("ltp"), errors="coerce"),
                        "underlying_price": underlying["price"],
                        "underlying_source_timestamp": underlying["source_timestamp"],
                        "underlying_retrieved_at": underlying["retrieved_at"],
                    }
                )
        self.options_failure_stage = "validate_snapshot_completeness"
        if missing_tokens or len(records) != len(contracts):
            raise DerivativesDataError(
                "Options snapshot is incomplete; no partial-chain snapshot was saved "
                f"({len(set(missing_tokens))} unavailable token(s))."
            )
        capture_completed_at = datetime.now(IST)
        frame = pd.DataFrame(records)
        self.options_failure_stage = "validate_snapshot_timestamps"
        timestamp_diagnostics = validate_snapshot_timestamps(
            frame,
            underlying,
            capture_started_at,
            capture_completed_at,
            max_staleness=MAX_STALENESS,
            timestamp_parse_errors=timestamp_parse_errors,
        )
        self.options_failure_diagnostics = timestamp_diagnostics
        if not timestamp_diagnostics["valid"]:
            raise DerivativesDataError(
                "Options snapshot timestamp validation failed: "
                + "; ".join(timestamp_diagnostics["failure_reasons"])
                + (
                    f" (stale feed/underlying observations="
                    f"{timestamp_diagnostics['stale_quote_observation_count']}; "
                    f"CE={timestamp_diagnostics['by_option_type']['CE']['stale_quote_observation_count']}; "
                    f"PE={timestamp_diagnostics['by_option_type']['PE']['stale_quote_observation_count']}; "
                    f"threshold={timestamp_diagnostics['staleness_threshold_seconds']}s)."
                )
            )
        frame["capture_completed_at"] = capture_completed_at
        frame["data_available_at"] = capture_completed_at
        frame["change_in_open_interest"] = np.nan
        frame["oi_change_interval_minutes"] = np.nan
        self.options_failure_stage = "calculate_open_interest_changes"
        previous_interval_minutes = self._add_previous_snapshot_oi_changes(
            frame,
            contracts[0]["expiry"],
            pd.Timestamp(capture_completed_at),
        )
        self.options_failure_stage = "persist_snapshot"
        inserted, overlaps = _persist_rows(
            OPTIONS_SNAPSHOT_PATH,
            frame,
            ["snapshot_id", "symbol_token"],
            [
                "symbol",
                "expiry",
                "strike",
                "option_type",
                "source_timestamp",
                "open_interest",
                "trade_volume",
                "last_price",
                "underlying_price",
                "underlying_source_timestamp",
                "change_in_open_interest",
            ],
        )
        ages = capture_completed_at - pd.to_datetime(frame["source_timestamp"])
        quality = {
            "snapshot_id": snapshot_id,
            "expiry": contracts[0]["expiry"],
            "contract_count_expected": len(contracts),
            "contract_count_saved": inserted,
            "overlaps": overlaps,
            "capture_started_at": capture_started_at.isoformat(),
            "capture_completed_at": capture_completed_at.isoformat(),
            "conservative_data_available_at": capture_completed_at.isoformat(),
            "source_timestamp_min": frame["source_timestamp"].min().isoformat(),
            "source_timestamp_max": frame["source_timestamp"].max().isoformat(),
            "source_age_min_seconds": float(ages.min().total_seconds()),
            "source_age_max_seconds": float(ages.max().total_seconds()),
            "quotes_older_than_staleness_limit": int(ages.gt(MAX_STALENESS).sum()),
            "staleness_limit_minutes": MAX_STALENESS.total_seconds() / 60,
            "future_source_timestamp_count": timestamp_diagnostics[
                "future_dated_observation_count"
            ],
            "underlying_symbol": underlying["symbol"],
            "underlying_price": underlying["price"],
            "underlying_source_timestamp": underlying["source_timestamp"].isoformat(),
            "underlying_retrieved_at": underlying["retrieved_at"].isoformat(),
            "change_in_open_interest_values": int(frame["change_in_open_interest"].notna().sum()),
            "oi_change_interval_minutes": previous_interval_minutes,
            "feed_time_after_request_count": int(
                (frame["source_timestamp"] > frame["retrieved_at"]).sum()
            ),
            "availability_deferred_for_feed_timestamp_count": int(
                (frame["source_timestamp"] > frame["retrieved_at"]).sum()
            ),
            "missing_token_count": 0,
            "market_data_mode": "FULL",
            "options_quote_requests_used": (len(contracts) + MARKET_QUOTE_MAX_TOKENS - 1)
            // MARKET_QUOTE_MAX_TOKENS,
            "underlying_quote_requests_used": 1,
            "requests_used": (
                (len(contracts) + MARKET_QUOTE_MAX_TOKENS - 1)
                // MARKET_QUOTE_MAX_TOKENS
            )
            + 1,
            "retrieved_at": capture_completed_at.isoformat(),
            "historical_options_chain_available": False,
            "timestamp_diagnostics": timestamp_diagnostics,
        }
        self.options_failure_stage = "write_options_quality_report"
        quality.update(self._calendar_metadata())
        _update_quality_report("options_snapshot", quality)
        self.options_failure_stage = "completed"
        return quality

    def _fetch_underlying_quote(
        self, expected_contract_count: int | None = None
    ) -> dict[str, Any]:
        instrument = self.master.resolve_nifty_index()
        response = self.client.request(
            self.client.client.getMarketData,
            "FULL",
            {instrument["exchange"]: [instrument["token"]]},
        )
        payload = response.get("data") if isinstance(response, dict) else None
        if not isinstance(payload, dict) or not isinstance(payload.get("fetched"), list):
            raise DerivativesDataError("NIFTY underlying LTP response has an unsupported shape.")
        quotes = [
            item
            for item in payload["fetched"]
            if isinstance(item, dict)
            and str(item.get("symbolToken")) == str(instrument["token"])
        ]
        if len(quotes) != 1:
            raise DerivativesDataError("NIFTY underlying LTP response is missing or duplicated.")
        quote = quotes[0]
        price = pd.to_numeric(quote.get("ltp"), errors="coerce")
        if pd.isna(price) or not math.isfinite(float(price)) or float(price) <= 0:
            raise DerivativesDataError("NIFTY underlying LTP response has an invalid price.")
        retrieved_at = datetime.now(IST)
        try:
            source_timestamp = _parse_quote_timestamp(quote.get("exchFeedTime"))
        except DerivativesDataError as exc:
            self.options_failure_diagnostics = {
                "valid": False,
                "failure_reasons": [str(exc)],
                "total_contracts_expected": expected_contract_count,
                "total_contracts_received": 0,
                "by_option_type": {
                    "CE": {"contracts_received": 0},
                    "PE": {"contracts_received": 0},
                },
                "staleness_threshold_seconds": float(MAX_STALENESS.total_seconds()),
                "timestamps": {
                    "underlying_feed": {
                        "source_timestamp": None,
                        "retrieved_at": retrieved_at.isoformat(),
                        "age_at_retrieval_seconds": None,
                        "missing_or_invalid_count": 1,
                    }
                },
            }
            raise
        feed_lead = (source_timestamp - retrieved_at).total_seconds()
        if feed_lead > FEED_TIMESTAMP_RESOLUTION.total_seconds():
            age_seconds = (retrieved_at - source_timestamp).total_seconds()
            self.options_failure_diagnostics = {
                "valid": False,
                "failure_reasons": ["future-dated underlying exchange-feed timestamp"],
                "total_contracts_expected": expected_contract_count,
                "total_contracts_received": 0,
                "by_option_type": {
                    "CE": {"contracts_received": 0},
                    "PE": {"contracts_received": 0},
                },
                "staleness_threshold_seconds": float(MAX_STALENESS.total_seconds()),
                "timestamps": {
                    "underlying_feed": {
                        "source_timestamp": source_timestamp.isoformat(),
                        "retrieved_at": retrieved_at.isoformat(),
                        "age_at_retrieval_seconds": age_seconds,
                        "future_count": 1,
                    }
                },
            }
            raise DerivativesDataError("NIFTY underlying LTP timestamp is future-dated.")
        age_seconds = (retrieved_at - source_timestamp).total_seconds()
        if age_seconds > MAX_STALENESS.total_seconds():
            self.options_failure_diagnostics = {
                "valid": False,
                "failure_reasons": ["stale underlying exchange-feed timestamp"],
                "total_contracts_expected": expected_contract_count,
                "total_contracts_received": 0,
                "by_option_type": {
                    "CE": {"contracts_received": 0},
                    "PE": {"contracts_received": 0},
                },
                "staleness_threshold_seconds": float(MAX_STALENESS.total_seconds()),
                "timestamps": {
                    "underlying_feed": {
                        "source_timestamp": source_timestamp.isoformat(),
                        "retrieved_at": retrieved_at.isoformat(),
                        "age_at_retrieval_seconds": age_seconds,
                        "stale_count": 1,
                    }
                },
            }
            raise DerivativesDataError("NIFTY underlying LTP quote is stale.")
        return {
            "symbol": instrument["symbol"],
            "price": float(price),
            "source_timestamp": source_timestamp,
            "retrieved_at": retrieved_at,
        }

    @staticmethod
    def _add_previous_snapshot_oi_changes(
        frame: pd.DataFrame,
        expiry: str,
        current_available_at: pd.Timestamp,
    ) -> float | None:
        if not OPTIONS_SNAPSHOT_PATH.exists():
            return None
        previous = pd.read_csv(OPTIONS_SNAPSHOT_PATH)
        if previous.empty:
            return None
        required = {
            "snapshot_id",
            "symbol_token",
            "expiry",
            "expected_contract_count",
            "open_interest",
            "data_available_at",
        }
        if required.difference(previous.columns):
            return None
        candidates: list[tuple[pd.Timestamp, pd.DataFrame]] = []
        for _, group in previous.groupby("snapshot_id", sort=False):
            counts = pd.to_numeric(group["expected_contract_count"], errors="coerce")
            available = pd.to_datetime(group["data_available_at"], errors="coerce", utc=True)
            if (
                counts.isna().any()
                or counts.nunique() != 1
                or len(group) != int(counts.iloc[0])
                or available.isna().any()
                or available.nunique() != 1
                or group["expiry"].astype(str).nunique() != 1
                or group["expiry"].astype(str).iloc[0] != str(expiry)
            ):
                continue
            available_at = available.iloc[0].tz_convert(IST)
            if available_at < current_available_at:
                candidates.append((available_at, group))
        if not candidates:
            return None
        previous_at, previous_group = max(candidates, key=lambda item: item[0])
        old_oi = pd.to_numeric(previous_group["open_interest"], errors="coerce")
        current_tokens = set(frame["symbol_token"].astype(str))
        old_tokens = set(previous_group["symbol_token"].astype(str))
        if old_oi.isna().any() or old_tokens != current_tokens:
            return None
        old_by_token = dict(
            zip(previous_group["symbol_token"].astype(str), old_oi, strict=True)
        )
        current_oi = pd.to_numeric(frame["open_interest"], errors="coerce")
        frame["change_in_open_interest"] = [
            float(value) - float(old_by_token[token])
            for token, value in zip(frame["symbol_token"].astype(str), current_oi, strict=True)
        ]
        interval = (current_available_at - previous_at).total_seconds() / 60.0
        frame["oi_change_interval_minutes"] = interval
        return interval
