"""Explicit prediction decision-time policy for index, futures, OI and options data.

Policy summary (see reports/DECISION_TIME_ALIGNMENT_IMPLEMENTATION.md):

* The prediction candle is an index candle ``t`` (start time). It is complete at
  ``t + 5min`` and usable only from recorded ``data_available_at`` unless an
  explicit historical close-plus-delay assumption is selected.
* The decision time is the latest ``data_available_at`` among the observations
  actually used. A source that is not usable within its configured delay/age
  limit is excluded and never moves or feeds the decision.
* Candle ``t`` is usable only before the next candle closes and before that
  candle is available at the decision time.
* The retrospective target is the next candle in the same session; its close
  time and recorded availability are separate from the prediction decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from config.settings import settings
from src.features.availability import AvailabilityPolicy, effective_readiness
from src.features.derivatives_features import _snapshot_feature_rows
from src.features.session_context import _valid_ohlc
from src.labeling.target_generator import TargetGenerator

IST = ZoneInfo("Asia/Kolkata")
FIVE_MINUTES = pd.Timedelta(minutes=5)
TIERS = ("index", "futures", "futures_oi", "full")
MAX_OPTIONS_WAIT = pd.Timedelta(seconds=120)


@dataclass(frozen=True)
class DecisionTimePolicy:
    """Source-specific limits. Delays are measured from the candle end."""

    max_index_delay: pd.Timedelta = pd.Timedelta(
        seconds=settings.decision_max_index_delay_seconds
    )
    max_futures_delay: pd.Timedelta = pd.Timedelta(
        seconds=settings.decision_max_futures_delay_seconds
    )
    max_oi_delay: pd.Timedelta = pd.Timedelta(
        seconds=settings.decision_max_oi_delay_seconds
    )
    # Options age is measured from the oldest exchange feed time in the snapshot.
    max_options_age: pd.Timedelta = pd.Timedelta(
        seconds=settings.decision_max_options_age_seconds
    )
    # Longest a decision may wait for an options snapshot after the other sources.
    options_max_wait: pd.Timedelta = pd.Timedelta(
        seconds=settings.decision_options_max_wait_seconds
    )
    session_open: time = settings.market_open
    session_close: time = settings.market_close

    def __post_init__(self) -> None:
        limits = (
            self.max_index_delay,
            self.max_futures_delay,
            self.max_oi_delay,
            self.max_options_age,
        )
        if any(limit <= pd.Timedelta(0) for limit in limits):
            raise ValueError("Decision age limits must be positive.")
        if not pd.Timedelta(0) <= self.options_max_wait <= MAX_OPTIONS_WAIT:
            raise ValueError(
                f"options_max_wait must be between 0 and {MAX_OPTIONS_WAIT}."
            )


def _aware(series: pd.Series, name: str) -> pd.Series:
    parsed = pd.to_datetime(series, errors="coerce", utc=True)
    if (parsed.isna() & series.notna()).any():
        raise ValueError(f"{name} contains invalid timestamps.")
    return parsed.dt.tz_convert(IST)


def _keyed(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    required = {"timestamp", "data_available_at"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"{name} lacks columns: {sorted(missing)}")
    data = frame.copy()
    data["timestamp"] = _aware(data["timestamp"], f"{name} timestamp")
    data["data_available_at"] = _aware(
        data["data_available_at"], f"{name} data_available_at"
    )
    if data["timestamp"].isna().any():
        raise ValueError(f"{name} contains missing timestamps.")
    if data["timestamp"].duplicated().any():
        raise ValueError(f"{name} contains duplicate timestamps.")
    return data.sort_values("timestamp", kind="stable").set_index("timestamp")


def _source_availability(
    frame: pd.DataFrame | None,
    name: str,
    index: pd.DatetimeIndex,
) -> pd.Series:
    if frame is None or frame.empty:
        return pd.Series(pd.NaT, index=index, dtype="datetime64[ns, Asia/Kolkata]")
    if "contract_token" in frame and frame["contract_token"].nunique(dropna=False) != 1:
        raise ValueError(f"{name} must contain a single contract.")
    data = _keyed(frame, name)
    if (data["data_available_at"] < data.index + FIVE_MINUTES).any():
        raise ValueError(f"{name} cannot be available before its candle is complete.")
    return data["data_available_at"].reindex(index)


def _ensure_series_tz(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True).dt.tz_convert(IST)


def build_decision_table(
    index_candles: pd.DataFrame,
    futures: pd.DataFrame | None = None,
    futures_oi: pd.DataFrame | None = None,
    options_snapshots: pd.DataFrame | None = None,
    policy: DecisionTimePolicy | None = None,
    sideways_threshold: float = settings.sideways_threshold,
    availability_policy: AvailabilityPolicy | None = None,
) -> pd.DataFrame:
    """Return one row per index candle with explicit decision times and usability.

    ``index_candles`` needs timestamp, close and data_available_at. A missing
    ``data_available_at`` makes a candle unusable unless the caller explicitly
    chooses a historical close-time assumption. Assumed readiness is never
    written into the recorded availability column.
    """
    policy = policy or DecisionTimePolicy()
    availability_policy = availability_policy or AvailabilityPolicy()
    if "close" not in index_candles.columns or "timestamp" not in index_candles.columns:
        raise ValueError("Index candles require timestamp and close columns.")
    candles = index_candles.copy()
    candles["timestamp"] = _aware(candles["timestamp"], "Index timestamp")
    if candles["timestamp"].isna().any() or candles["timestamp"].duplicated().any():
        raise ValueError("Index timestamps must be present and unique.")
    candles = candles.sort_values("timestamp", kind="stable").set_index("timestamp")
    supplied_ohlc = {"open", "high", "low"}.intersection(candles.columns)
    if supplied_ohlc and (
        supplied_ohlc != {"open", "high", "low"} or not _valid_ohlc(candles)
    ):
        raise ValueError("Index candles contain incomplete or invalid OHLC values.")
    index = candles.index
    candle_end = pd.Series(index + FIVE_MINUTES, index=index)
    recorded_available = None
    if "data_available_at" in candles:
        index_avail = _aware(candles["data_available_at"], "Index data_available_at")
        recorded_available = index_avail
    else:
        index_avail = pd.Series(pd.NaT, index=index, dtype="datetime64[ns, Asia/Kolkata]")
    if (index_avail.notna() & (index_avail < candle_end)).any():
        raise ValueError("Index data cannot be available before its candle is complete.")
    index_ready, availability_basis = effective_readiness(index, recorded_available, availability_policy)

    time_of_day = pd.Series(index.time, index=index)
    in_session = (
        (time_of_day >= policy.session_open)
        & (candle_end.dt.time <= policy.session_close)
        & (index.minute % 5 == 0)
        & (index.second == 0)
    )
    index_delay = index_ready - candle_end
    index_reason = pd.Series("", index=index, dtype=object)
    index_reason[~in_session] = "outside_regular_session"
    index_reason[in_session & index_ready.isna()] = "no_availability_metadata"
    index_reason[
        in_session & index_ready.notna() & (index_delay > policy.max_index_delay)
    ] = "index_stale"
    index_ok = index_reason.eq("")

    fut_avail = _source_availability(futures, "Futures", index)
    oi_avail = _source_availability(futures_oi, "Futures OI", index)
    fut_delay = fut_avail - candle_end
    oi_delay = oi_avail - candle_end
    fut_reason = pd.Series("", index=index, dtype=object)
    fut_reason[fut_avail.isna()] = "futures_missing"
    fut_reason[fut_avail.notna() & (fut_delay > policy.max_futures_delay)] = (
        "futures_stale"
    )
    oi_reason = pd.Series("", index=index, dtype=object)
    oi_reason[oi_avail.isna()] = "oi_missing"
    oi_reason[oi_avail.notna() & (oi_delay > policy.max_oi_delay)] = "oi_stale"

    snapshot_times = pd.DatetimeIndex([])
    snapshot_oldest = pd.Series(dtype="datetime64[ns, Asia/Kolkata]")
    if options_snapshots is not None and not options_snapshots.empty:
        # Complete snapshots only; staleness here uses the options age limit.
        features = _snapshot_feature_rows(options_snapshots, policy.max_options_age)
        if not features.empty:
            features = features.sort_values("snapshot_time", kind="stable")
            snapshot_times = pd.DatetimeIndex(features["snapshot_time"])
            snapshot_oldest = features["source_timestamp_min"].reset_index(drop=True)

    close = pd.to_numeric(candles["close"]).to_numpy(dtype=float, na_value=np.nan)
    labels = TargetGenerator(sideways_threshold).build_numeric(
        pd.DataFrame({"timestamp": index, "close": close})
    )
    same_day_next = pd.Series(
        index.to_series().shift(-1).dt.date == index.to_series().dt.date,
        index=index,
    )
    valid_close = pd.Series(np.isfinite(close) & (close > 0), index=index)
    target = labels.where(
        same_day_next & in_session & in_session.shift(-1, fill_value=False)
        & valid_close & valid_close.shift(-1, fill_value=False)
    )
    next_contiguous = pd.Series(
        index.to_series().shift(-1) - index.to_series() == FIVE_MINUTES, index=index
    )
    next_avail = index_ready.shift(-1).where(next_contiguous)

    result = pd.DataFrame(index=index)
    result["candle_end"] = candle_end
    result["index_available_at"] = index_avail
    result["index_availability_basis"] = availability_basis
    result["futures_available_at"] = fut_avail.where(fut_reason.eq(""))
    result["oi_available_at"] = oi_avail.where(oi_reason.eq(""))
    result["index_exclusion_reason"] = index_reason
    result["futures_exclusion_reason"] = fut_reason
    result["oi_exclusion_reason"] = oi_reason
    result["target"] = target
    result["target_candle_timestamp"] = pd.Series(index + FIVE_MINUTES, index=index).where(
        target.notna()
    )
    result["target_candle_close_time"] = (candle_end + FIVE_MINUTES).where(target.notna())
    result["target_available_at"] = index_avail.shift(-1).where(target.notna())

    decision_index = index_ready.where(index_ok)
    chain_ok = index_ok.copy()
    decisions: dict[str, pd.Series] = {"index": decision_index}
    current = decision_index.copy()
    futures_ok = chain_ok & result["futures_available_at"].notna()
    current = pd.concat([current, result["futures_available_at"]], axis=1).max(axis=1).where(futures_ok)
    decisions["futures"] = current
    oi_ok = futures_ok & result["oi_available_at"].notna()
    current = pd.concat([current, result["oi_available_at"]], axis=1).max(axis=1).where(oi_ok)
    decisions["futures_oi"] = current

    options_available = pd.Series(pd.NaT, index=index, dtype="datetime64[ns, Asia/Kolkata]")
    options_oldest = options_available.copy()
    options_reason = pd.Series("options_missing", index=index, dtype=object)
    full = pd.Series(pd.NaT, index=index, dtype="datetime64[ns, Asia/Kolkata]")
    if len(snapshot_times):
        for timestamp in index[oi_ok]:
            base = decisions["futures_oi"].loc[timestamp]
            position = snapshot_times.searchsorted(base + policy.options_max_wait, side="right") - 1
            if position < 0:
                continue
            snapshot_time = snapshot_times[position]
            decision = max(base, snapshot_time)
            oldest = snapshot_oldest.iloc[position]
            options_available.loc[timestamp] = snapshot_time
            options_oldest.loc[timestamp] = oldest
            if decision - oldest > policy.max_options_age or oldest > decision:
                options_reason.loc[timestamp] = "options_stale"
            else:
                options_reason.loc[timestamp] = ""
                full.loc[timestamp] = decision
    result["options_available_at"] = options_available.where(options_reason.eq(""))
    result["options_source_oldest_timestamp"] = options_oldest.where(options_reason.eq(""))
    result["options_exclusion_reason"] = options_reason
    decisions["full"] = full

    target_ok = target.notna()
    for tier in TIERS:
        decision = _ensure_series_tz(decisions[tier]) if decisions[tier].notna().any() else decisions[tier]
        result[f"decision_time_{tier}"] = decision
        superseded = decision.notna() & (
            (decision >= candle_end + FIVE_MINUTES)
            | (next_avail.notna() & (next_avail <= decision))
        )
        result[f"superseded_{tier}"] = superseded.astype(bool)
        result[f"usable_{tier}"] = (
            decision.notna() & ~superseded & target_ok
        ).astype(bool)
    assert_no_lookahead(result)
    return result


def assert_no_lookahead(table: pd.DataFrame) -> None:
    """Raise if any used observation became available after its decision time."""
    columns = {
        "index": ["index_available_at"],
        "futures": ["index_available_at", "futures_available_at"],
        "futures_oi": ["index_available_at", "futures_available_at", "oi_available_at"],
        "full": [
            "index_available_at",
            "futures_available_at",
            "oi_available_at",
            "options_available_at",
        ],
    }
    for tier, sources in columns.items():
        decision = table[f"decision_time_{tier}"]
        for source in sources:
            leaked = table[source].notna() & decision.notna() & (table[source] > decision)
            if leaked.any():
                raise AssertionError(f"{source} became available after {tier} decision time.")
        if (decision.notna() & (decision < table["candle_end"])).any():
            raise AssertionError("Decision time precedes the index candle end.")


def summarize_decision_table(table: pd.DataFrame) -> dict[str, Any]:
    """Count prediction timestamps by tier and by exclusion reason."""
    summary: dict[str, Any] = {"total_index_timestamps": int(len(table))}
    for tier in TIERS:
        summary[f"usable_{tier}"] = int(table[f"usable_{tier}"].sum())
        summary[f"superseded_{tier}"] = int(table[f"superseded_{tier}"].sum())
    for column in (
        "index_exclusion_reason",
        "futures_exclusion_reason",
        "oi_exclusion_reason",
        "options_exclusion_reason",
    ):
        counts = table[column].replace("", pd.NA).dropna().value_counts()
        summary[column] = {str(key): int(value) for key, value in counts.items()}
    summary["target_unavailable"] = int(table["target"].isna().sum())
    return summary
