"""Causal NIFTY derivatives features aligned to completed index candles."""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from config.settings import settings

IST = ZoneInfo("Asia/Kolkata")
FIVE_MINUTES = pd.Timedelta(minutes=5)
MAX_STALENESS = pd.Timedelta(
    minutes=settings.derivatives_max_staleness_minutes
)


def _with_timestamp_index(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    data = frame.copy()
    if "timestamp" in data.columns:
        data = data.set_index("timestamp")
    data.index = pd.DatetimeIndex(pd.to_datetime(data.index, errors="raise"))
    if data.index.tz is None:
        data.index = data.index.tz_localize(IST)
    else:
        data.index = data.index.tz_convert(IST)
    data.index.name = "timestamp"
    if data.index.has_duplicates or not data.index.is_monotonic_increasing:
        raise ValueError(f"{name} timestamps must be unique and chronological.")
    return data


def _decision_index(
    candle_index: pd.DatetimeIndex,
    decision_times: pd.Series | None,
) -> pd.DatetimeIndex:
    if decision_times is None:
        return candle_index + FIVE_MINUTES
    decisions = pd.to_datetime(
        decision_times.reindex(candle_index), errors="coerce", utc=True
    )
    decisions = pd.DatetimeIndex(decisions).tz_convert(IST)
    if (decisions < candle_index + FIVE_MINUTES).any():
        raise ValueError("Decision time cannot precede the index candle end.")
    return decisions


def build_futures_features(
    index_candles: pd.DataFrame,
    futures_data: pd.DataFrame,
    decision_times: pd.Series | None = None,
) -> pd.DataFrame:
    """Align futures features only after their recorded availability time.

    By default the decision time is the index candle end. A decision-time policy
    may instead supply one explicit decision time per index candle; the futures
    candle must then have the same timestamp as the index candle.
    """
    candles = _with_timestamp_index(index_candles, "Index candle")
    exact_candle_match = decision_times is not None
    futures = futures_data.copy()
    required = {
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "contract_token",
        "data_available_at",
    }
    missing = required.difference(futures.columns)
    if missing:
        raise ValueError(f"Futures data lacks columns: {sorted(missing)}")
    if futures.empty:
        raise ValueError("Futures data contains no observations.")
    futures = _with_timestamp_index(futures, "Futures")
    if (futures.index.minute % 5 != 0).any() or (futures.index.second != 0).any():
        raise ValueError("Futures timestamps must align to five-minute candle starts.")
    futures["data_available_at"] = pd.to_datetime(
        futures["data_available_at"], errors="coerce", utc=True
    )
    if futures["data_available_at"].isna().any():
        raise ValueError("Futures data_available_at values must be valid timestamps.")
    futures["data_available_at"] = futures["data_available_at"].dt.tz_convert(IST)
    if (futures["data_available_at"] < futures.index + FIVE_MINUTES).any():
        raise ValueError("Futures data cannot be available before its candle is complete.")
    if futures["contract_token"].nunique(dropna=False) != 1:
        raise ValueError("Build futures features for one resolved contract at a time.")
    values = futures[["open", "high", "low", "close", "volume"]].apply(
        pd.to_numeric, errors="coerce"
    )
    if values.isna().any().any() or not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError("Futures OHLCV values must be finite and complete.")
    if (
        (values["volume"] < 0).any()
        or (values["low"] > values["high"]).any()
        or (values["high"] < values[["open", "close"]].max(axis=1)).any()
        or (values["low"] > values[["open", "close"]].min(axis=1)).any()
    ):
        raise ValueError("Futures data contains invalid volume or price range.")

    for column in ("open", "high", "low", "close", "volume"):
        futures[column] = values[column]
    if "open_interest" in futures:
        futures["open_interest"] = pd.to_numeric(futures["open_interest"], errors="coerce")
        if (futures["open_interest"].dropna() < 0).any():
            raise ValueError("Futures open interest cannot be negative.")
        if "oi_data_available_at" in futures:
            oi_available = pd.to_datetime(
                futures["oi_data_available_at"], errors="coerce", utc=True
            ).dt.tz_convert(IST)
            oi_valid = futures["open_interest"].notna()
            if oi_available[oi_valid].isna().any():
                raise ValueError("Futures OI data_available_at values must be valid timestamps.")
            if (oi_available[oi_valid] < futures.index[oi_valid] + FIVE_MINUTES).any():
                raise ValueError("Futures OI cannot be available before its candle is complete.")
            futures["oi_data_available_at"] = oi_available
        else:
            futures["open_interest"] = np.nan
    else:
        futures["open_interest"] = np.nan
    futures["feature_available_at"] = futures["data_available_at"]
    if "oi_data_available_at" in futures and futures["open_interest"].notna().any():
        oi_valid = futures["open_interest"].notna()
        price_available = futures.loc[oi_valid, "data_available_at"]
        oi_available = futures.loc[oi_valid, "oi_data_available_at"]
        futures.loc[oi_valid, "feature_available_at"] = price_available.where(
            price_available >= oi_available,
            oi_available,
        )
    has_open_interest = futures["open_interest"].notna().any()

    blocks = futures.index.to_series().diff().ne(FIVE_MINUTES).cumsum()
    futures["feature_available_at"] = futures.groupby(blocks, sort=False)[
        "feature_available_at"
    ].cummax()
    computed: list[pd.DataFrame] = []
    for _, block in futures.groupby(blocks, sort=False):
        features = pd.DataFrame(index=block.index)
        features["futures_return_1"] = block["close"].pct_change()
        features["futures_range_pct"] = (
            block["high"] - block["low"]
        ).div(block["close"].replace(0, np.nan))
        prior_volume = block["volume"].rolling(20, min_periods=5).mean().shift(1)
        features["futures_volume_relative_20"] = block["volume"].div(
            prior_volume.replace(0, np.nan)
        )
        typical_price = (block["high"] + block["low"] + block["close"]) / 3.0
        volume_by_session = block["volume"].groupby(block.index.date)
        weighted_price = (typical_price * block["volume"]).groupby(block.index.date).cumsum()
        cumulative_volume = volume_by_session.cumsum()
        session_vwap = weighted_price.div(cumulative_volume.replace(0, np.nan))
        features["futures_vwap_distance_pct"] = (
            block["close"] - session_vwap
        ).div(session_vwap.replace(0, np.nan))
        if has_open_interest:
            oi_change = block["open_interest"].diff()
            features["futures_oi_change"] = oi_change
            features["futures_oi_change_pct"] = oi_change.div(
                block["open_interest"].shift(1).replace(0, np.nan)
            )
            price_direction = np.sign(block["close"].pct_change())
            oi_direction = np.sign(oi_change)
            features["futures_price_up_oi_up"] = (
                (price_direction > 0) & (oi_direction > 0)
            ).astype(float).where(oi_direction.notna() & price_direction.notna())
            features["futures_price_down_oi_up"] = (
                (price_direction < 0) & (oi_direction > 0)
            ).astype(float).where(oi_direction.notna() & price_direction.notna())
        computed.append(features)
    feature_frame = pd.concat(computed)
    feature_frame["feature_available_at"] = futures["feature_available_at"]
    left = pd.DataFrame(
        {
            "candle_timestamp": candles.index,
            "decision_time": _decision_index(candles.index, decision_times),
        }
    )
    left = left.dropna(subset=["decision_time"]).sort_values(
        "decision_time", kind="stable"
    )
    right = feature_frame.reset_index().rename(
        columns={"timestamp": "futures_timestamp"}
    ).sort_values("feature_available_at", kind="stable")
    right["futures_candle_completed_at"] = (
        right["futures_timestamp"] + FIVE_MINUTES
    )
    aligned = pd.merge_asof(
        left,
        right,
        left_on="decision_time",
        right_on="feature_available_at",
        direction="backward",
        tolerance=MAX_STALENESS,
    )
    market_age = aligned["decision_time"] - aligned["futures_candle_completed_at"]
    valid_market_age = (
        aligned["futures_candle_completed_at"].notna()
        & market_age.ge(pd.Timedelta(0))
        & market_age.le(MAX_STALENESS)
    )
    if exact_candle_match:
        valid_market_age &= aligned["futures_timestamp"].eq(
            aligned["candle_timestamp"]
        )
    feature_columns = feature_frame.columns.drop("feature_available_at")
    aligned.loc[~valid_market_age, feature_columns] = np.nan
    result = aligned.set_index("candle_timestamp").reindex(candles.index)
    result.index.name = "timestamp"
    return result.reindex(columns=feature_columns).replace([np.inf, -np.inf], np.nan)


def _snapshot_feature_rows(
    snapshots: pd.DataFrame,
    max_staleness: pd.Timedelta,
) -> pd.DataFrame:
    required = {
        "snapshot_id",
        "symbol_token",
        "expiry",
        "strike",
        "option_type",
        "source_timestamp",
        "retrieved_at",
        "capture_completed_at",
        "underlying_price",
        "underlying_source_timestamp",
        "underlying_retrieved_at",
        "open_interest",
        "expected_contract_count",
    }
    missing = required.difference(snapshots.columns)
    if missing:
        raise ValueError(f"Option snapshots lack columns: {sorted(missing)}")
    data = snapshots.copy()
    for column in (
        "source_timestamp",
        "retrieved_at",
        "capture_completed_at",
    ):
        parsed = pd.to_datetime(data[column], errors="coerce", utc=True)
        if parsed.isna().any():
            raise ValueError(f"Option snapshot {column} contains invalid timestamps.")
        data[column] = parsed.dt.tz_convert(IST)
    for column in ("underlying_source_timestamp", "underlying_retrieved_at"):
        parsed = pd.to_datetime(data[column], errors="coerce", utc=True)
        data[column] = parsed.dt.tz_convert(IST)
    if "data_available_at" in data.columns:
        available = pd.to_datetime(data["data_available_at"], errors="coerce", utc=True)
        if available.isna().any():
            raise ValueError("Option snapshot data_available_at contains invalid timestamps.")
        data["data_available_at"] = available.dt.tz_convert(IST)
    else:
        data["data_available_at"] = data["capture_completed_at"]
    data["open_interest"] = pd.to_numeric(data["open_interest"], errors="coerce")
    data["strike"] = pd.to_numeric(data["strike"], errors="coerce")
    data["underlying_price"] = pd.to_numeric(data["underlying_price"], errors="coerce")
    if data[["open_interest", "strike"]].isna().any().any():
        raise ValueError("Option snapshot OI and strike values must be present.")
    if not np.isfinite(data[["open_interest", "strike"]].to_numpy(dtype=float)).all() or (
        data["open_interest"] < 0
    ).any() or (data["strike"] <= 0).any():
        raise ValueError("Option snapshot has invalid OI or strike values.")
    known_underlying = data["underlying_price"].notna()
    if (
        not np.isfinite(
            data.loc[known_underlying, "underlying_price"].to_numpy(dtype=float)
        ).all()
        or (data.loc[known_underlying, "underlying_price"] <= 0).any()
    ):
        raise ValueError("Option snapshot has invalid underlying prices.")
    data["option_type"] = data["option_type"].astype(str).str.upper()
    if not data["option_type"].isin({"CE", "PE"}).all():
        raise ValueError("Option type must be CE or PE.")
    if data.duplicated(["snapshot_id", "symbol_token"]).any():
        raise ValueError("Option snapshot contains duplicate contract records.")

    data["snapshot_time"] = data["data_available_at"]
    data["oi_change"] = np.nan

    feature_rows: list[dict[str, Any]] = []
    snapshot_groups = list(data.groupby("snapshot_id", sort=False))
    snapshot_groups.sort(key=lambda item: item[1]["snapshot_time"].min())
    previous_complete: dict[str, tuple[pd.Timestamp, set[str], pd.DataFrame]] = {}
    for snapshot_id, group in snapshot_groups:
        snapshot_time = group["snapshot_time"].iloc[0]
        capture_times = group["capture_completed_at"].unique()
        availability_times = group["data_available_at"].unique()
        underlying_times = group["underlying_source_timestamp"].unique()
        expiries = group["expiry"].astype(str).unique()
        expected = pd.to_numeric(group["expected_contract_count"], errors="coerce")
        if (
            len(capture_times) != 1
            or len(availability_times) != 1
            or len(underlying_times) != 1
            or len(expiries) != 1
            or group["underlying_price"].isna().any()
            or group["underlying_source_timestamp"].isna().any()
            or group["underlying_retrieved_at"].isna().any()
            or expected.isna().any()
            or expected.nunique() != 1
            or len(group) != int(expected.iloc[0])
        ):
            continue
        if (
            (group["retrieved_at"] > group["capture_completed_at"]).any()
            or (group["underlying_retrieved_at"] > group["capture_completed_at"]).any()
            or (group["data_available_at"] < group["capture_completed_at"]).any()
            or (group["data_available_at"] < group["source_timestamp"]).any()
            or (group["data_available_at"] < group["underlying_source_timestamp"]).any()
            or (group["source_timestamp"] > snapshot_time).any()
            or (snapshot_time - group["source_timestamp"].min() > max_staleness)
            or (snapshot_time - group["underlying_source_timestamp"].iloc[0] > max_staleness)
            or (group["underlying_source_timestamp"] > snapshot_time).any()
        ):
            continue
        calls = group[group["option_type"].eq("CE")]
        puts = group[group["option_type"].eq("PE")]
        if calls.empty or puts.empty:
            continue
        expiry = str(expiries[0])
        token_set = set(group["symbol_token"].astype(str))
        previous = previous_complete.get(expiry)
        if previous is not None:
            previous_time, previous_tokens, previous_group = previous
            interval = snapshot_time - previous_time
            if (
                previous_tokens == token_set
                and interval >= FIVE_MINUTES - pd.Timedelta(minutes=1)
                and interval <= max_staleness + pd.Timedelta(minutes=1)
            ):
                previous_oi = previous_group.set_index(
                    previous_group["symbol_token"].astype(str)
                )["open_interest"]
                data.loc[group.index, "oi_change"] = [
                    float(value) - float(previous_oi[token])
                    for token, value in zip(
                        group["symbol_token"].astype(str),
                        group["open_interest"],
                        strict=True,
                    )
                ]
        previous_complete[expiry] = (snapshot_time, token_set, group.copy())
        group = data.loc[group.index]
        calls = group[group["option_type"].eq("CE")]
        puts = group[group["option_type"].eq("PE")]
        call_total = float(calls["open_interest"].sum())
        put_total = float(puts["open_interest"].sum())
        call_changes = calls["oi_change"]
        put_changes = puts["oi_change"]
        call_peak = calls.sort_values(
            ["open_interest", "strike"], ascending=[False, True], kind="stable"
        ).iloc[0]
        put_peak = puts.sort_values(
            ["open_interest", "strike"], ascending=[False, True], kind="stable"
        ).iloc[0]
        call_top_three = calls.nlargest(3, "open_interest")["open_interest"].sum()
        put_top_three = puts.nlargest(3, "open_interest")["open_interest"].sum()
        feature_rows.append(
            {
                "snapshot_id": snapshot_id,
                "snapshot_time": snapshot_time,
                "source_timestamp_min": group["source_timestamp"].min(),
                "source_timestamp_max": group["source_timestamp"].max(),
                "option_call_oi_total": call_total,
                "option_put_oi_total": put_total,
                "option_oi_pcr": put_total / call_total if call_total > 0 else np.nan,
                "option_call_oi_change": (
                    float(call_changes.sum()) if call_changes.notna().all() else np.nan
                ),
                "option_put_oi_change": (
                    float(put_changes.sum()) if put_changes.notna().all() else np.nan
                ),
                "option_call_oi_wall_strike": float(call_peak["strike"]),
                "option_put_oi_wall_strike": float(put_peak["strike"]),
                "option_call_top3_oi_share": (
                    float(call_top_three / call_total) if call_total > 0 else np.nan
                ),
                "option_put_top3_oi_share": (
                    float(put_top_three / put_total) if put_total > 0 else np.nan
                ),
                "option_underlying_price": float(group["underlying_price"].iloc[0]),
            }
        )
    result = pd.DataFrame(feature_rows)
    if result.empty:
        return result
    result = result.sort_values("snapshot_time", kind="stable")
    if result["snapshot_time"].duplicated().any():
        raise ValueError("Multiple option chain snapshots share the same capture timestamp.")
    return result


def align_options_features(
    index_candles: pd.DataFrame,
    snapshots: pd.DataFrame,
    max_staleness: pd.Timedelta = MAX_STALENESS,
    decision_times: pd.Series | None = None,
) -> pd.DataFrame:
    """Attach the latest complete, non-stale snapshot available at decision time."""
    if max_staleness <= pd.Timedelta(0):
        raise ValueError("max_staleness must be positive.")
    candles = _with_timestamp_index(index_candles, "Index candle")
    if "close" not in candles:
        raise ValueError("Index candles must contain close for strike-distance features.")
    snapshot_features = _snapshot_feature_rows(snapshots, max_staleness)
    result_columns = [
        "option_call_oi_total",
        "option_put_oi_total",
        "option_oi_pcr",
        "option_call_oi_change",
        "option_put_oi_change",
        "option_call_oi_wall_strike",
        "option_put_oi_wall_strike",
        "option_call_top3_oi_share",
        "option_put_top3_oi_share",
        "option_underlying_price",
        "option_distance_to_call_wall",
        "option_underlying_basis_pct",
        "option_distance_to_put_wall",
    ]
    if snapshot_features.empty:
        return pd.DataFrame(np.nan, index=candles.index, columns=result_columns)

    left = pd.DataFrame(
        {
            "candle_timestamp": candles.index,
            "decision_time": _decision_index(candles.index, decision_times),
            "spot_close": pd.to_numeric(candles["close"], errors="coerce").to_numpy(),
        }
    )
    left = left.dropna(subset=["decision_time"]).sort_values(
        "decision_time", kind="stable"
    )
    right = snapshot_features.sort_values("snapshot_time", kind="stable")
    joined = pd.merge_asof(
        left,
        right,
        left_on="decision_time",
        right_on="snapshot_time",
        direction="backward",
        tolerance=max_staleness,
    )
    source_age = joined["decision_time"] - joined["source_timestamp_min"]
    valid = (
        joined["snapshot_time"].notna()
        & source_age.ge(pd.Timedelta(0))
        & source_age.le(max_staleness)
    )
    invalid_columns = [
        column
        for column in snapshot_features.columns
        if column not in {"snapshot_id", "snapshot_time"}
    ]
    joined.loc[~valid, invalid_columns] = np.nan
    joined["option_distance_to_call_wall"] = (
        joined["option_call_oi_wall_strike"] - joined["spot_close"]
    ).div(joined["spot_close"].replace(0, np.nan))
    joined["option_underlying_basis_pct"] = (
        joined["option_underlying_price"] - joined["spot_close"]
    ).div(joined["spot_close"].replace(0, np.nan))
    joined["option_distance_to_put_wall"] = (
        joined["option_put_oi_wall_strike"] - joined["spot_close"]
    ).div(joined["spot_close"].replace(0, np.nan))
    joined = joined.set_index("candle_timestamp")
    return joined.reindex(columns=result_columns).reindex(candles.index).replace(
        [np.inf, -np.inf], np.nan
    )
