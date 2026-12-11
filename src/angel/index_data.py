"""Prospective NIFTY index candle collection with explicit availability times."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
import math
import os
from pathlib import Path
from typing import Any, Callable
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
from src.utils.trading_calendar import (
    COLLECT_OK,
    SessionSpec,
    TradingCalendar,
    resolve_calendar,
)

IST = ZoneInfo("Asia/Kolkata")
FIVE_MINUTES = pd.Timedelta(minutes=5)
PROSPECTIVE_INDEX_PATH = (
    settings.raw_dir / "index" / "nifty_5min_prospective.csv"
)
INDEX_QUALITY_PATH = settings.reports_dir / "nifty_index_collection_quality.json"
INDEX_COLUMNS = (
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "retrieved_at",
    "data_available_at",
)
OHLCV_COLUMNS = ("open", "high", "low", "close", "volume")
Clock = Callable[[], datetime]
logger = get_logger(__name__)


class ProspectiveIndexDataError(RuntimeError):
    """Raised when prospective index candles fail validation or persistence."""


def _collection_failure_result(
    exc: Exception,
    failure_stage: str,
    recorded_at: pd.Timestamp,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "failed",
        "failure_stage": failure_stage,
        "error_type": type(exc).__name__,
        "recorded_at": recorded_at.isoformat(),
    }
    api_diagnostic = getattr(exc, "diagnostic", None)
    if isinstance(api_diagnostic, dict):
        result["api_diagnostic"] = api_diagnostic
    return result


def _aware_ist(value: Any, field: str) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp) or timestamp.tzinfo is None:
        raise ProspectiveIndexDataError(
            f"{field} must be a valid timezone-aware timestamp."
        )
    return timestamp.tz_convert(IST)


def _validated_ohlcv(values: pd.DataFrame, description: str) -> pd.DataFrame:
    numeric = values.loc[:, list(OHLCV_COLUMNS)].apply(
        pd.to_numeric, errors="coerce"
    )
    array = numeric.to_numpy(dtype=float)
    if (
        numeric.isna().any().any()
        or not np.isfinite(array).all()
        or (numeric.loc[:, ["open", "high", "low", "close"]] <= 0).any().any()
        or (numeric["volume"] < 0).any()
        or (numeric["low"] > numeric["high"]).any()
        or (numeric["high"] < numeric[["open", "close"]].max(axis=1)).any()
        or (numeric["low"] > numeric[["open", "close"]].min(axis=1)).any()
    ):
        raise ProspectiveIndexDataError(
            f"{description} contain missing, non-finite, or invalid OHLCV values."
        )
    return numeric


def load_prospective_index_candles(
    path: Path = PROSPECTIVE_INDEX_PATH,
) -> pd.DataFrame:
    """Read prospective candles without mixing in historical rows of unknown availability."""
    if not path.exists():
        raise FileNotFoundError(f"Prospective index candle file not found: {path}")
    frame = pd.read_csv(path, dtype=str)
    missing = set(INDEX_COLUMNS).difference(frame.columns)
    if missing:
        raise ProspectiveIndexDataError(
            f"Prospective index file lacks columns: {sorted(missing)}"
        )
    for column in ("timestamp", "retrieved_at", "data_available_at"):
        frame[column] = pd.DatetimeIndex(
            [_aware_ist(value, column) for value in frame[column]]
        )
    numeric = _validated_ohlcv(frame, "Prospective index file")
    for column in OHLCV_COLUMNS:
        frame[column] = numeric[column]
    if frame["timestamp"].duplicated().any():
        raise ProspectiveIndexDataError(
            "Prospective index file contains duplicate timestamps."
        )
    if not frame["timestamp"].is_monotonic_increasing:
        raise ProspectiveIndexDataError(
            "Prospective index timestamps are not chronological."
        )
    timestamps = frame["timestamp"]
    if (
        (frame["data_available_at"] < timestamps + FIVE_MINUTES).any()
        or (frame["data_available_at"] < frame["retrieved_at"]).any()
    ):
        raise ProspectiveIndexDataError(
            "Prospective index availability precedes candle completion or retrieval."
        )
    return frame.loc[:, list(INDEX_COLUMNS)]


class ProspectiveIndexCandleCollector:
    def __init__(
        self,
        client: AngelClient,
        master: InstrumentMaster | None = None,
        fetcher: HistoricalDataFetcher | None = None,
        storage_path: Path = PROSPECTIVE_INDEX_PATH,
        quality_path: Path = INDEX_QUALITY_PATH,
        clock: Clock | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        self.client = client
        self.master = master or InstrumentMaster()
        self.fetcher = fetcher or HistoricalDataFetcher(client)
        self.storage_path = storage_path
        self.quality_path = quality_path
        self.clock = clock or (lambda: datetime.now(IST))
        self.calendar = resolve_calendar(calendar)
        self.failure_stage = "not_started"

    def collect(self) -> dict[str, Any]:
        try:
            result = self._collect()
            result.update(self.calendar.metadata())
            return result
        except Exception as exc:
            failed_at = _aware_ist(self.clock(), "failure timestamp")
            api_diagnostic = getattr(exc, "diagnostic", None)
            result = _collection_failure_result(
                exc,
                self.failure_stage,
                failed_at,
            )
            self._write_quality(result)
            logger.error(
                "Prospective NIFTY index collection failure %s",
                json.dumps(
                    {
                        "event": "prospective_index_collection_failure",
                        "failure_stage": self.failure_stage,
                        "exception_type": type(exc).__name__,
                        "api_diagnostic": api_diagnostic,
                    },
                    sort_keys=True,
                ),
            )
            raise

    def _collect(self) -> dict[str, Any]:
        self.failure_stage = "validate_collection_time"
        requested_at = _aware_ist(self.clock(), "collection timestamp")
        status, session_spec, reason = self.calendar.collection_status(requested_at.date())
        if status != COLLECT_OK:
            raise ProspectiveIndexDataError(
                "Prospective index candles may only be collected during market hours: "
                f"{requested_at.date()} is not a collectable session ({status}: {reason})."
            )
        latest_collection_time = (
            datetime.combine(requested_at.date(), session_spec.close_time, tzinfo=IST)
            + timedelta(seconds=settings.derivatives_collection_delay_seconds)
        ).time()
        if (
            requested_at.time() < session_spec.open_time
            or requested_at.time() > latest_collection_time
        ):
            raise ProspectiveIndexDataError(
                "Prospective index candles may only be collected during market hours."
            )
        self.failure_stage = "resolve_index_instrument"
        instrument = self.master.resolve_nifty_index()
        self.failure_stage = "plan_index_request"
        checkpoint = (
            persisted_checkpoint(self.storage_path, requested_at.date())
            if settings.incremental_collection_enabled
            else None
        )
        if checkpoint_is_current(checkpoint, requested_at.to_pydatetime()):
            result = {
                "status": "completed",
                "trading_date": requested_at.date().isoformat(),
                "request_mode": "skipped_checkpoint_current",
                "checkpoint_timestamp": checkpoint.isoformat(),
                "received_candles": 0,
                "completed_candles_received": 0,
                "incomplete_candles_rejected": 0,
                "rows_saved": 0,
                "overlaps": 0,
                "api_requests_made": 0,
            }
            self._write_quality(result)
            return result
        from_time = incremental_from_time(checkpoint)
        fetch_kwargs: dict[str, Any] = {"exchange": instrument["exchange"]}
        if from_time is not None:
            fetch_kwargs["from_time"] = from_time
        self.failure_stage = "fetch_index_candles"
        received = self.fetcher.fetch(
            instrument["token"],
            requested_at.date(),
            requested_at.date(),
            **fetch_kwargs,
        )
        retrieved_at = _aware_ist(self.clock(), "retrieval timestamp")
        self.failure_stage = "validate_index_candles"
        if retrieved_at < requested_at:
            raise ProspectiveIndexDataError(
                "Retrieval timestamp precedes the collection request."
            )
        completed, incomplete_count = self._validate_candles(
            received,
            requested_at.date(),
            retrieved_at,
        )
        request_info = {
            "request_mode": "incremental" if from_time is not None else "full_session",
            "request_from_time": from_time.strftime("%H:%M") if from_time else "09:15",
            "checkpoint_timestamp": checkpoint.isoformat() if checkpoint is not None else None,
            "api_requests_made": 1,
        }
        if completed.empty:
            missing_intervals = self._missing_intervals(
                self._persisted_timestamps(requested_at.date()),
                requested_at.date(),
                retrieved_at,
                spec=session_spec,
            )
        if completed.empty:
            result = {
                "status": "partial",
                "trading_date": requested_at.date().isoformat(),
                "received_candles": int(len(received)),
                "completed_candles_received": 0,
                "incomplete_candles_rejected": incomplete_count,
                "rows_saved": 0,
                "overlaps": 0,
                "retrieved_at": retrieved_at.isoformat(),
                "data_available_at": retrieved_at.isoformat(),
                "missing_interval_count": len(missing_intervals),
                "missing_intervals": missing_intervals,
                **request_info,
            }
            self._write_quality(result)
            return result

        self.failure_stage = "persist_index_candles"
        saved, overlaps = self._persist(completed)
        missing_intervals = self._missing_intervals(
            self._persisted_timestamps(requested_at.date()),
            requested_at.date(),
            retrieved_at,
            spec=session_spec,
        )
        result = {
            "status": "partial" if missing_intervals else "completed",
            "trading_date": requested_at.date().isoformat(),
            "instrument_symbol": instrument["symbol"],
            "instrument_token": instrument["token"],
            "received_candles": int(len(received)),
            "completed_candles_received": int(len(completed)),
            "incomplete_candles_rejected": incomplete_count,
            "rows_saved": saved,
            "overlaps": overlaps,
            "first_timestamp": completed["timestamp"].min().isoformat(),
            "last_timestamp": completed["timestamp"].max().isoformat(),
            "retrieved_at": retrieved_at.isoformat(),
            "data_available_at": retrieved_at.isoformat(),
            "missing_interval_count": len(missing_intervals),
            "missing_intervals": missing_intervals,
            "availability_before_candle_completion": 0,
            **request_info,
        }
        self.failure_stage = "write_index_quality_report"
        self._write_quality(result)
        return result

    @staticmethod
    def _validate_candles(
        frame: pd.DataFrame,
        trading_date: date,
        retrieved_at: pd.Timestamp,
    ) -> tuple[pd.DataFrame, int]:
        if not isinstance(frame, pd.DataFrame):
            raise ProspectiveIndexDataError(
                "Historical candle fetcher returned an unsupported result."
            )
        if frame.empty:
            return pd.DataFrame(columns=INDEX_COLUMNS), 0
        required = {"timestamp", *OHLCV_COLUMNS}
        missing = required.difference(frame.columns)
        if missing:
            raise ProspectiveIndexDataError(
                f"Index candle response lacks columns: {sorted(missing)}"
            )
        candles = frame.loc[:, ["timestamp", *OHLCV_COLUMNS]].copy()
        timestamps = pd.DatetimeIndex(
            [_aware_ist(value, "candle timestamp") for value in candles["timestamp"]]
        )
        if timestamps.has_duplicates:
            raise ProspectiveIndexDataError(
                "Index candle response contains duplicate timestamps."
            )
        if not timestamps.is_monotonic_increasing:
            raise ProspectiveIndexDataError(
                "Index candle response is not chronologically ordered."
            )
        if any(timestamp.date() != trading_date for timestamp in timestamps):
            raise ProspectiveIndexDataError(
                "Index response contains a candle outside the requested trading date."
            )
        if any(
            timestamp.minute % 5 != 0
            or timestamp.second != 0
            or timestamp.microsecond != 0
            for timestamp in timestamps
        ):
            raise ProspectiveIndexDataError(
                "Index candle timestamps must align to five-minute starts."
            )
        if (timestamps > retrieved_at).any():
            raise ProspectiveIndexDataError(
                "Index response contains a candle starting after retrieval."
            )
        complete_mask = timestamps + FIVE_MINUTES <= retrieved_at
        incomplete_count = int((~complete_mask).sum())
        candles = candles.loc[complete_mask].copy()
        timestamps = timestamps[complete_mask]
        if candles.empty:
            return pd.DataFrame(columns=INDEX_COLUMNS), incomplete_count

        values = _validated_ohlcv(candles, "Completed index candles")
        result = values.copy()
        result.insert(0, "timestamp", timestamps)
        result["retrieved_at"] = retrieved_at
        result["data_available_at"] = retrieved_at
        if (
            result["data_available_at"]
            < result["timestamp"] + FIVE_MINUTES
        ).any():
            raise ProspectiveIndexDataError(
                "Index candle availability precedes candle completion."
            )
        return result.loc[:, INDEX_COLUMNS], incomplete_count

    def _persisted_timestamps(self, trading_date: date) -> pd.Series:
        """Persisted candle starts for the date, so gaps are judged on stored data."""
        if not self.storage_path.exists():
            return pd.Series(dtype=object)
        frame = pd.read_csv(self.storage_path, usecols=["timestamp"], dtype=str)
        stamps = pd.to_datetime(frame["timestamp"], errors="raise", utc=True).dt.tz_convert(IST)
        return stamps[stamps.dt.date == trading_date].reset_index(drop=True)

    @staticmethod
    def _missing_intervals(
        timestamps: pd.Series,
        trading_date: date,
        retrieved_at: pd.Timestamp,
        spec: SessionSpec | None = None,
    ) -> list[str]:
        """Expected five-minute starts that are not persisted. Nothing is fabricated.

        The session grid comes from the calendar spec when given (otherwise the
        standard regular-session hours).
        """
        open_time = settings.market_open if spec is None else spec.open_time
        close_time = settings.market_close if spec is None else spec.close_time
        latest_complete_start = min(
            retrieved_at.floor("5min") - FIVE_MINUTES,
            datetime.combine(trading_date, close_time, tzinfo=IST) - FIVE_MINUTES,
        )
        session_open = pd.Timestamp(datetime.combine(trading_date, open_time, tzinfo=IST))
        if latest_complete_start < session_open:
            return []
        expected = pd.date_range(
            session_open,
            latest_complete_start,
            freq=FIVE_MINUTES,
        )
        actual = pd.DatetimeIndex(timestamps)
        return [timestamp.isoformat() for timestamp in expected.difference(actual)]

    def _persist(self, incoming: pd.DataFrame) -> tuple[int, int]:
        existing = pd.DataFrame(columns=INDEX_COLUMNS)
        if self.storage_path.exists():
            existing = pd.read_csv(self.storage_path, dtype=str)
            missing = set(INDEX_COLUMNS).difference(existing.columns)
            if missing:
                raise ProspectiveIndexDataError(
                    "Existing prospective index file lacks required fields: "
                    f"{sorted(missing)}"
                )
            existing = existing.loc[:, INDEX_COLUMNS].copy()
            for column in ("timestamp", "retrieved_at", "data_available_at"):
                existing[column] = pd.DatetimeIndex(
                    [_aware_ist(value, column) for value in existing[column]]
                )
            numeric = _validated_ohlcv(
                existing, "Existing prospective index file"
            )
            for column in OHLCV_COLUMNS:
                existing[column] = numeric[column]
            if existing["timestamp"].duplicated().any():
                raise ProspectiveIndexDataError(
                    "Existing prospective index file contains duplicate timestamps."
                )
            if not existing["timestamp"].is_monotonic_increasing:
                raise ProspectiveIndexDataError(
                    "Existing prospective index timestamps are not chronological."
                )
            if (
                existing["data_available_at"]
                < existing["timestamp"] + FIVE_MINUTES
            ).any():
                raise ProspectiveIndexDataError(
                    "Existing index availability precedes candle completion."
                )
            if (
                existing["data_available_at"] < existing["retrieved_at"]
            ).any():
                raise ProspectiveIndexDataError(
                    "Existing index availability precedes retrieval."
                )

        data = incoming.copy()
        for column in ("timestamp", "retrieved_at", "data_available_at"):
            data[column] = data[column].map(
                lambda value: _aware_ist(value, column).isoformat()
            )
        if existing.empty:
            combined = data
            overlaps = 0
        else:
            existing_rows = existing.set_index("timestamp")
            new_rows: list[pd.Series] = []
            overlaps = 0
            for _, row in data.iterrows():
                timestamp = _aware_ist(row["timestamp"], "candle timestamp")
                if timestamp not in existing_rows.index:
                    new_rows.append(row)
                    continue
                overlaps += 1
                previous = existing_rows.loc[timestamp]
                for column in OHLCV_COLUMNS:
                    if not math.isclose(
                        float(previous[column]),
                        float(row[column]),
                        rel_tol=1e-10,
                        abs_tol=1e-10,
                    ):
                        raise ProspectiveIndexDataError(
                            "Conflicting index candle already exists at "
                            f"{timestamp.isoformat()}."
                        )
            if new_rows:
                combined = pd.concat(
                    [existing, pd.DataFrame(new_rows)],
                    ignore_index=True,
                    sort=False,
                )
            else:
                combined = existing
        saved = len(data) - overlaps
        if not saved:
            return 0, overlaps
        combined["timestamp"] = pd.to_datetime(
            combined["timestamp"], errors="raise", utc=True
        ).dt.tz_convert(IST)
        combined = combined.sort_values("timestamp", kind="stable").reset_index(
            drop=True
        )
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.storage_path.with_suffix(
            self.storage_path.suffix + ".tmp"
        )
        try:
            combined.loc[:, list(INDEX_COLUMNS)].to_csv(temporary, index=False)
            backup_and_atomic_replace(self.storage_path, temporary)
        finally:
            if temporary.exists():
                temporary.unlink()
        return saved, overlaps

    def _write_quality(self, values: dict[str, Any]) -> None:
        self.quality_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.quality_path.with_suffix(".json.tmp")
        try:
            temporary.write_text(
                json.dumps(
                    {
                        "timezone": "Asia/Kolkata",
                        "updated_at": _aware_ist(
                            self.clock(), "quality report timestamp"
                        ).isoformat(),
                        "latest_collection": {**values, **self.calendar.metadata()},
                    },
                    indent=2,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )
            os.replace(temporary, self.quality_path)
        finally:
            if temporary.exists():
                temporary.unlink()
