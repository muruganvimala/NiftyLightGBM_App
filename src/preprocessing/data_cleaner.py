"""OHLCV cleanup and explicit data-quality diagnostics."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

import pandas as pd

from config.settings import settings
from src.utils.logger import get_logger
from src.utils.trading_calendar import (
    KIND_CLOSED,
    KIND_SESSION,
    KIND_UNKNOWN,
    TradingCalendar,
    resolve_calendar,
)
from src.utils.validators import validate_ohlcv_columns

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class DataQualityReport:
    rows: int
    duplicate_timestamps: int
    missing_ohlc_rows: int
    invalid_ohlc_rows: int
    missing_volume_rows: int
    zero_volume_rows: int
    intraday_gaps: int
    # Calendar sessions inside the observed date range that have no candles at all.
    missing_weekday_sessions: tuple[date, ...]
    # Observed dates the calendar marks closed (possible unlisted session or bad data).
    non_session_dates_with_candles: tuple[date, ...] = ()
    # Observed dates the calendar cannot judge (outside coverage). Not verified.
    observed_dates_outside_calendar_coverage: tuple[date, ...] = ()
    calendar_id: str | None = None
    calendar_verified: bool = False


class DataQualityError(ValueError):
    pass


class DataCleaner:
    def __init__(self, calendar: TradingCalendar | None = None) -> None:
        self._calendar = calendar

    @property
    def calendar(self) -> TradingCalendar:
        if self._calendar is None:
            self._calendar = resolve_calendar()
        return self._calendar

    def clean(self, frame: pd.DataFrame, *, strict_volume: bool = False) -> pd.DataFrame:
        validate_ohlcv_columns(frame)
        data = frame.copy()
        if "timestamp" in data.columns:
            data = data.set_index("timestamp")
        data.index = pd.DatetimeIndex(pd.to_datetime(data.index, errors="raise"))
        if data.index.tz is None:
            data.index = data.index.tz_localize(IST)
        else:
            data.index = data.index.tz_convert(IST)
        data.index.name = "timestamp"
        if data.index.has_duplicates:
            duplicate_count = int(data.index.duplicated(keep=False).sum())
            raise DataQualityError(f"Found {duplicate_count} rows with duplicate timestamps.")
        if not data.index.is_monotonic_increasing:
            raise DataQualityError("Candle timestamps are out of order; refusing to reorder silently.")
        for column in ("open", "high", "low", "close", "volume"):
            data[column] = pd.to_numeric(data[column], errors="coerce")
        price_missing = data[["open", "high", "low", "close"]].isna().any(axis=1)
        if price_missing.any():
            for timestamp in data.index[price_missing]:
                logger.warning(
                    "Rejected row %s: missing OHLC value.",
                    pd.Timestamp(timestamp).isoformat(),
                )
            raise DataQualityError(f"Found {int(price_missing.sum())} rows with missing OHLC values.")
        invalid = (
            (data["high"] < data[["open", "close", "low"]].max(axis=1))
            | (data["low"] > data[["open", "close", "high"]].min(axis=1))
            | (data[["open", "high", "low", "close"]] <= 0).any(axis=1)
        )
        if invalid.any():
            for timestamp in data.index[invalid]:
                logger.warning(
                    "Rejected row %s: invalid OHLC relationship or non-positive price.",
                    pd.Timestamp(timestamp).isoformat(),
                )
            raise DataQualityError(f"Found {int(invalid.sum())} rows with invalid OHLC relationships.")
        if data["volume"].isna().any():
            for timestamp in data.index[data["volume"].isna()]:
                logger.warning(
                    "Rejected row %s: missing volume.",
                    pd.Timestamp(timestamp).isoformat(),
                )
            raise DataQualityError(
                f"Found {int(data['volume'].isna().sum())} rows with missing volume; no volume was imputed."
            )
        if (data["volume"] < 0).any():
            raise DataQualityError("Negative volume values are invalid.")
        zeros = int(data["volume"].eq(0).sum())
        if zeros:
            message = (
                f"{zeros} candles have zero volume. Index volume can be unavailable; "
                "values are retained without fabrication."
            )
            if strict_volume:
                raise DataQualityError(message)
            logger.warning(message)
        return data

    def validate_coverage(self, data: pd.DataFrame) -> DataQualityReport:
        if data.empty:
            raise DataQualityError("Cannot validate coverage for an empty dataset.")
        frame = self.clean(data)
        local_index = frame.index.tz_convert(IST)
        times = local_index.time
        in_session = (times >= settings.market_open) & (times < settings.market_close)
        if not in_session.all():
            raise DataQualityError("Found candles outside NSE regular trading hours.")
        gaps = 0
        cal = self.calendar
        non_session_dates: list[date] = []
        outside_coverage: list[date] = []
        by_day = pd.Series(local_index.date, index=local_index).groupby(local_index.date)
        for day, group in by_day:
            observed = pd.DatetimeIndex(group.index).sort_values()
            lookup = cal.lookup(day)
            if lookup.kind == KIND_SESSION and lookup.spec.grid_known:
                expected = lookup.spec.expected_index()
            else:
                if lookup.kind == KIND_CLOSED:
                    non_session_dates.append(day)
                elif lookup.kind == KIND_UNKNOWN:
                    outside_coverage.append(day)
                # Without an authoritative grid the standard session is the reference.
                expected = pd.date_range(
                    pd.Timestamp.combine(day, settings.market_open).tz_localize(IST),
                    pd.Timestamp.combine(day, settings.market_close).tz_localize(IST)
                    - pd.Timedelta(minutes=5),
                    freq="5min",
                )
                if lookup.kind == KIND_SESSION:
                    continue  # session with unknown hours: no gap judgement possible
            gaps += len(expected.difference(observed))
        first, last = local_index.date.min(), local_index.date.max()
        observed_dates = set(local_index.date)
        missing_sessions = tuple(
            spec.session_date
            for spec in cal.sessions_between(first, last)
            if spec.session_date not in observed_dates
        )
        report = DataQualityReport(
            rows=len(frame),
            duplicate_timestamps=0,
            missing_ohlc_rows=0,
            invalid_ohlc_rows=0,
            missing_volume_rows=0,
            zero_volume_rows=int(frame["volume"].eq(0).sum()),
            intraday_gaps=gaps,
            missing_weekday_sessions=missing_sessions,
            non_session_dates_with_candles=tuple(non_session_dates),
            observed_dates_outside_calendar_coverage=tuple(outside_coverage),
            calendar_id=cal.calendar_id,
            calendar_verified=cal.verified,
        )
        if gaps:
            logger.warning("Found %s missing expected 5-minute candles.", gaps)
        if missing_sessions:
            logger.warning(
                "Calendar sessions without candles (check partial collection): %s",
                ", ".join(day.isoformat() for day in missing_sessions),
            )
        if non_session_dates:
            logger.warning(
                "Candles on dates the trading calendar marks closed: %s",
                ", ".join(day.isoformat() for day in non_session_dates),
            )
        if outside_coverage:
            logger.warning(
                "%s observed dates lie outside calendar %s coverage and were not verified.",
                len(outside_coverage),
                cal.calendar_id,
            )
        return report
