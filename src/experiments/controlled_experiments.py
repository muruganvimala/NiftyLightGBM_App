"""Run controlled LightGBM experiments without modifying production artifacts."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
)

from config.settings import settings
from src.training.model_manager import ModelManager

IST = ZoneInfo("Asia/Kolkata")
CLASS_NAMES = ("DOWN", "SIDEWAYS", "UP")
CLASS_IDS = (0, 1, 2)
EARLY_STOPPING_ROUNDS = 50
CORRELATION_LIMIT = 0.95
TOP_FEATURE_COUNT = 30


def _json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, Path):
        return str(value)
    return value


def _metrics(y_true: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    predictions = probabilities.argmax(axis=1)
    report = classification_report(
        y_true,
        predictions,
        labels=list(CLASS_IDS),
        target_names=list(CLASS_NAMES),
        zero_division=0,
        output_dict=True,
    )
    one_hot = np.eye(3)[y_true]
    return {
        "accuracy": float(accuracy_score(y_true, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, predictions)),
        "macro_f1": float(f1_score(y_true, predictions, labels=list(CLASS_IDS), average="macro", zero_division=0)),
        "weighted_f1": float(f1_score(y_true, predictions, labels=list(CLASS_IDS), average="weighted", zero_division=0)),
        "class_metrics": {
            name: {
                "precision": float(report[name]["precision"]),
                "recall": float(report[name]["recall"]),
                "f1": float(report[name]["f1-score"]),
                "support": int(report[name]["support"]),
            }
            for name in CLASS_NAMES
        },
        "multiclass_log_loss": float(log_loss(y_true, probabilities, labels=list(CLASS_IDS))),
        "multiclass_brier_score": float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1))),
        "confusion_matrix": confusion_matrix(y_true, predictions, labels=list(CLASS_IDS)).tolist(),
        "class_labels": list(CLASS_NAMES),
    }


def _validation_baselines(
    train: pd.DataFrame,
    validation: pd.DataFrame,
    threshold: float,
) -> dict[str, Any]:
    y_true = validation["target"].to_numpy(dtype=int)
    majority = int(np.bincount(train["target"].to_numpy(dtype=int), minlength=3).argmax())
    majority_predictions = np.full(len(validation), majority, dtype=int)
    previous_predictions = np.ones(len(validation), dtype=int)
    previous_returns = validation["previous_candle_return"].to_numpy(dtype=float)
    previous_predictions[previous_returns > threshold] = 2
    previous_predictions[previous_returns < -threshold] = 0
    return {
        "majority_class": _metrics(y_true, np.eye(3)[majority_predictions]),
        "previous_candle_direction": _metrics(y_true, np.eye(3)[previous_predictions]),
    }


def _class_distribution(y: pd.Series) -> dict[str, dict[str, float | int]]:
    result: dict[str, dict[str, float | int]] = {}
    for class_id, name in enumerate(CLASS_NAMES):
        count = int((y == class_id).sum())
        result[name] = {
            "count": count,
            "percentage": float(100 * count / len(y)) if len(y) else 0.0,
        }
    return result


def _load_and_validate(
    processed_path: Path,
    raw_path: Path,
    schema_path: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str], dict[str, str]]:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    feature_names = schema["feature_names"]
    if len(feature_names) != 75 or schema.get("target_column") != "target":
        raise ValueError("The saved production schema must define 75 features and target.")
    if schema.get("class_mapping") != {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"}:
        raise ValueError("Production class mapping differs from 0=DOWN, 1=SIDEWAYS, 2=UP.")

    dataset = pd.read_csv(processed_path, parse_dates=["timestamp"])
    expected_columns = ["timestamp", *feature_names, "target"]
    if dataset.columns.tolist() != expected_columns:
        raise ValueError("Processed dataset columns/order do not match the saved feature schema.")
    if dataset["timestamp"].isna().any() or dataset["timestamp"].duplicated().any():
        raise ValueError("Dataset timestamps are missing or duplicated.")
    dataset["timestamp"] = dataset["timestamp"].dt.tz_convert(IST)
    if not dataset["timestamp"].is_monotonic_increasing:
        raise ValueError("Dataset timestamps are not chronological.")
    if dataset[feature_names].isna().any().any():
        raise ValueError("Dataset contains missing feature values.")
    numeric = dataset[feature_names].to_numpy(dtype=float)
    if not np.isfinite(numeric).all():
        raise ValueError("Dataset contains non-finite features.")
    if set(dataset["target"].unique()) != set(CLASS_IDS):
        raise ValueError("Dataset must contain all and only target classes 0, 1, and 2.")
    if dataset["target"].isna().any():
        raise ValueError("Dataset contains missing target values.")

    candles = pd.read_csv(raw_path, usecols=["timestamp", "close"], parse_dates=["timestamp"])
    candles["timestamp"] = candles["timestamp"].dt.tz_convert(IST)
    if candles["timestamp"].duplicated().any() or not candles["timestamp"].is_monotonic_increasing:
        raise ValueError("Raw candle timestamps are not unique and chronological.")
    hashes = {
        "processed_dataset_sha256": _sha256(processed_path),
        "raw_candles_sha256": _sha256(raw_path),
        "production_model_sha256": _sha256(settings.model_path),
        "feature_schema_sha256": _sha256(schema_path),
    }
    return dataset, candles.set_index("timestamp"), feature_names, hashes


def _labels_from_closes(candles: pd.DataFrame, threshold: float) -> pd.Series:
    returns = candles["close"].shift(-1).div(candles["close"]).sub(1)
    timestamps = candles.index
    valid_next = pd.Series(
        np.r_[timestamps[1:] - timestamps[:-1] == pd.Timedelta(minutes=5), False],
        index=timestamps,
    )
    returns = returns.where(valid_next)
    labels = pd.Series(pd.NA, index=timestamps, dtype="Int64", name="target")
    labels.loc[returns < -threshold] = 0
    labels.loc[returns.abs() <= threshold] = 1
    labels.loc[returns > threshold] = 2
    return labels


def _chronological_partitions(
    dataset: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Match the established purged 70/15/15 partition without reading test labels."""
    train_end = int(len(dataset) * 0.70)
    validation_end = int(len(dataset) * 0.85)
    train = dataset.iloc[: train_end - 1].copy()
    validation = dataset.iloc[train_end + 1 : validation_end - 1].copy()
    return train, validation, validation_end + 1


def _feature_sets(
    train: pd.DataFrame,
    feature_names: list[str],
    importance_path: Path,
) -> tuple[dict[str, list[str]], dict[str, Any]]:
    importance = pd.read_csv(importance_path).set_index("feature")
    if set(importance.index) != set(feature_names):
        raise ValueError("Saved feature importance does not match the 75-feature schema.")
    order = importance.reindex(feature_names)["gain"].sort_values(ascending=False, kind="stable").index.tolist()
    correlation = train[feature_names].corr().abs()
    selected: list[str] = []
    correlated_pairs: list[dict[str, Any]] = []
    for feature in order:
        conflicts = [kept for kept in selected if correlation.loc[feature, kept] >= CORRELATION_LIMIT]
        for kept in conflicts:
            correlated_pairs.append(
                {
                    "feature_a": kept,
                    "feature_b": feature,
                    "absolute_correlation": float(correlation.loc[feature, kept]),
                    "kept_by_training_importance": kept,
                    "removed": feature,
                }
            )
        if not conflicts:
            selected.append(feature)
    zero_importance = importance[
        (importance["gain"] == 0) & (importance["split"] == 0)
    ].index.tolist()
    gain_ranking = importance.sort_values("gain", ascending=False, kind="stable")
    split_ranking = importance.sort_values(
        ["split", "gain"], ascending=[False, False], kind="stable"
    )
    return (
        {
            "original_75": list(feature_names),
            "correlation_reduced": selected,
            "top_30_gain": order[:TOP_FEATURE_COUNT],
        },
        {
            "correlation_method": "absolute Pearson correlation on training partition only",
            "correlation_threshold": CORRELATION_LIMIT,
            "correlated_pairs_removed": correlated_pairs,
            "zero_gain_and_split_features": zero_importance,
            "top_20_by_gain": [
                {"feature": feature, "gain": float(importance.loc[feature, "gain"])}
                for feature in gain_ranking.head(20).index
            ],
            "top_20_by_split": [
                {"feature": feature, "split": int(importance.loc[feature, "split"])}
                for feature in split_ranking.head(20).index
            ],
            "importance_ranking_source": str(importance_path),
        },
    )


def _baseline_parameters(class_weight: Any = "balanced") -> dict[str, Any]:
    return {
        "objective": "multiclass",
        "num_class": 3,
        "n_estimators": 1000,
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": -1,
        "min_child_samples": 30,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 5,
        "subsample_freq": 5,
        "reg_alpha": 0.0,
        "reg_lambda": 2.0,
        "min_split_gain": 0.0,
        "class_weight": class_weight,
        "random_state": settings.random_state,
        "n_jobs": -1,
        "verbosity": -1,
    }


def _fit_model(
    train: pd.DataFrame,
    validation: pd.DataFrame,
    feature_names: list[str],
    parameters: dict[str, Any],
) -> lgb.LGBMClassifier:
    model = lgb.LGBMClassifier(**parameters)
    model.fit(
        train[feature_names],
        train["target"].to_numpy(dtype=int),
        eval_set=[(validation[feature_names], validation["target"].to_numpy(dtype=int))],
        eval_metric="multi_logloss",
        callbacks=[lgb.early_stopping(EARLY_STOPPING_ROUNDS, verbose=False)],
    )
    return model


def _write_prediction_rows(
    path: Path,
    timestamps: pd.Series,
    y_true: np.ndarray,
    probabilities: np.ndarray,
) -> None:
    prediction = probabilities.argmax(axis=1)
    frame = pd.DataFrame(
        {
            "timestamp": timestamps.to_numpy(),
            "actual": y_true,
            "prediction": prediction,
            "prob_down": probabilities[:, 0],
            "prob_sideways": probabilities[:, 1],
            "prob_up": probabilities[:, 2],
        }
    )
    frame.to_csv(path, index=False)


def _save_experiment(
    folder: Path,
    model: lgb.LGBMClassifier,
    feature_names: list[str],
    config: dict[str, Any],
    metrics: dict[str, Any],
    baselines: dict[str, Any],
    validation: pd.DataFrame,
    probabilities: np.ndarray,
    dataset_hash: str,
    target_hash: str,
    threshold: float,
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    model_path = folder / "model.joblib"
    ModelManager(model_path).save(model, feature_names, list(CLASS_IDS))
    importance = pd.DataFrame(
        {
            "feature": feature_names,
            "gain": model.booster_.feature_importance(importance_type="gain"),
            "split": model.booster_.feature_importance(importance_type="split"),
        }
    ).sort_values(["gain", "feature"], ascending=[False, True])
    importance.to_csv(folder / "feature_importance.csv", index=False)
    _json_write(folder / "config.json", _json_safe(config))
    _json_write(
        folder / "metrics.json",
        {"candidate": metrics, "baselines": baselines},
    )
    _json_write(
        folder / "dataset_manifest.json",
        {
            "source_processed_dataset_sha256": dataset_hash,
            "experiment_targets_sha256": target_hash,
            "target_threshold": threshold,
            "feature_count": len(feature_names),
            "feature_names": feature_names,
            "class_mapping": {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"},
            "validation_rows": len(validation),
            "validation_first": validation["timestamp"].iloc[0].isoformat(),
            "validation_last": validation["timestamp"].iloc[-1].isoformat(),
        },
    )
    _write_prediction_rows(
        folder / "validation_predictions.csv",
        validation["timestamp"],
        validation["target"].to_numpy(dtype=int),
        probabilities,
    )


class _OneVsRestCalibrator:
    def __init__(self, method: str) -> None:
        self.method = method
        self.estimators: list[Any] = []

    def fit(self, probabilities: np.ndarray, y_true: np.ndarray) -> "_OneVsRestCalibrator":
        self.estimators = []
        for class_id in CLASS_IDS:
            target = (y_true == class_id).astype(int)
            if self.method == "sigmoid":
                clipped = np.clip(probabilities[:, class_id], 1e-8, 1 - 1e-8)
                logits = np.log(clipped / (1 - clipped)).reshape(-1, 1)
                estimator = LogisticRegression(C=1e6, solver="lbfgs", random_state=settings.random_state)
                estimator.fit(logits, target)
            elif self.method == "isotonic":
                estimator = IsotonicRegression(out_of_bounds="clip")
                estimator.fit(probabilities[:, class_id], target)
            else:
                raise ValueError(f"Unknown calibration method: {self.method}")
            self.estimators.append(estimator)
        return self

    def predict_proba(self, probabilities: np.ndarray) -> np.ndarray:
        calibrated = np.zeros_like(probabilities, dtype=float)
        for class_id, estimator in enumerate(self.estimators):
            if self.method == "sigmoid":
                clipped = np.clip(probabilities[:, class_id], 1e-8, 1 - 1e-8)
                logits = np.log(clipped / (1 - clipped)).reshape(-1, 1)
                calibrated[:, class_id] = estimator.predict_proba(logits)[:, 1]
            else:
                calibrated[:, class_id] = estimator.predict(probabilities[:, class_id])
        row_sums = calibrated.sum(axis=1)
        if np.any(row_sums <= 0):
            raise ValueError("Calibration produced a zero-sum multiclass probability row.")
        return calibrated / row_sums[:, None]


def _run_calibration(
    folder: Path,
    train: pd.DataFrame,
    validation: pd.DataFrame,
    feature_names: list[str],
    dataset_hash: str,
) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    calibration_end = int(len(validation) * (2 / 3))
    calibration = validation.iloc[:calibration_end]
    holdout = validation.iloc[calibration_end:]
    if len(calibration) < 1000:
        raise ValueError("Isotonic calibration requires at least 1,000 chronological calibration samples.")
    parameters = _baseline_parameters()
    parameters["n_estimators"] = 46
    parameters.pop("subsample_freq", None)
    model = lgb.LGBMClassifier(**parameters)
    model.fit(train[feature_names], train["target"].to_numpy(dtype=int))
    calibration_probabilities = model.predict_proba(calibration[feature_names])
    holdout_probabilities = model.predict_proba(holdout[feature_names])
    y_calibration = calibration["target"].to_numpy(dtype=int)
    y_holdout = holdout["target"].to_numpy(dtype=int)
    results: dict[str, Any] = {
        "calibration_rows": len(calibration),
        "calibration_first": calibration["timestamp"].iloc[0].isoformat(),
        "calibration_last": calibration["timestamp"].iloc[-1].isoformat(),
        "holdout_rows": len(holdout),
        "holdout_first": holdout["timestamp"].iloc[0].isoformat(),
        "holdout_last": holdout["timestamp"].iloc[-1].isoformat(),
        "models_fit_on": "original training partition only",
        "calibrators_fit_on": "first two thirds of original validation partition only",
        "holdout_metrics": {"uncalibrated": _metrics(y_holdout, holdout_probabilities)},
        "holdout_baselines": _validation_baselines(
            train, holdout, settings.sideways_threshold
        ),
        "reliability": {"uncalibrated": _reliability(y_holdout, holdout_probabilities)},
    }
    np.savez_compressed(
        folder / "calibration_validation_probabilities.npz",
        y_calibration=y_calibration,
        calibration_probabilities=calibration_probabilities,
        y_holdout=y_holdout,
        holdout_probabilities=holdout_probabilities,
    )
    for method in ("sigmoid", "isotonic"):
        calibrator = _OneVsRestCalibrator(method).fit(calibration_probabilities, y_calibration)
        calibrated = calibrator.predict_proba(holdout_probabilities)
        results["holdout_metrics"][method] = _metrics(y_holdout, calibrated)
        joblib.dump(
            {"model": model, "calibrator": calibrator, "feature_names": feature_names, "classes": list(CLASS_IDS)},
            folder / f"{method}_calibrated_bundle.joblib",
        )
        _write_prediction_rows(
            folder / f"{method}_holdout_predictions.csv",
            holdout["timestamp"],
            y_holdout,
            calibrated,
        )
        results["reliability"][method] = _reliability(y_holdout, calibrated)
    _json_write(folder / "calibration_metrics.json", results)
    _json_write(
        folder / "dataset_manifest.json",
        {
            "source_processed_dataset_sha256": dataset_hash,
            "feature_names": feature_names,
            "class_mapping": {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"},
            "calibration_and_holdout_are_chronological": True,
        },
    )
    return results


def _reliability(y_true: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    result: dict[str, Any] = {}
    edges = np.linspace(0.0, 1.0, 11)
    for class_id, name in enumerate(CLASS_NAMES):
        rows = []
        for lower, upper in zip(edges[:-1], edges[1:], strict=True):
            mask = (probabilities[:, class_id] >= lower) & (
                probabilities[:, class_id] < upper
                if upper < 1
                else probabilities[:, class_id] <= upper
            )
            if mask.any():
                rows.append(
                    {
                        "mean_probability": float(probabilities[mask, class_id].mean()),
                        "observed_frequency": float((y_true[mask] == class_id).mean()),
                        "count": int(mask.sum()),
                    }
                )
        result[name] = rows
    return result


def _walk_forward(
    root: Path,
    dataset: pd.DataFrame,
    feature_names: list[str],
    parameters: dict[str, Any],
    experiment_name: str,
    dataset_hash: str,
) -> dict[str, Any]:
    rows = len(dataset)
    fold_bounds = [(0.50, 0.58), (0.58, 0.66), (0.66, 0.74), (0.74, 0.82)]
    fold_results = []
    for fold_number, (train_fraction, validation_fraction) in enumerate(fold_bounds, start=1):
        start = int(rows * train_fraction)
        end = int(rows * validation_fraction)
        train = dataset.iloc[: start - 1].copy()
        validation = dataset.iloc[start + 1 : end - 1].copy()
        model = _fit_model(train, validation, feature_names, parameters)
        probabilities = model.predict_proba(validation[feature_names])
        metrics = _metrics(validation["target"].to_numpy(dtype=int), probabilities)
        baselines = _validation_baselines(train, validation, settings.sideways_threshold)
        fold_folder = root / "walk_forward" / experiment_name / f"fold_{fold_number}"
        ModelManager(fold_folder / "model.joblib").save(model, feature_names, list(CLASS_IDS))
        _json_write(
            fold_folder / "config.json",
            {
                "parameters": _json_safe(parameters),
                "train_rows": len(train),
                "validation_rows": len(validation),
                "purged_boundary_samples": 2,
                "train_first": train["timestamp"].iloc[0].isoformat(),
                "train_last": train["timestamp"].iloc[-1].isoformat(),
                "validation_first": validation["timestamp"].iloc[0].isoformat(),
                "validation_last": validation["timestamp"].iloc[-1].isoformat(),
                "feature_names": feature_names,
                "dataset_sha256": dataset_hash,
            },
        )
        _json_write(fold_folder / "metrics.json", {"candidate": metrics, "baselines": baselines})
        _write_prediction_rows(
            fold_folder / "validation_predictions.csv",
            validation["timestamp"],
            validation["target"].to_numpy(dtype=int),
            probabilities,
        )
        fold_results.append(
            {
                "fold": fold_number,
                "train_rows": len(train),
                "validation_rows": len(validation),
                "train_first": train["timestamp"].iloc[0].isoformat(),
                "train_last": train["timestamp"].iloc[-1].isoformat(),
                "validation_first": validation["timestamp"].iloc[0].isoformat(),
                "validation_last": validation["timestamp"].iloc[-1].isoformat(),
                "best_iteration": int(model.best_iteration_ or model.n_estimators),
                "metrics": metrics,
                "baselines": baselines,
            }
        )
    aggregate: dict[str, Any] = {"folds": fold_results, "summary": {}}
    for metric in ("accuracy", "balanced_accuracy", "macro_f1", "weighted_f1", "multiclass_log_loss", "multiclass_brier_score"):
        values = [fold["metrics"][metric] for fold in fold_results]
        aggregate["summary"][metric] = {
            "mean": float(np.mean(values)),
            "standard_deviation": float(np.std(values, ddof=0)),
            "worst_fold": float(min(values) if "loss" not in metric else max(values)),
        }
    aggregate["baseline_summary"] = {}
    for baseline_name in ("majority_class", "previous_candle_direction"):
        aggregate["baseline_summary"][baseline_name] = {}
        for metric in ("accuracy", "balanced_accuracy", "macro_f1", "weighted_f1"):
            values = [fold["baselines"][baseline_name][metric] for fold in fold_results]
            aggregate["baseline_summary"][baseline_name][metric] = {
                "mean": float(np.mean(values)),
                "standard_deviation": float(np.std(values, ddof=0)),
            }
    _json_write(root / "walk_forward" / experiment_name / "summary.json", aggregate)
    return aggregate


def run_controlled_experiments(
    processed_path: Path | None = None,
    raw_path: Path | None = None,
) -> dict[str, Any]:
    processed_path = processed_path or settings.processed_dir / "nifty_ml_dataset.csv"
    raw_path = raw_path or settings.raw_candles_path
    schema_path = settings.models_dir / "nifty_feature_schema.json"
    importance_path = settings.models_dir / "nifty_feature_importance.csv"
    dataset, candles, feature_names, hashes = _load_and_validate(
        processed_path, raw_path, schema_path
    )
    base_targets = _labels_from_closes(candles, settings.sideways_threshold).reindex(dataset["timestamp"])
    if base_targets.isna().any() or not np.array_equal(
        base_targets.to_numpy(dtype=int), dataset["target"].to_numpy(dtype=int)
    ):
        raise ValueError("Rebuilt 2-bps labels do not exactly match the production dataset.")
    if dataset["timestamp"].dt.tz is None or str(dataset["timestamp"].dt.tz) != "Asia/Kolkata":
        raise ValueError("Dataset timestamps must be timezone-aware Asia/Kolkata.")

    root = settings.root_dir / "experiments" / datetime.now(IST).strftime("%Y%m%d-%H%M%S")
    root.mkdir(parents=True, exist_ok=False)
    train, validation, test_start = _chronological_partitions(dataset)
    train_frame = train.set_index("timestamp", drop=False)
    validation_frame = validation.set_index("timestamp", drop=False)
    feature_sets, correlation_report = _feature_sets(
        train_frame, feature_names, importance_path
    )
    _json_write(root / "feature_selection_analysis.json", correlation_report)

    baseline = _baseline_parameters()
    candidates: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []

    def run_candidate(
        name: str,
        features: list[str],
        parameters: dict[str, Any],
        target_threshold: float,
        frame: pd.DataFrame,
    ) -> dict[str, Any]:
        frame = frame.dropna(subset=["target"]).copy()
        training_timestamps = set(train["timestamp"])
        validation_timestamps = set(validation["timestamp"])
        run_train = frame[frame["timestamp"].isin(training_timestamps)]
        run_validation = frame[frame["timestamp"].isin(validation_timestamps)]
        if len(run_train) != len(train) or len(run_validation) != len(validation):
            raise ValueError(
                f"{name} target generation changed a chronological partition's sample count."
            )
        model = _fit_model(run_train, run_validation, features, parameters)
        probabilities = model.predict_proba(run_validation[features])
        metrics = _metrics(run_validation["target"].to_numpy(dtype=int), probabilities)
        baselines = _validation_baselines(run_train, run_validation, target_threshold)
        folder = root / "experiments" / name
        _save_experiment(
            folder,
            model,
            features,
            {
                "name": name,
                "parameters": _json_safe(parameters),
                "early_stopping_rounds": EARLY_STOPPING_ROUNDS,
                "best_iteration": int(model.best_iteration_ or model.n_estimators),
                "target_threshold": target_threshold,
                "feature_selection": name.split("_")[0] if name.startswith(("reduced_", "top30_")) else "none",
            },
            metrics,
            baselines,
            run_validation,
            probabilities,
            hashes["processed_dataset_sha256"],
            hashlib.sha256(
                pd.util.hash_pandas_object(
                    frame[["timestamp", "target"]], index=False
                ).values.tobytes()
            ).hexdigest(),
            target_threshold,
        )
        result = {
            "name": name,
            "folder": str(folder),
            "target_threshold": target_threshold,
            "feature_names": features,
            "parameters": parameters,
            "best_iteration": int(model.best_iteration_ or model.n_estimators),
            "metrics": metrics,
            "validation_baselines": baselines,
        }
        runs.append(
            {
                "name": name,
                "target_threshold": target_threshold,
                "feature_count": len(features),
                "best_iteration": result["best_iteration"],
                "training_class_distribution": _class_distribution(run_train["target"]),
                "validation_class_distribution": _class_distribution(run_validation["target"]),
                "metrics": metrics,
                "validation_baselines": baselines,
                "artifact_folder": str(folder),
            }
        )
        return result

    baseline_run = run_candidate(
        "baseline_original_75", feature_sets["original_75"], baseline,
        settings.sideways_threshold, dataset,
    )
    candidates.append(baseline_run)

    feature_run_params = _baseline_parameters()
    for name in ("correlation_reduced", "top_30_gain"):
        candidate = run_candidate(
            f"{name}_features",
            feature_sets[name],
            feature_run_params,
            settings.sideways_threshold,
            dataset,
        )
        candidates.append(candidate)

    hyperparameter_configs = [
        {"num_leaves": 15, "max_depth": 6, "learning_rate": 0.03, "n_estimators": 1000, "min_child_samples": 50, "feature_fraction": 0.8, "bagging_fraction": 0.8, "reg_alpha": 0.0, "reg_lambda": 2.0, "min_split_gain": 0.0},
        {"num_leaves": 15, "max_depth": -1, "learning_rate": 0.03, "n_estimators": 1000, "min_child_samples": 50, "feature_fraction": 0.8, "bagging_fraction": 0.8, "reg_alpha": 0.0, "reg_lambda": 5.0, "min_split_gain": 0.0},
        {"num_leaves": 31, "max_depth": 8, "learning_rate": 0.03, "n_estimators": 1000, "min_child_samples": 30, "feature_fraction": 0.8, "bagging_fraction": 0.8, "reg_alpha": 0.1, "reg_lambda": 1.0, "min_split_gain": 0.0},
        {"num_leaves": 31, "max_depth": -1, "learning_rate": 0.02, "n_estimators": 1200, "min_child_samples": 60, "feature_fraction": 0.8, "bagging_fraction": 0.8, "reg_alpha": 0.1, "reg_lambda": 5.0, "min_split_gain": 0.01},
        {"num_leaves": 31, "max_depth": 6, "learning_rate": 0.05, "n_estimators": 800, "min_child_samples": 100, "feature_fraction": 0.7, "bagging_fraction": 0.7, "reg_alpha": 0.5, "reg_lambda": 5.0, "min_split_gain": 0.02},
    ]
    for index, overrides in enumerate(hyperparameter_configs, start=1):
        parameters = {**baseline, **overrides}
        candidate = run_candidate(
            f"hyperparameter_{index:02d}",
            feature_sets["original_75"],
            parameters,
            settings.sideways_threshold,
            dataset,
        )
        candidates.append(candidate)

    for label, weight in (("default_weights", None), ("down_weighted", {0: 1.15, 1: 1.0, 2: 1.0})):
        parameters = _baseline_parameters(class_weight=weight)
        candidate = run_candidate(
            f"class_weight_{label}",
            feature_sets["original_75"],
            parameters,
            settings.sideways_threshold,
            dataset,
        )
        candidates.append(candidate)

    threshold_runs = []
    baseline_dataset_path = root / "threshold_datasets" / "sideways_2bps.csv"
    baseline_dataset_path.parent.mkdir(parents=True, exist_ok=True)
    dataset.to_csv(baseline_dataset_path, index=False)
    threshold_runs.append(
        {
            "threshold_bps": 2,
            "dataset_path": str(baseline_dataset_path),
            "dataset_sha256": _sha256(baseline_dataset_path),
            "samples": len(dataset),
            "class_distribution": _class_distribution(dataset["target"]),
            "metrics": baseline_run["metrics"],
            "validation_baselines": baseline_run["validation_baselines"],
            "artifact_folder": baseline_run["folder"],
        }
    )
    for threshold_bps in (3, 5):
        threshold = threshold_bps / 10_000
        targets = _labels_from_closes(candles, threshold).reindex(dataset["timestamp"])
        threshold_frame = dataset.copy()
        threshold_frame["target"] = targets.to_numpy()
        threshold_frame = threshold_frame.dropna(subset=["target"]).copy()
        threshold_frame["target"] = threshold_frame["target"].astype(int)
        threshold_dataset_path = root / "threshold_datasets" / f"sideways_{threshold_bps}bps.csv"
        threshold_dataset_path.parent.mkdir(parents=True, exist_ok=True)
        threshold_frame.to_csv(threshold_dataset_path, index=False)
        threshold_candidate = run_candidate(
            f"threshold_{threshold_bps}bps",
            feature_sets["original_75"],
            _baseline_parameters(),
            threshold,
            threshold_frame,
        )
        threshold_runs.append(
            {
                "threshold_bps": threshold_bps,
                "dataset_path": str(threshold_dataset_path),
                "dataset_sha256": _sha256(threshold_dataset_path),
                "samples": len(threshold_frame),
                "class_distribution": _class_distribution(threshold_frame["target"]),
                "metrics": threshold_candidate["metrics"],
                "validation_baselines": threshold_candidate["validation_baselines"],
                "artifact_folder": threshold_candidate["folder"],
            }
        )

    _json_write(root / "validation_experiments.json", {"runs": runs, "threshold_sensitivity": threshold_runs})
    comparable = [
        candidate for candidate in candidates
        if candidate["target_threshold"] == settings.sideways_threshold
    ]
    baseline_metrics = baseline_run["metrics"]
    top_candidates = sorted(
        (candidate for candidate in comparable if candidate["name"] != baseline_run["name"]),
        key=lambda candidate: (
            candidate["metrics"]["macro_f1"],
            candidate["metrics"]["balanced_accuracy"],
            -candidate["metrics"]["multiclass_log_loss"],
        ),
        reverse=True,
    )[:2]
    walk_candidates = [baseline_run, *top_candidates]
    walk_results: dict[str, Any] = {}
    full_dataset = dataset.copy()
    for candidate in walk_candidates:
        train_features = candidate["feature_names"]
        walk_parameters = dict(candidate["parameters"])
        walk_parameters["n_estimators"] = 1000
        walk_results[candidate["name"]] = _walk_forward(
            root,
            full_dataset,
            train_features,
            walk_parameters,
            candidate["name"],
            hashes["processed_dataset_sha256"],
        )
    _json_write(root / "walk_forward" / "all_candidates.json", walk_results)

    baseline_walk = walk_results[baseline_run["name"]]["summary"]["macro_f1"]["mean"]
    qualified = []
    for candidate in top_candidates:
        candidate_walk = walk_results[candidate["name"]]["summary"]["macro_f1"]["mean"]
        if (
            candidate["metrics"]["macro_f1"] >= baseline_metrics["macro_f1"] + 0.01
            and candidate["metrics"]["multiclass_log_loss"] <= baseline_metrics["multiclass_log_loss"] + 0.01
            and candidate_walk >= baseline_walk + 0.005
        ):
            qualified.append(candidate)
    selected = max(
        qualified,
        key=lambda candidate: (
            walk_results[candidate["name"]]["summary"]["macro_f1"]["mean"],
            candidate["metrics"]["macro_f1"],
            -candidate["metrics"]["multiclass_log_loss"],
        ),
        default=None,
    )
    freeze = {
        "selection_policy": (
            "Require validation macro-F1 >= baseline + 0.01, validation log loss <= baseline + 0.01, "
            "and walk-forward mean macro-F1 >= baseline + 0.005; select by walk-forward macro-F1, "
            "then validation macro-F1, then validation log loss."
        ),
        "test_accessed_before_freeze": False,
        "baseline_validation_metrics": baseline_metrics,
        "baseline_walk_forward_macro_f1_mean": baseline_walk,
        "selected_candidate": selected["name"] if selected else None,
        "decision": "evaluate_frozen_candidate_once" if selected else "retain_existing_baseline_no_qualified_candidate",
        "candidate_configuration": _json_safe(selected["parameters"]) if selected else None,
        "candidate_features": selected["feature_names"] if selected else None,
        "candidate_feature_count": len(selected["feature_names"]) if selected else None,
        "candidate_validation_metrics": selected["metrics"] if selected else None,
        "candidate_walk_forward": walk_results[selected["name"]] if selected else None,
        "frozen_at": datetime.now(IST).isoformat(),
    }
    _json_write(root / "candidate_freeze.json", freeze)

    final_test_metrics = None
    test_baselines = None
    if selected:
        test = dataset.iloc[test_start:].copy()
        selected_model = joblib.load(Path(selected["folder"]) / "model.joblib")["model"]
        test_features = selected["feature_names"]
        y_test = test["target"].to_numpy(dtype=int)
        test_probabilities = selected_model.predict_proba(test[test_features])
        final_test_metrics = _metrics(y_test, test_probabilities)
        train_y = train["target"].to_numpy(dtype=int)
        majority = int(np.bincount(train_y, minlength=3).argmax())
        previous = np.ones(len(test), dtype=int)
        returns = test["previous_candle_return"].to_numpy(dtype=float)
        previous[returns > settings.sideways_threshold] = 2
        previous[returns < -settings.sideways_threshold] = 0
        majority_probs = np.eye(3)[np.full(len(test), majority)]
        previous_probs = np.eye(3)[previous]
        test_baselines = {
            "majority": _metrics(y_test, majority_probs),
            "previous_candle_direction": _metrics(y_test, previous_probs),
        }
        final_folder = root / "final_test_once"
        final_folder.mkdir(parents=True, exist_ok=True)
        _write_prediction_rows(
            final_folder / "candidate_test_predictions.csv",
            test["timestamp"],
            y_test,
            test_probabilities,
        )
        _json_write(
            final_folder / "metrics.json",
            {
                "candidate": selected["name"],
                "test_rows": len(test),
                "first_timestamp": test["timestamp"].iloc[0].isoformat(),
                "last_timestamp": test["timestamp"].iloc[-1].isoformat(),
                "candidate_metrics": final_test_metrics,
                "baselines": test_baselines,
                "evaluated_after_candidate_freeze": True,
                "test_evaluated_once": True,
            },
        )
    else:
        original_training_report = json.loads(
            (settings.reports_dir / "nifty_training_report.json").read_text(
                encoding="utf-8"
            )
        )
        test_baselines = original_training_report["baselines"]
        final_test_metrics = {
            "status": "not re-evaluated",
            "reason": "No candidate met the predeclared validation and walk-forward selection thresholds.",
            "existing_frozen_baseline": {
                "test_metrics": original_training_report["test_metrics"],
                "baselines": test_baselines,
                "test_split": original_training_report["splits"]["test"],
            },
            "note": "Published frozen baseline test results are referenced; no new model was evaluated on test.",
        }

    calibration = _run_calibration(
        root / "probability_calibration",
        train_frame,
        validation_frame,
        feature_sets["original_75"],
        hashes["processed_dataset_sha256"],
    )
    report = {
        "created_at": datetime.now(IST).isoformat(),
        "artifact_root": str(root),
        "source_hashes": hashes,
        "dataset": {
            "rows": len(dataset),
            "features": len(feature_names),
            "first_timestamp": dataset["timestamp"].iloc[0].isoformat(),
            "last_timestamp": dataset["timestamp"].iloc[-1].isoformat(),
            "class_distribution": _class_distribution(dataset["target"]),
            "feature_order": feature_names,
        },
        "split": {
            "train_rows": len(train),
            "train_first": train["timestamp"].iloc[0].isoformat(),
            "train_last": train["timestamp"].iloc[-1].isoformat(),
            "validation_rows": len(validation),
            "validation_first": validation["timestamp"].iloc[0].isoformat(),
            "validation_last": validation["timestamp"].iloc[-1].isoformat(),
            "test_start_index": test_start,
            "purged_rows_at_original_boundaries": 4,
        },
        "feature_selection": {
            "feature_counts": {name: len(names) for name, names in feature_sets.items()},
            "analysis": correlation_report,
        },
        "validation_runs": runs,
        "threshold_sensitivity": threshold_runs,
        "walk_forward": walk_results,
        "probability_calibration": calibration,
        "candidate_freeze": freeze,
        "final_test": final_test_metrics,
        "test_baselines": test_baselines,
        "production_artifacts_modified": False,
    }
    _json_write(root / "experiment_report.json", report)
    return report
