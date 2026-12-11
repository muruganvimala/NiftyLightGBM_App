"""Checkpoint helpers for incremental prospective candle requests.

The checkpoint is the newest candle already persisted for the trading date in the
collector's own CSV. It therefore cannot advance unless data was durably saved,
survives restarts, and never needs a separate state file.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from config.settings import settings
from src.utils.logger import get_logger

IST = ZoneInfo("Asia/Kolkata")
FIVE_MINUTES = pd.Timedelta(minutes=5)
logger = get_logger(__name__)


def latest_completed_candle_start(now: datetime) -> pd.Timestamp | None:
    """Start of the newest five-minute candle that has closed at ``now``."""
    current = pd.Timestamp(now)
    current = (
        current.tz_localize(IST) if current.tzinfo is None else current.tz_convert(IST)
    )
    open_at = pd.Timestamp(
        datetime.combine(current.date(), settings.market_open, tzinfo=IST)
    )
    close_at = pd.Timestamp(
        datetime.combine(current.date(), settings.market_close, tzinfo=IST)
    )
    latest = min(current.floor("5min"), close_at) - FIVE_MINUTES
    return latest if latest >= open_at else None


def persisted_checkpoint(
    path: Path,
    trading_date: date,
    token_column: str | None = None,
    token: str | None = None,
) -> pd.Timestamp | None:
    """Newest persisted candle start for the date (and contract), else None.

    Any read problem returns None so the caller falls back to the proven
    full-session request instead of trusting a damaged checkpoint.
    """
    if not path.exists():
        return None
    try:
        columns = ["timestamp"] + ([token_column] if token_column else [])
        frame = pd.read_csv(path, usecols=columns, dtype=str)
        if token_column:
            frame = frame[frame[token_column].astype(str) == str(token)]
        stamps = pd.to_datetime(frame["timestamp"], errors="raise", utc=True)
    except (OSError, ValueError, KeyError, pd.errors.ParserError):
        logger.warning("Checkpoint unreadable for %s; using full-session request.", path.name)
        return None
    stamps = stamps.dt.tz_convert(IST)
    stamps = stamps[stamps.dt.date == trading_date]
    return None if stamps.empty else stamps.max()


def incremental_from_time(
    checkpoint: pd.Timestamp | None,
    overlap_candles: int | None = None,
) -> time | None:
    """Request start time: checkpoint minus overlap, never before market open."""
    if checkpoint is None:
        return None
    overlap = settings.incremental_overlap_candles if overlap_candles is None else overlap_candles
    if overlap < 1:
        raise ValueError("Incremental overlap must be at least one candle.")
    start = checkpoint.tz_convert(IST) - overlap * FIVE_MINUTES
    open_at = pd.Timestamp(
        datetime.combine(start.date(), settings.market_open, tzinfo=IST)
    )
    return max(start, open_at).time().replace(second=0, microsecond=0)


def checkpoint_is_current(
    checkpoint: pd.Timestamp | None, now: datetime
) -> bool:
    """True when the newest closed candle is already persisted."""
    latest = latest_completed_candle_start(now)
    return checkpoint is not None and latest is not None and checkpoint >= latest
