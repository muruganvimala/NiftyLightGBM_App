"""Coverage-gated derivatives dataset experiments; never modifies production files."""

from __future__ import annotations

import hashlib
import json
import csv
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from config.settings import settings
from src.angel.derivatives_data import (
    FUTURES_OI_PATH,
    FUTURES_PRICE_PATH,
    OPTIONS_SNAPSHOT_PATH,
    MAX_STALENESS,
    ensure_derivatives_storage_schema,
    _update_quality_report,
)
from src.features.derivatives_features import (
    align_options_features,
    build_futures_features,
)

IST = ZoneInfo("Asia/Kolkata")
MINIMUM_ROWS = 1000
MINIMUM_COVERAGE = 0.80
MINIMUM_FOLD_MACRO_F1_DELTA = 0.01
MAXIMUM_WORST_FOLD_DECLINE = 0.02
MAXIMUM_BRIER_DEGRADATION = 0.01


def _sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_timestamped(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, parse_dates=["timestamp"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="raise")
    if frame["timestamp"].dt.tz is None:
        frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
    else:
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
    return frame


def _read_timestamped_until(path: Path, end: pd.Timestamp) -> pd.DataFrame:
    """Read only raw candle records through the development cutoff."""
    records: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None or "timestamp" not in reader.fieldnames:
            raise ValueError(f"{path.name} is missing the timestamp column.")
        for row in reader:
            timestamp = pd.to_datetime(row["timestamp"], errors="raise")
            if timestamp.tzinfo is None:
                timestamp = timestamp.tz_localize(IST)
            else:
                timestamp = timestamp.tz_convert(IST)
            if timestamp > end:
                break
            records.append(row)
    if not records:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    frame = pd.DataFrame(records)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="raise")
    if frame["timestamp"].dt.tz is None:
        frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
    else:
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
    return frame


def _read_development_rows(
    path: Path,
    total_rows: int | None = None,
) -> tuple[pd.DataFrame, int, dict[str, str]]:
    if total_rows is None:
        total_rows = len(pd.read_csv(path, usecols=["timestamp"]))
    if total_rows < 10:
        raise ValueError("Production dataset metadata reports too few samples.")
    train_end = int(total_rows * 0.70)
    validation_end = int(total_rows * 0.85)
    development_limit = validation_end - 1
    development_source = pd.read_csv(
        path,
        nrows=development_limit,
        parse_dates=["timestamp"],
    )
    development_source["timestamp"] = pd.to_datetime(
        development_source["timestamp"], errors="raise"
    )
    if development_source["timestamp"].dt.tz is None:
        development_source["timestamp"] = development_source["timestamp"].dt.tz_localize(IST)
    else:
        development_source["timestamp"] = development_source["timestamp"].dt.tz_convert(IST)
    if (
        development_source["timestamp"].duplicated().any()
        or not development_source["timestamp"].is_monotonic_increasing
    ):
        raise ValueError("Development timestamps are duplicated or out of order.")
    if "target" not in development_source:
        raise ValueError("Production dataset is missing its target column.")
    development = pd.concat(
        [
            development_source.iloc[: train_end - 1],
            development_source.iloc[train_end + 1 : validation_end - 1],
        ],
        ignore_index=True,
    )
    if development.empty:
        raise ValueError("Chronological train/validation development period is empty.")
    split_ranges = {
        "training_start": development_source["timestamp"].iloc[0].isoformat(),
        "training_end": development_source["timestamp"].iloc[train_end - 2].isoformat(),
        "validation_start": development_source["timestamp"].iloc[train_end + 1].isoformat(),
        "validation_end": development_source["timestamp"].iloc[validation_end - 2].isoformat(),
    }
    return development, total_rows, split_ranges


def _class_distribution(frame: pd.DataFrame) -> dict[str, int]:
    return {
        "DOWN": int(frame["target"].eq(0).sum()),
        "SIDEWAYS": int(frame["target"].eq(1).sum()),
        "UP": int(frame["target"].eq(2).sum()),
    }


def _saved_source_quality(
    development_candles: pd.DataFrame | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    aligned_counts = {
        "development_index_candles": (
            0 if development_candles is None else len(development_candles)
        ),
        "futures_usable_aligned_samples": 0,
        "options_usable_aligned_samples": 0,
        "combined_usable_aligned_samples": 0,
        "test_partition_accessed": False,
    }
    futures_valid_times: set[pd.Timestamp] = set()
    options_valid_times: set[pd.Timestamp] = set()
    if FUTURES_PRICE_PATH.exists():
        futures = _read_timestamped(FUTURES_PRICE_PATH)
        key_columns = ["timestamp", "contract_token"]
        futures["retrieved_at"] = pd.to_datetime(
            futures["retrieved_at"], errors="coerce", utc=True
        ).dt.tz_convert(IST)
        futures["data_available_at"] = pd.to_datetime(
            futures["data_available_at"], errors="coerce", utc=True
        ).dt.tz_convert(IST)
        future_end = futures["timestamp"] + pd.Timedelta(minutes=5)
        available_lag = futures["data_available_at"] - future_end
        availability_invalid = (
            futures["retrieved_at"].isna()
            | futures["data_available_at"].isna()
            | (futures["data_available_at"] < futures["retrieved_at"])
            | (futures["data_available_at"] < future_end)
        )
        missing_ohlcv = int(
            futures[["open", "high", "low", "close", "volume"]].isna().sum().sum()
        )
        invalid_ohlc = int(
            (
                (futures["high"] < futures[["open", "close", "low"]].max(axis=1))
                | (futures["low"] > futures[["open", "close", "high"]].min(axis=1))
                | (futures["volume"] < 0)
            ).sum()
        )
        missing_intervals = 0
        sessions: dict[str, Any] = {}
        for day, group in futures.groupby(futures["timestamp"].dt.date, sort=True):
            gaps = group["timestamp"].diff().dropna()
            missing_intervals += int(
                (gaps.div(pd.Timedelta(minutes=5)).floordiv(1).sub(1).clip(lower=0)).sum()
            )
            sessions[str(day)] = {
                "rows": len(group),
                "first_timestamp": group["timestamp"].min().isoformat(),
                "last_timestamp": group["timestamp"].max().isoformat(),
            }
        out_of_session = int(
            (
                (futures["timestamp"].dt.time < pd.Timestamp("09:15").time())
                | (futures["timestamp"].dt.time > pd.Timestamp("15:30").time())
            ).sum()
        )
        result["futures"] = {
            "rows": len(futures),
            "total_observations": len(futures),
            "date_coverage": {
                "market_start": futures["timestamp"].min().isoformat(),
                "market_end": futures["timestamp"].max().isoformat(),
                "availability_start": futures["data_available_at"].min().isoformat(),
                "availability_end": futures["data_available_at"].max().isoformat(),
            },
            "duplicate_timestamp_contract_keys": int(futures.duplicated(key_columns).sum()),
            "out_of_order": not futures["timestamp"].is_monotonic_increasing,
            "missing_ohlcv_values": missing_ohlcv,
            "missing_required_fields": missing_ohlcv + int(availability_invalid.sum()),
            "invalid_ohlc_or_negative_volume_rows": invalid_ohlc,
            "missing_intraday_intervals_between_records": missing_intervals,
            "stale_observations_at_collection": int(available_lag.gt(MAX_STALENESS).sum()),
            "availability_timestamp_invalid_rows": int(availability_invalid.sum()),
            "outside_regular_session_rows": out_of_session,
            "zero_volume_rows": int(futures["volume"].eq(0).sum()),
            "sessions": sessions,
        }
        if development_candles is not None and not futures.empty:
            oi = (
                _read_timestamped(FUTURES_OI_PATH)
                if FUTURES_OI_PATH.exists()
                else pd.DataFrame()
            )
            for token, contract_rows in futures.groupby("contract_token", sort=False):
                merged = contract_rows.copy()
                if not oi.empty:
                    oi_rows = oi[oi["contract_token"].astype(str).eq(str(token))].copy()
                    oi_rows = oi_rows.rename(
                        columns={"data_available_at": "oi_data_available_at"}
                    )
                    merged = merged.merge(
                        oi_rows[
                            [
                                "timestamp",
                                "contract_token",
                                "open_interest",
                                "oi_data_available_at",
                            ]
                        ],
                        on=["timestamp", "contract_token"],
                        how="left",
                        validate="one_to_one",
                    )
                else:
                    merged["open_interest"] = np.nan
                features = build_futures_features(development_candles, merged)
                complete = np.isfinite(features.to_numpy(dtype=float)).all(axis=1)
                futures_valid_times.update(features.index[complete].tolist())
            aligned_counts["futures_usable_aligned_samples"] = len(futures_valid_times)
    if FUTURES_OI_PATH.exists():
        oi = _read_timestamped(FUTURES_OI_PATH)
        oi_available = pd.to_datetime(
            oi["data_available_at"], errors="coerce", utc=True
        ).dt.tz_convert(IST)
        oi_received = pd.to_datetime(oi["retrieved_at"], errors="coerce", utc=True)
        oi_invalid = (
            oi_available.isna()
            | oi_received.isna()
            | (oi_available < oi_received.dt.tz_convert(IST))
            | (oi_available < oi["timestamp"] + pd.Timedelta(minutes=5))
        )
        result["futures_oi"] = {
            "rows": len(oi),
            "total_observations": len(oi),
            "date_coverage": {
                "market_start": oi["timestamp"].min().isoformat(),
                "market_end": oi["timestamp"].max().isoformat(),
                "availability_start": oi_available.min().isoformat(),
                "availability_end": oi_available.max().isoformat(),
            },
            "duplicate_timestamp_contract_keys": int(
                oi.duplicated(["timestamp", "contract_token"]).sum()
            ),
            "missing_oi_values": int(oi["open_interest"].isna().sum()),
            "negative_oi_values": int((oi["open_interest"] < 0).sum()),
            "missing_required_fields": int(oi["open_interest"].isna().sum()),
            "stale_observations_at_collection": int(
                (oi_available - (oi["timestamp"] + pd.Timedelta(minutes=5)))
                .gt(MAX_STALENESS)
                .sum()
            ),
            "availability_timestamp_invalid_rows": int(oi_invalid.sum()),
        }
    if OPTIONS_SNAPSHOT_PATH.exists():
        options = pd.read_csv(OPTIONS_SNAPSHOT_PATH)
        source = pd.to_datetime(options["source_timestamp"], errors="raise", utc=True)
        retrieved = pd.to_datetime(options["retrieved_at"], errors="raise", utc=True)
        completed = pd.to_datetime(options["capture_completed_at"], errors="raise", utc=True)
        available = pd.to_datetime(
            options["data_available_at"], errors="coerce", utc=True
        )
        underlying_source = pd.to_datetime(
            options["underlying_source_timestamp"], errors="coerce", utc=True
        )
        underlying_retrieved = pd.to_datetime(
            options["underlying_retrieved_at"], errors="coerce", utc=True
        )
        options["source_timestamp"] = source
        options["retrieved_at"] = retrieved
        options["capture_completed_at"] = completed
        age_seconds = (completed - source).dt.total_seconds()
        partial_snapshots = []
        for snapshot_id, group in options.groupby("snapshot_id"):
            expected = pd.to_numeric(group["expected_contract_count"], errors="coerce")
            if expected.isna().any() or expected.nunique() != 1 or len(group) != int(expected.iloc[0]):
                partial_snapshots.append(str(snapshot_id))
        availability_by_snapshot: dict[str, str] = {}
        stale_snapshot_ids: list[str] = []
        stale_rows = int((age_seconds > MAX_STALENESS.total_seconds()).sum())
        availability_invalid = (
            available.isna()
            | (available < completed)
            | (available < source)
            | (source > completed)
            | (available < underlying_source).fillna(False)
            | (underlying_source > completed).fillna(False)
        )
        underlying_timestamp_invalid = (
            underlying_source.isna()
            | underlying_retrieved.isna()
            | (underlying_retrieved > completed)
        )
        for snapshot_id, group in options.groupby("snapshot_id"):
            group_available = available.loc[group.index]
            if group_available.notna().all() and group_available.nunique() == 1:
                availability_by_snapshot[str(snapshot_id)] = (
                    group_available.iloc[0].tz_convert(IST).isoformat()
                )
            if (
                (completed.loc[group.index] - source.loc[group.index])
                .gt(MAX_STALENESS)
                .any()
                or (completed.loc[group.index] - underlying_source.loc[group.index])
                .gt(MAX_STALENESS)
                .any()
            ):
                stale_snapshot_ids.append(str(snapshot_id))
        missing_fields = int(
            options[
                [
                    "open_interest",
                    "strike",
                    "trade_volume",
                    "underlying_price",
                    "change_in_open_interest",
                ]
            ].isna().sum().sum()
        )
        missing_fields += int(
            underlying_source.isna().sum() + underlying_retrieved.isna().sum()
        )
        interval_seconds = settings.derivatives_collection_interval_minutes * 60
        missing_snapshot_intervals = 0
        snapshot_times = (
            options[["snapshot_id", "capture_completed_at"]]
            .drop_duplicates()
            .sort_values("capture_completed_at", kind="stable")
        )
        if not snapshot_times.empty:
            snapshot_times["capture_day"] = snapshot_times["capture_completed_at"].dt.date
            for _, day_group in snapshot_times.groupby("capture_day", sort=True):
                gaps = day_group["capture_completed_at"].diff().dropna().dt.total_seconds()
                missing_snapshot_intervals += int(
                    sum(max(0, int(np.ceil(gap / interval_seconds)) - 1) for gap in gaps)
                )
        result["options"] = {
            "rows": len(options),
            "total_observations": len(options),
            "snapshot_count": int(options["snapshot_id"].nunique()),
            "date_coverage": {
                "market_start": source.min().tz_convert(IST).isoformat(),
                "market_end": source.max().tz_convert(IST).isoformat(),
                "availability_start": available.min().tz_convert(IST).isoformat(),
                "availability_end": available.max().tz_convert(IST).isoformat(),
            },
            "availability_timestamp_present": "data_available_at" in options,
            "duplicate_snapshot_tokens": int(
                options.duplicated(["snapshot_id", "symbol_token"]).sum()
            ),
            "partial_snapshots": partial_snapshots,
            "missing_oi_or_strike_values": int(
                options[["open_interest", "strike"]].isna().sum().sum()
            ),
            "missing_required_fields": missing_fields,
            "underlying_timestamp_invalid_rows": int(
                underlying_timestamp_invalid.sum()
            ),
            "missing_expected_snapshot_intervals": missing_snapshot_intervals,
            "negative_oi_values": int((pd.to_numeric(options["open_interest"]) < 0).sum()),
            "feed_timestamp_after_request_return_rows": int((source > retrieved).sum()),
            "future_market_timestamps_after_capture": int(
                ((source > completed) | (underlying_source > completed)).sum()
            ),
            "stale_observation_rows_at_capture": stale_rows,
            "stale_snapshots": stale_snapshot_ids,
            "availability_timestamp_invalid_rows": int(availability_invalid.sum()),
            "conservative_data_available_at_by_snapshot": availability_by_snapshot,
            "capture_intervals_assessable": options["snapshot_id"].nunique() > 1,
        }
        if development_candles is not None:
            required_option_fields = {
                "underlying_price",
                "underlying_source_timestamp",
                "underlying_retrieved_at",
                "change_in_open_interest",
            }
            if required_option_fields.issubset(options.columns):
                option_features = align_options_features(development_candles, options)
                complete = np.isfinite(option_features.to_numpy(dtype=float)).all(axis=1)
                aligned_counts["options_usable_aligned_samples"] = int(complete.sum())
                options_valid_times = set(option_features.index[complete].tolist())
    if "futures" not in result:
        result["futures"] = {
            "rows": 0,
            "total_observations": 0,
            "missing_required_fields": 0,
            "status": "unavailable",
        }
    if "options" not in result:
        result["options"] = {
            "rows": 0,
            "snapshot_count": 0,
            "total_observations": 0,
            "missing_required_fields": 0,
            "status": "unavailable",
        }
    if development_candles is not None:
        aligned_counts["combined_usable_aligned_samples"] = len(
            futures_valid_times.intersection(options_valid_times)
        )
    result["development_alignment"] = aligned_counts
    _update_quality_report("source_quality_audit", result)
    return result


def run_derivatives_coverage_audit() -> dict[str, Any]:
    """Create isolated derivative-only dataset copies and report experiment eligibility."""
    processed_path = settings.processed_dir / "nifty_ml_dataset.csv"
    raw_path = settings.raw_candles_path
    schema_path = settings.models_dir / "nifty_feature_schema.json"
    training_report_path = settings.reports_dir / "nifty_training_report.json"
    production_paths = {
        "processed_dataset": processed_path,
        "raw_candles": raw_path,
        "model": settings.model_path,
        "feature_schema": schema_path,
        "training_report": training_report_path,
    }
    before_hashes = {name: _sha256(path) for name, path in production_paths.items()}
    if not processed_path.exists() or not raw_path.exists():
        raise FileNotFoundError("The production processed dataset and raw candles are required.")

    dataset_quality_path = settings.reports_dir / "nifty_ml_dataset_quality.json"
    if not dataset_quality_path.exists():
        raise FileNotFoundError(
            "The processed dataset quality metadata is required to avoid reading test rows."
        )
    dataset_quality = json.loads(dataset_quality_path.read_text(encoding="utf-8"))
    total_samples = int(dataset_quality["usable_sample_count"])
    development, total_rows, split_ranges = _read_development_rows(
        processed_path,
        total_rows=total_samples,
    )
    train_end = int(total_rows * 0.70)
    validation_end = int(total_rows * 0.85)
    development_limit = validation_end - 1
    baseline_indexed = development.set_index("timestamp")
    raw_candles = _read_timestamped_until(
        raw_path,
        baseline_indexed.index.max(),
    ).set_index("timestamp")
    candles = raw_candles.loc[
        raw_candles.index.isin(baseline_indexed.index)
    ].copy()
    availability_migration = ensure_derivatives_storage_schema()
    source_quality = _saved_source_quality(candles)

    stamp = datetime.now(IST).strftime("%Y%m%d-%H%M%S")
    artifact_root = settings.root_dir / "experiments" / "derivatives" / stamp
    datasets_root = artifact_root / "datasets"
    candidate_sets: dict[str, pd.DataFrame] = {}
    coverage: dict[str, Any] = {}

    if FUTURES_PRICE_PATH.exists():
        futures = _read_timestamped(FUTURES_PRICE_PATH)
        futures = futures[
            futures["timestamp"].le(baseline_indexed.index.max())
        ].copy()
        if FUTURES_OI_PATH.exists():
            oi = _read_timestamped(FUTURES_OI_PATH)
            oi = oi[oi["timestamp"].le(baseline_indexed.index.max())]
            oi = oi.rename(columns={"data_available_at": "oi_data_available_at"})
            futures = futures.merge(
                oi[
                    [
                        "timestamp",
                        "contract_token",
                        "open_interest",
                        "oi_data_available_at",
                    ]
                ],
                on=["timestamp", "contract_token"],
                how="left",
                validate="one_to_one",
            )
        else:
            futures["open_interest"] = np.nan
        tokens = futures["contract_token"].astype(str).unique()
        if len(tokens) == 1:
            futures_features = build_futures_features(candles, futures)
            aligned = baseline_indexed.join(futures_features, how="left")
            derivative_columns = list(futures_features.columns)
            valid = np.isfinite(aligned[derivative_columns].to_numpy(dtype=float)).all(axis=1)
            candidate_sets["baseline_plus_futures"] = aligned.loc[valid].copy()
            coverage["futures"] = {
                "contract_tokens": tokens.tolist(),
                "rows_with_complete_features": int(valid.sum()),
                "baseline_rows": len(baseline_indexed),
                "coverage_fraction": float(valid.mean()) if len(valid) else 0.0,
                "feature_columns": derivative_columns,
                "continuous_roll_series": False,
            }
        elif len(tokens) > 1:
            coverage["futures"] = {
                "status": "blocked",
                "reason": "Multiple contract tokens are present without an explicit roll schedule.",
                "contract_tokens": tokens.tolist(),
                "rows_with_complete_features": 0,
                "baseline_rows": len(baseline_indexed),
                "coverage_fraction": 0.0,
            }
        else:
            coverage["futures"] = {
                "status": "unavailable",
                "reason": "No futures contract history overlaps the train/validation development period.",
                "contract_tokens": [],
                "rows_with_complete_features": 0,
                "baseline_rows": len(baseline_indexed),
                "coverage_fraction": 0.0,
            }
    else:
        coverage["futures"] = {
            "status": "unavailable",
            "reason": "No futures candles have been collected.",
            "rows_with_complete_features": 0,
            "baseline_rows": len(baseline_indexed),
            "coverage_fraction": 0.0,
        }

    if OPTIONS_SNAPSHOT_PATH.exists():
        snapshots = pd.read_csv(OPTIONS_SNAPSHOT_PATH)
        options_features = align_options_features(candles, snapshots)
        aligned = baseline_indexed.join(options_features, how="left")
        derivative_columns = list(options_features.columns)
        valid = np.isfinite(aligned[derivative_columns].to_numpy(dtype=float)).all(axis=1)
        candidate_sets["baseline_plus_options"] = aligned.loc[valid].copy()
        coverage["options"] = {
            "status": (
                "ready_for_data"
                if valid.any()
                else "no_development_overlap"
            ),
            "reason": (
                None
                if valid.any()
                else "Options snapshots do not precede any train/validation candle decision time."
            ),
            "snapshot_rows": len(snapshots),
            "snapshot_count": int(snapshots["snapshot_id"].nunique()),
            "rows_with_complete_features": int(valid.sum()),
            "baseline_rows": len(baseline_indexed),
            "coverage_fraction": float(valid.mean()) if len(valid) else 0.0,
            "historical_chain_available": False,
        }
    else:
        coverage["options"] = {
            "status": "unavailable",
            "reason": "No complete options-chain snapshots have been collected.",
            "rows_with_complete_features": 0,
            "baseline_rows": len(baseline_indexed),
            "coverage_fraction": 0.0,
            "historical_chain_available": False,
        }

    if {"baseline_plus_futures", "baseline_plus_options"}.issubset(candidate_sets):
        futures_frame = candidate_sets["baseline_plus_futures"]
        options_frame = candidate_sets["baseline_plus_options"]
        common = futures_frame.index.intersection(options_frame.index)
        candidate_sets["baseline_plus_futures_and_options"] = (
            baseline_indexed.join(
                futures_frame.drop(columns=["target"], errors="ignore").filter(
                    regex="^futures_"
                ),
                how="left",
            )
            .join(
                options_frame.drop(columns=["target"], errors="ignore").filter(
                    regex="^option_"
                ),
                how="left",
            )
            .loc[common]
            .copy()
        )

    dataset_results: dict[str, Any] = {}
    for name, frame in candidate_sets.items():
        derivative_columns = [column for column in frame if column.startswith(("futures_", "option_"))]
        if not derivative_columns:
            continue
        valid = np.isfinite(frame[derivative_columns].to_numpy(dtype=float)).all(axis=1)
        complete = frame.loc[valid].copy()
        if complete.empty:
            dataset_results[name] = {
                "status": "not_generated",
                "rows": 0,
                "reason": "No rows have complete, time-aligned derivative features.",
            }
            continue
        datasets_root.mkdir(parents=True, exist_ok=True)
        output_path = datasets_root / f"{name}.csv"
        complete.reset_index().to_csv(output_path, index=False)
        fraction = len(complete) / len(baseline_indexed)
        eligible = len(complete) >= MINIMUM_ROWS and fraction >= MINIMUM_COVERAGE
        dataset_results[name] = {
            "status": "generated",
            "path": str(output_path),
            "rows": len(complete),
            "coverage_fraction": fraction,
            "class_distribution": _class_distribution(complete),
            "eligible_for_validation_experiment": eligible,
            "selection_criteria": {
                "minimum_rows": MINIMUM_ROWS,
                "minimum_coverage_fraction": MINIMUM_COVERAGE,
                "minimum_mean_walk_forward_macro_f1_delta": MINIMUM_FOLD_MACRO_F1_DELTA,
                "maximum_worst_fold_macro_f1_decline": MAXIMUM_WORST_FOLD_DECLINE,
                "maximum_multiclass_brier_degradation": MAXIMUM_BRIER_DEGRADATION,
            },
        }
    dataset_results.setdefault(
        "baseline_only",
        {
            "status": "existing_production_baseline",
            "rows": len(baseline_indexed),
            "model_retrained": False,
        },
    )
    for variant, reason in (
        (
            "baseline_plus_futures",
            coverage["futures"].get("reason", "No complete futures feature rows are available."),
        ),
        (
            "baseline_plus_options",
            coverage["options"].get("reason", "No complete options feature rows are available."),
        ),
        (
            "baseline_plus_futures_and_options",
            "The futures and options variants have no common complete train/validation samples.",
        ),
    ):
        dataset_results.setdefault(
            variant,
            {"status": "not_generated", "rows": 0, "reason": reason},
        )

    after_hashes = {name: _sha256(path) for name, path in production_paths.items()}
    production_preserved = before_hashes == after_hashes
    if not production_preserved:
        raise RuntimeError("A production artifact changed during the derivatives coverage audit.")
    eligible_sets = [
        name
        for name, result in dataset_results.items()
        if result.get("eligible_for_validation_experiment")
    ]
    report: dict[str, Any] = {
        "created_at": datetime.now(IST).isoformat(),
        "status": "validation_not_run",
        "reason": (
            "No derivative variant met the predeclared sample-count and coverage gates."
            if not eligible_sets
            else "Coverage is sufficient for a separately approved validation run; no model was trained by this audit."
        ),
        "experiment_variants": [
            "baseline_only",
            "baseline_plus_futures",
            "baseline_plus_options",
            "baseline_plus_futures_and_options",
        ],
        "coverage": coverage,
        "source_data_quality": source_quality,
        "storage_schema_migration": availability_migration,
        "datasets": dataset_results,
        "candidate_training_performed": False,
        "test_partition_evaluated": False,
        "test_labels_or_processed_features_read": False,
        "development_rows": len(baseline_indexed),
        "development_split": {
            "training_rows_after_purge": train_end - 1,
            "validation_rows_after_purge": validation_end - train_end - 2,
            "development_start": baseline_indexed.index.min().isoformat(),
            "development_end": baseline_indexed.index.max().isoformat(),
            "purged_training_range": split_ranges,
            "first_unread_row_index": development_limit,
            "test_labels_or_processed_features_read": False,
        },
        "production_rows_from_dataset_metadata": total_rows,
        "processed_test_rows_loaded": 0,
        "raw_candles_loaded_after_development_cutoff": False,
        "predeclared_selection_criteria": {
            "minimum_candidate_rows": MINIMUM_ROWS,
            "minimum_development_coverage_fraction": MINIMUM_COVERAGE,
            "minimum_mean_walk_forward_macro_f1_delta": MINIMUM_FOLD_MACRO_F1_DELTA,
            "maximum_worst_fold_macro_f1_decline": MAXIMUM_WORST_FOLD_DECLINE,
            "maximum_multiclass_brier_degradation": MAXIMUM_BRIER_DEGRADATION,
        },
        "production_preserved": production_preserved,
        "production_sha256_before": before_hashes,
        "production_sha256_after": after_hashes,
        "artifacts": {
            "artifact_root": str(artifact_root),
            "datasets_dir": str(datasets_root) if datasets_root.exists() else None,
        },
        "known_limitation": (
            "NIFTY futures/OI histories are contract-specific and SmartAPI does not expose a documented "
            "continuous roll history. FULL options quotes are current snapshots, not a historical options-chain archive."
        ),
    }
    artifact_root.mkdir(parents=True, exist_ok=True)
    report_path = artifact_root / "experiment_report.json"
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    return report
