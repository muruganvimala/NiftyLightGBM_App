"""Historical candle retrieval using bounded SmartAPI-supported date windows."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
import os
import shutil
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from config.settings import settings
from src.angel.angel_client import AngelClient
from src.preprocessing.data_cleaner import DataCleaner, DataQualityError
from src.utils.logger import get_logger
from src.utils.trading_calendar import (
    COLLECT_NOT_COVERED,
    COLLECT_OK,
    COLLECT_UNVERIFIED,
    TradingCalendar,
    resolve_calendar,
)

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")
RAW_COLUMNS = ("timestamp", "open", "high", "low", "close", "volume")
MAX_REQUEST_WINDOW_DAYS = 7


class HistoricalDataError(RuntimeError):
    pass


class HistoricalDataFetcher:
    def __init__(self, client: AngelClient) -> None:
        self.client = client

    @staticmethod
    def _date_windows(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
        if start > end:
            raise ValueError("start_date must be on or before end_date.")
        if max_days < 1:
            raise ValueError("max_days must be positive.")
        if max_days > MAX_REQUEST_WINDOW_DAYS:
            raise ValueError(
                f"Request windows may not exceed {MAX_REQUEST_WINDOW_DAYS} calendar days."
            )
        windows: list[tuple[date, date]] = []
        cursor = start
        while cursor <= end:
            window_end = min(cursor + timedelta(days=max_days - 1), end)
            windows.append((cursor, window_end))
            cursor = window_end + timedelta(days=1)
        return windows

    def fetch(
        self,
        symbol_token: str,
        start_date: date,
        end_date: date,
        exchange: str = settings.exchange,
        from_time: time | None = None,
    ) -> pd.DataFrame:
        if not str(symbol_token).isdigit():
            raise ValueError("symbol_token must be resolved from the current instrument master.")
        if from_time is not None:
            if start_date != end_date:
                raise ValueError("from_time is only valid for a single-day request.")
            if not settings.market_open <= from_time < settings.market_close:
                raise ValueError("from_time must lie within regular market hours.")
        records: list[list[Any]] = []
        windows = self._date_windows(
            start_date, end_date, settings.history_window_days
        )
        for start, end in windows:
            params = {
                "exchange": exchange,
                "symboltoken": str(symbol_token),
                "interval": settings.candle_interval,
                "fromdate": datetime.combine(
                    start, from_time or time(9, 15), tzinfo=IST
                ).strftime(
                    "%Y-%m-%d %H:%M"
                ),
                "todate": datetime.combine(end, time(15, 30), tzinfo=IST).strftime(
                    "%Y-%m-%d %H:%M"
                ),
            }
            response = self.client.request(self.client.client.getCandleData, params)
            data = response.get("data") if isinstance(response, dict) else None
            if data is None:
                raise HistoricalDataError(
                    f"Historical API returned no data field for {start} through {end}."
                )
            if not isinstance(data, list):
                raise HistoricalDataError(f"Unexpected candle payload for {start} through {end}.")
            records.extend(data)
            logger.info("Fetched %s candle rows for %s through %s.", len(data), start, end)
        if not records:
            raise HistoricalDataError("Angel One returned no candles for the requested range.")
        if any(len(row) != len(RAW_COLUMNS) for row in records):
            raise HistoricalDataError("Historical API returned a malformed OHLCV row.")
        frame = pd.DataFrame(records, columns=RAW_COLUMNS)
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="raise")
        if frame["timestamp"].dt.tz is None:
            frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
        else:
            frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
        for column in RAW_COLUMNS[1:]:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        return frame

    def fetch_range_with_progress(
        self,
        symbol_token: str,
        start_date: date,
        end_date: date,
        exchange: str = settings.exchange,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        """Fetch all windows while returning API counters and per-date failures."""
        frames: list[pd.DataFrame] = []
        successful_requests = 0
        failed_requests = 0
        failed_dates: list[str] = []
        windows = self._date_windows(
            start_date, end_date, settings.history_window_days
        )
        for index, (start, end) in enumerate(windows, start=1):
            print(
                f"Downloading window {index}/{len(windows)}: "
                f"{start.isoformat()} to {end.isoformat()} "
                f"(successful={successful_requests}, failed={failed_requests})"
            )
            try:
                batch = self.fetch(symbol_token, start, end, exchange)
                cleaner = DataCleaner()
                batch = cleaner.clean(batch)
                frames.append(batch)
                successful_requests += 1
                print(f"Window candles received: {len(batch)}")
            except Exception as exc:
                failed_requests += 1
                failed_dates.append(f"{start.isoformat()}:{end.isoformat()}:{type(exc).__name__}")
                logger.warning(
                    "Historical download window failed: %s through %s (%s).",
                    start,
                    end,
                    type(exc).__name__,
                )
        if not frames:
            raise HistoricalDataError(
                "No historical windows were downloaded successfully."
            )
        combined = pd.concat(frames).sort_index()
        combined, duplicate_count = remove_duplicate_candles(combined)
        stats = {
            "api_requests_made": successful_requests + failed_requests,
            "api_requests_successful": successful_requests,
            "api_requests_failed": failed_requests,
            "failed_dates": failed_dates,
            "downloaded_windows": len(frames),
            "duplicate_count": duplicate_count,
        }
        return combined, stats


def remove_duplicate_candles(
    frame: pd.DataFrame,
) -> tuple[pd.DataFrame, int]:
    """Sort and remove identical duplicate timestamps; reject conflicting values."""
    data = frame.copy()
    if "timestamp" in data.columns:
        data = data.set_index("timestamp")
    data.index = pd.DatetimeIndex(pd.to_datetime(data.index, errors="raise"))
    data.index.name = "timestamp"
    duplicate_count = int(data.index.duplicated(keep="first").sum())
    if duplicate_count:
        numeric = data.select_dtypes(include=["number"])
        for timestamp in data.index[data.index.duplicated(keep=False)].unique():
            rows = data.loc[timestamp]
            if isinstance(rows, pd.DataFrame):
                if len(rows) > 1:
                    first = rows.iloc[0]
                    for subsequent in rows.iloc[1:].itertuples(index=False):
                        values = subsequent
                        for column, value in zip(rows.columns, values, strict=True):
                            if not pd.isna(first[column]) and not pd.isna(value):
                                if abs(float(first[column]) - float(value)) > 1e-9:
                                    raise DataQualityError(
                                        "Conflicting duplicate candle at "
                                        f"{pd.Timestamp(timestamp).isoformat()}."
                                    )
    data = data.loc[~data.index.duplicated(keep="first")].sort_index()
    return data, duplicate_count


def merge_historical_candles(
    existing: pd.DataFrame,
    downloaded: pd.DataFrame,
) -> tuple[pd.DataFrame, int, int]:
    """Merge without changing conflicting OHLCV values."""
    existing_clean, existing_duplicates = remove_duplicate_candles(existing)
    downloaded_clean, downloaded_duplicates = remove_duplicate_candles(downloaded)
    overlap_count = len(existing_clean.index.intersection(downloaded_clean.index))
    combined = pd.concat([existing_clean, downloaded_clean])
    combined.index.name = "timestamp"
    combined, combined_duplicate_count = remove_duplicate_candles(combined)
    duplicate_count = (
        existing_duplicates
        + downloaded_duplicates
        + combined_duplicate_count
    )
    return combined.sort_index(), duplicate_count, overlap_count


def trading_windows_complete(
    existing: pd.DataFrame,
    start_date: date,
    end_date: date,
    calendar: TradingCalendar | None = None,
) -> tuple[list[tuple[date, date]], list[tuple[date, date]]]:
    """Split requested range into complete and incomplete date windows.

    Session dates come from the trading calendar. A window is complete only if every
    collectable session in it already has candles. Holidays, ordinary weekends and
    unsupported (Muhurat/shortened) sessions need none. A date the calendar cannot
    judge (outside coverage, unverified calendar) makes its window incomplete, so
    it is never skipped on an assumption.
    """
    if "timestamp" in existing.columns:
        existing = existing.set_index("timestamp")
    existing.index = pd.DatetimeIndex(pd.to_datetime(existing.index, errors="raise"))
    cal = resolve_calendar(calendar)
    complete: list[tuple[date, date]] = []
    incomplete: list[tuple[date, date]] = []
    for window_start, window_end in HistoricalDataFetcher._date_windows(
        start_date, end_date, settings.history_window_days
    ):
        complete_window = True
        cursor = window_start
        while cursor <= window_end:
            status, _, _ = cal.collection_status(cursor)
            if status in (COLLECT_NOT_COVERED, COLLECT_UNVERIFIED):
                complete_window = False
                break
            if status == COLLECT_OK:
                day_rows = (
                    existing[
                        existing.index.tz_convert(IST).date == cursor
                    ]
                    if len(existing)
                    else existing
                )
                if len(day_rows) < 50:
                    complete_window = False
                    break
            cursor += timedelta(days=1)
        (complete if complete_window else incomplete).append(
            (window_start, window_end)
        )
    return complete, incomplete


def backup_and_atomic_replace(
    source: Path,
    temporary: Path,
) -> Path | None:
    """Create a timestamped backup and atomically replace source."""
    backup_path: Path | None = None
    if source.exists():
        backup_path = source.with_suffix(
            source.suffix + ".backup-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        )
        shutil.copy2(source, backup_path)
    os.replace(temporary, source)
    return backup_path


def save_historical_dataset(
    existing_path: Path,
    downloaded: pd.DataFrame,
    requested_start: date | None = None,
    requested_end: date | None = None,
    api_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate, merge, backup, atomically save, and return quality metrics."""
    existing = pd.DataFrame()
    if existing_path.exists():
        existing = pd.read_csv(existing_path, parse_dates=["timestamp"])
    cleaner = DataCleaner()
    downloaded_clean = cleaner.clean(downloaded)
    if existing.empty:
        merged = downloaded_clean
        duplicate_count = 0
        overlap_count = 0
    else:
        existing_clean = cleaner.clean(existing)
        merged, duplicate_count, overlap_count = merge_historical_candles(
            existing_clean, downloaded_clean
        )
    merged = merged.sort_index()
    quality = cleaner.validate_coverage(merged)
    temporary = existing_path.with_suffix(existing_path.suffix + ".tmp")
    existing_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(temporary, index_label="timestamp")
    backup_path = backup_and_atomic_replace(existing_path, temporary)
    missing_values = int(merged[["open", "high", "low", "close", "volume"]].isna().sum().sum())
    candles_per_day = merged.groupby(merged.index.tz_convert(IST).date).size()
    report = {
        "requested_start": requested_start.isoformat() if requested_start else None,
        "requested_end": requested_end.isoformat() if requested_end else None,
        "actual_start": str(merged.index.min().isoformat()),
        "actual_end": str(merged.index.max().isoformat()),
        "downloaded_start": str(downloaded_clean.index.min().isoformat()),
        "downloaded_end": str(downloaded_clean.index.max().isoformat()),
        "total_candle_count": len(merged),
        "candles_per_trading_day": {
            str(day): int(count) for day, count in candles_per_day.items()
        },
        "duplicate_count": duplicate_count,
        "overlap_duplicate_count": overlap_count,
        "missing_intervals": quality.intraday_gaps,
        "missing_trading_sessions": [
            day.isoformat() for day in quality.missing_weekday_sessions
        ],
        "calendar_id": quality.calendar_id,
        "calendar_verified": quality.calendar_verified,
        "non_session_dates_with_candles": [
            day.isoformat() for day in quality.non_session_dates_with_candles
        ],
        "observed_dates_outside_calendar_coverage": [
            day.isoformat() for day in quality.observed_dates_outside_calendar_coverage
        ],
        "invalid_ohlc_count": quality.invalid_ohlc_rows,
        "missing_value_count": missing_values,
        "zero_volume_count": quality.zero_volume_rows,
        "zero_volume_percentage": (
            100.0 * quality.zero_volume_rows / len(merged) if len(merged) else 0.0
        ),
        "backup_path": str(backup_path) if backup_path else None,
        "timezone": "Asia/Kolkata",
        "data_freshness": datetime.now(IST).isoformat(),
    }
    if api_stats:
        report.update(api_stats)
    return report
