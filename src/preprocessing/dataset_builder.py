"""Build a causal, chronological LightGBM-ready processed dataset."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from config.settings import settings
from src.features.feature_builder import FeatureBuilder
from src.labeling.target_generator import TargetGenerator
from src.preprocessing.data_cleaner import DataCleaner
from src.utils.trading_calendar import (
    KIND_CLOSED,
    KIND_SESSION,
    TradingCalendar,
    resolve_calendar,
)

IST = ZoneInfo("Asia/Kolkata")


def audit_missing_intervals(
    frame: pd.DataFrame, calendar: TradingCalendar | None = None
) -> dict[str, Any]:
    """Audit candle coverage against the trading calendar.

    Which dates are sessions, and the candle grid of each, come from the calendar.
    Dates outside its coverage are listed, not judged. Nothing is fabricated.
    """
    cal = resolve_calendar(calendar)
    data = frame.copy()
    if "timestamp" in data.columns:
        data = data.set_index("timestamp")
    data.index = pd.DatetimeIndex(pd.to_datetime(data.index, errors="raise"))
    by_date = data.groupby(data.index.tz_convert(IST).date)
    missing_by_day: dict[str, int] = {}
    missing_sessions: list[str] = []
    non_session_dates: list[str] = []
    outside_coverage: list[str] = []
    session_types: dict[str, int] = {}
    for day, rows in by_date:
        observed = pd.DatetimeIndex(rows.index).sort_values()
        lookup = cal.lookup(day)
        if lookup.kind == KIND_SESSION:
            name = lookup.spec.session_type
            session_types[name] = session_types.get(name, 0) + 1
            if not lookup.spec.grid_known:
                continue
            expected = lookup.spec.expected_index()
        else:
            (non_session_dates if lookup.kind == KIND_CLOSED else outside_coverage).append(
                day.isoformat()
            )
            expected = pd.date_range(
                pd.Timestamp.combine(day, settings.market_open).tz_localize(IST),
                pd.Timestamp.combine(day, settings.market_close).tz_localize(IST)
                - pd.Timedelta(minutes=5),
                freq="5min",
            )
        count = int(len(expected.difference(observed)))
        if count:
            missing_by_day[day.isoformat()] = count
    if len(data):
        local_dates = data.index.tz_convert(IST).date
        observed_dates = set(local_dates)
        missing_sessions = [
            spec.session_date.isoformat()
            for spec in cal.sessions_between(local_dates.min(), local_dates.max())
            if spec.session_date not in observed_dates
        ]
    return {
        "missing_intervals_during_observed_sessions": sum(missing_by_day.values()),
        "missing_intervals_by_trading_day": missing_by_day,
        "missing_weekdays_not_in_holidays": missing_sessions,
        "calendar_holidays_in_range": sorted(
            day.isoformat()
            for day in cal.holidays
            if len(data)
            and data.index.tz_convert(IST).date.min() <= day <= data.index.tz_convert(IST).date.max()
        ),
        "observed_session_types": session_types,
        "non_session_dates_with_candles": non_session_dates,
        "observed_dates_outside_calendar_coverage": outside_coverage,
        **cal.metadata(),
    }


def prepare_ml_dataset(
    raw_path: Path,
    output_path: Path | None = None,
    calendar: TradingCalendar | None = None,
) -> tuple[pd.DataFrame, dict[str, Any], pd.Series]:
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw candle CSV not found: {raw_path}")
    cal = resolve_calendar(calendar)
    raw = pd.read_csv(raw_path, parse_dates=["timestamp"])
    cleaner = DataCleaner(cal)
    candles = cleaner.clean(raw)
    audit = audit_missing_intervals(candles, cal)

    features = FeatureBuilder().build(candles)
    targets = TargetGenerator().build_numeric(candles).reindex(features.index)
    dataset = features.join(targets)
    dataset = dataset.dropna(subset=["target"])

    target_counts = dataset["target"].value_counts().sort_index()
    class_names = ("DOWN", "SIDEWAYS", "UP")
    distribution = {
        class_names[class_id]: {
            "count": int(target_counts.get(class_id, 0)),
            "percentage": float(
                100 * target_counts.get(class_id, 0) / len(dataset)
            ) if len(dataset) else 0.0,
        }
        for class_id in range(3)
    }

    output_path = output_path or settings.processed_dir / "nifty_ml_dataset.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    dataset.to_csv(temporary, index_label="timestamp")
    temporary.replace(output_path)

    report = {
        "raw_candle_count": len(candles),
        "raw_first_timestamp": candles.index.min().isoformat(),
        "raw_last_timestamp": candles.index.max().isoformat(),
        "usable_sample_count": len(dataset),
        "feature_count": len(features.columns),
        "target_mapping": {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"},
        "sideways_threshold": settings.sideways_threshold,
        "class_distribution": distribution,
        "missing_interval_audit": audit,
        "zero_volume_count": int(candles["volume"].eq(0).sum()),
        "zero_volume_percentage": (
            100 * candles["volume"].eq(0).sum() / len(candles)
        ),
        "timezone": "Asia/Kolkata",
        "processed_path": str(output_path),
        "generated_at": datetime.now(IST).isoformat(),
        **cal.metadata(),
    }
    return dataset, report, targets
