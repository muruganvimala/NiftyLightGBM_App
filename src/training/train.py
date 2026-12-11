"""Train LightGBM using chronological partitions and purged boundaries."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import log_loss
from sklearn.preprocessing import LabelEncoder

from config.settings import settings
from src.features.feature_builder import FeatureBuilder
from src.labeling.target_generator import CLASS_ORDER, TargetGenerator
from src.training.evaluate import evaluate_numeric_predictions, evaluate_predictions
from src.training.model_manager import ModelManager
from src.utils.logger import get_logger

logger = get_logger(__name__)


IST = ZoneInfo("Asia/Kolkata")


def chronological_split(
    dataset: pd.DataFrame,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Create chronological partitions and purge samples adjacent to boundaries."""
    if "timestamp" in dataset.columns:
        dataset = dataset.copy()
        dataset["timestamp"] = pd.to_datetime(dataset["timestamp"], errors="raise")
        if dataset["timestamp"].dt.tz is None:
            dataset["timestamp"] = dataset["timestamp"].dt.tz_localize(IST)
        else:
            dataset["timestamp"] = dataset["timestamp"].dt.tz_convert(IST)
        dataset = dataset.set_index("timestamp")
    dataset = dataset.sort_index()
    if dataset.index.has_duplicates:
        raise ValueError("Processed dataset contains duplicate timestamps.")
    if not isinstance(dataset.index, pd.DatetimeIndex):
        raise ValueError("Processed dataset requires a timestamp index.")
    if "target" not in dataset.columns:
        raise ValueError("Processed dataset is missing the target column.")
    if not (0 < train_fraction < 1 and 0 < validation_fraction < 1):
        raise ValueError("Split fractions must be between zero and one.")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("Train and validation fractions must sum to less than one.")

    train_end = int(len(dataset) * train_fraction)
    validation_end = int(len(dataset) * (train_fraction + validation_fraction))
    train = dataset.iloc[:train_end]
    validation = dataset.iloc[train_end:validation_end]
    test = dataset.iloc[validation_end:]

    # Purge one sample on each side of train/validation and validation/test
    # boundaries. This removes adjacent next-candle observations at split edges.
    train = train.iloc[:-1]
    validation = validation.iloc[1:-1]
    test = test.iloc[1:]
    if min(len(train), len(validation), len(test)) == 0:
        raise ValueError("Chronological split produced an empty partition.")
    purged_samples = len(dataset) - len(train) - len(validation) - len(test)

    def distribution(frame: pd.DataFrame) -> dict[str, Any]:
        counts = frame["target"].value_counts().sort_index()
        total = len(frame)
        names = ("DOWN", "SIDEWAYS", "UP")
        return {
            names[class_id]: {
                "count": int(counts.get(class_id, 0)),
                "percentage": float(100 * counts.get(class_id, 0) / total),
            }
            for class_id in range(3)
        }

    split_info = {
        "train": {
            "rows": len(train),
            "first": train.index.min().isoformat(),
            "last": train.index.max().isoformat(),
            "class_distribution": distribution(train),
        },
        "validation": {
            "rows": len(validation),
            "first": validation.index.min().isoformat(),
            "last": validation.index.max().isoformat(),
            "class_distribution": distribution(validation),
        },
        "test": {
            "rows": len(test),
            "first": test.index.min().isoformat(),
            "last": test.index.max().isoformat(),
            "class_distribution": distribution(test),
        },
        "purged_samples": purged_samples,
        "purge_rule": "One sample removed on each boundary side.",
    }
    return train, validation, test, split_info


def majority_baseline(y_true: np.ndarray, y_train: np.ndarray) -> np.ndarray:
    values, counts = np.unique(y_train, return_counts=True)
    majority = int(values[np.argmax(counts)])
    return np.full(len(y_true), majority, dtype=int)


def previous_direction_baseline(test: pd.DataFrame) -> np.ndarray:
    """UP/DOWN from prior-candle return; exact 2-bps side band."""
    if "previous_candle_return" not in test.columns:
        raise ValueError("Previous-candle baseline requires previous_candle_return.")
    values = test["previous_candle_return"].fillna(0).to_numpy(dtype=float)
    predictions = np.ones(len(values), dtype=int)
    predictions[values > settings.sideways_threshold] = 2
    predictions[values < -settings.sideways_threshold] = 0
    return predictions


def train_model(
    candles: pd.DataFrame,
    model_path: Path | None = None,
) -> dict[str, Any]:
    features = FeatureBuilder().build(candles)
    labels = TargetGenerator().build(candles).reindex(features.index)
    dataset = features.join(labels.rename("target")).dropna(subset=["target"])
    if len(dataset) < 100:
        raise ValueError(f"At least 100 labeled feature rows are required; got {len(dataset)}.")

    train_fraction = settings.train_fraction
    validation_fraction = settings.validation_fraction
    if not (0 < train_fraction < 1 and 0 < validation_fraction < 1):
        raise ValueError("Train and validation fractions must be between zero and one.")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("Train and validation fractions must sum to less than one.")

    train_end = int(len(dataset) * train_fraction)
    validation_end = int(len(dataset) * (train_fraction + validation_fraction))
    train = dataset.iloc[:train_end - 1]
    validation = dataset.iloc[train_end:validation_end - 1]
    test = dataset.iloc[validation_end:]
    if min(len(train), len(validation), len(test)) == 0:
        raise ValueError("Chronological split produced an empty partition.")

    class_to_id = {label: class_id for class_id, label in enumerate(CLASS_ORDER)}
    y_train = train["target"].map(class_to_id).to_numpy(dtype=int)
    y_validation = validation["target"].map(class_to_id).to_numpy(dtype=int)
    if len(set(y_train)) < 2:
        raise ValueError("Training partition contains fewer than two target classes.")

    model = lgb.LGBMClassifier(
        objective="multiclass",
        num_class=len(CLASS_ORDER),
        n_estimators=400,
        learning_rate=0.03,
        num_leaves=31,
        max_depth=-1,
        min_child_samples=30,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_lambda=1.0,
        class_weight="balanced",
        random_state=settings.random_state,
        n_jobs=-1,
        verbosity=-1,
    )
    model.fit(
        train[features.columns],
        y_train,
        eval_set=[(validation[features.columns], y_validation)],
        eval_metric="multi_logloss",
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    validation_pred = [
        CLASS_ORDER[class_id]
        for class_id in model.predict(validation[features.columns]).astype(int)
    ]
    test_pred = [
        CLASS_ORDER[class_id]
        for class_id in model.predict(test[features.columns]).astype(int)
    ]
    validation_metrics = evaluate_predictions(validation["target"].to_numpy(), validation_pred)
    test_metrics = evaluate_predictions(test["target"].to_numpy(), test_pred)

    manager = ModelManager(model_path)
    manager.save(model, list(features.columns), list(CLASS_ORDER))
    logger.info(
        "Trained LightGBM: %s feature columns, train=%s validation=%s test=%s.",
        len(features.columns),
        len(train),
        len(validation),
        len(test),
    )
    return {
        "validation": validation_metrics,
        "test": test_metrics,
        "train_rows": len(train),
        "validation_rows": len(validation),
        "test_rows": len(test),
        "feature_count": len(features.columns),
        "classes": list(CLASS_ORDER),
        "best_iteration": int(model.best_iteration_ or model.n_estimators),
        "model_path": str(manager.path),
    }


def train_processed_dataset(
    processed_path: Path,
    model_path: Path | None = None,
) -> dict[str, Any]:
    """Train and evaluate only the real processed dataset, never the test set for tuning."""
    if not processed_path.exists():
        raise FileNotFoundError(f"Processed ML dataset not found: {processed_path}")
    dataset = pd.read_csv(processed_path, parse_dates=["timestamp"])
    if "target" not in dataset.columns:
        raise ValueError("Processed dataset has no target column.")
    if "timestamp" not in dataset.columns:
        raise ValueError("Processed dataset has no timestamp column.")
    if dataset["timestamp"].duplicated().any():
        raise ValueError("Processed dataset contains duplicate timestamps.")
    dataset = dataset.sort_values("timestamp")
    feature_names = [column for column in dataset.columns if column not in ("timestamp", "target")]
    if len(feature_names) != 75:
        raise ValueError(f"Expected exactly 75 model features, found {len(feature_names)}.")
    if set(dataset["target"].dropna().unique()).difference({0, 1, 2}):
        raise ValueError("Target values must be exactly 0, 1 or 2.")
    if dataset[feature_names].isna().any().any():
        raise ValueError("Processed dataset contains missing feature values.")
    numeric_features = dataset[feature_names].select_dtypes(include=[np.number])
    if np.isinf(numeric_features.to_numpy()).any():
        raise ValueError("Processed dataset contains infinite feature values.")

    train, validation, test, split_info = chronological_split(dataset)
    feature_names = [column for column in train.columns if column not in ("timestamp", "target")]
    X_train = train[feature_names]
    X_validation = validation[feature_names]
    X_test = test[feature_names]
    y_train = train["target"].to_numpy(dtype=int)
    y_validation = validation["target"].to_numpy(dtype=int)
    y_test = test["target"].to_numpy(dtype=int)
    if len(set(y_train)) < 3 or len(set(y_validation)) < 3:
        raise ValueError("Training and validation partitions must contain all 3 classes.")

    configurations = [
        {"num_leaves": 15, "max_depth": 6, "min_child_samples": 50, "reg_lambda": 2.0},
        {"num_leaves": 31, "max_depth": 8, "min_child_samples": 30, "reg_lambda": 1.0},
        {"num_leaves": 15, "max_depth": -1, "min_child_samples": 50, "reg_lambda": 5.0},
        {"num_leaves": 31, "max_depth": -1, "min_child_samples": 30, "reg_lambda": 2.0},
    ]
    candidates: list[dict[str, Any]] = []
    for configuration in configurations:
        model = lgb.LGBMClassifier(
            objective="multiclass",
            num_class=3,
            n_estimators=1000,
            learning_rate=0.03,
            feature_fraction=0.8,
            bagging_fraction=0.8,
            bagging_freq=5,
            subsample_freq=5,
            class_weight="balanced",
            random_state=settings.random_state,
            n_jobs=-1,
            verbosity=-1,
            **configuration,
        )
        model.fit(
            X_train,
            y_train,
            eval_set=[(X_validation, y_validation)],
            eval_metric="multi_logloss",
            callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
        )
        probabilities = model.predict_proba(X_validation)
        predictions = model.predict(X_validation).astype(int)
        validation_loss = float(
            log_loss(y_validation, probabilities, labels=[0, 1, 2])
        )
        candidates.append(
            {
                "model": model,
                "configuration": configuration,
                "validation_log_loss": validation_loss,
                "best_iteration": int(model.best_iteration_ or model.n_estimators),
            }
        )
    selected = min(candidates, key=lambda candidate: candidate["validation_log_loss"])
    model = selected["model"]

    validation_probabilities = model.predict_proba(X_validation)
    validation_predictions = model.predict(X_validation).astype(int)
    test_probabilities = model.predict_proba(X_test)
    test_predictions = model.predict(X_test).astype(int)
    validation_metrics = evaluate_numeric_predictions(
        y_validation, validation_predictions, validation_probabilities
    )
    test_metrics = evaluate_numeric_predictions(
        y_test, test_predictions, test_probabilities
    )

    majority = majority_baseline(y_test, y_train)
    previous = previous_direction_baseline(test)
    majority_probabilities = np.eye(3)[majority]
    previous_probabilities = np.eye(3)[previous]
    baseline_metrics = {
        "majority": evaluate_numeric_predictions(
            y_test,
            majority,
            majority_probabilities,
        ),
        "previous_candle_direction": evaluate_numeric_predictions(
            y_test,
            previous,
            previous_probabilities,
        ),
    }

    model_path = model_path or settings.model_path
    manager = ModelManager(model_path)
    manager.save(model, feature_names, [0, 1, 2])

    feature_schema_path = settings.models_dir / "nifty_feature_schema.json"
    feature_schema_path.write_text(
        json.dumps(
            {
                "feature_count": len(feature_names),
                "feature_names": feature_names,
                "target_column": "target",
                "class_mapping": {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    training_config_path = settings.models_dir / "nifty_training_config.json"
    training_config_path.write_text(
        json.dumps(
            {
                "objective": "multiclass",
                "num_class": 3,
                "n_estimators": 1000,
                "learning_rate": 0.03,
                "feature_fraction": 0.8,
                "bagging_fraction": 0.8,
                "bagging_freq": 5,
                "class_weight": "balanced",
                "random_state": settings.random_state,
                "selected": selected["configuration"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    test_confusion = pd.DataFrame(
        test_metrics["confusion_matrix"],
        index=["actual_DOWN", "actual_SIDEWAYS", "actual_UP"],
        columns=["predicted_DOWN", "predicted_SIDEWAYS", "predicted_UP"],
    )
    confusion_path = settings.models_dir / "nifty_test_confusion_matrix.csv"
    test_confusion.to_csv(confusion_path)

    booster = model.booster_
    gain = booster.feature_importance(importance_type="gain")
    split = booster.feature_importance(importance_type="split")
    importance_frame = pd.DataFrame(
        {
            "feature": feature_names,
            "gain": gain,
            "split": split,
        }
    ).sort_values(["gain", "feature"], ascending=[False, True])
    importance_path = settings.models_dir / "nifty_feature_importance.csv"
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    importance_frame.to_csv(importance_path, index=False)
    importance_json_path = settings.models_dir / "nifty_feature_importance.json"
    importance_json_path.write_text(
        json.dumps(
            importance_frame.head(20).to_dict(orient="records"),
            indent=2,
        ),
        encoding="utf-8",
    )

    configuration = {
        "objective": "multiclass",
        "num_class": 3,
        "n_estimators": 1000,
        "learning_rate": 0.03,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 5,
        "class_weight": "balanced",
        "random_state": settings.random_state,
        "selected": selected["configuration"],
    }
    report = {
        "dataset": str(processed_path),
        "total_samples": len(dataset),
        "feature_count": len(feature_names),
        "class_mapping": {"0": "DOWN", "1": "SIDEWAYS", "2": "UP"},
        "splits": split_info,
        "configuration": configuration,
        "candidate_validation_log_loss": [
            {
                "configuration": candidate["configuration"],
                "validation_log_loss": candidate["validation_log_loss"],
                "best_iteration": candidate["best_iteration"],
            }
            for candidate in candidates
        ],
        "selected_best_iteration": selected["best_iteration"],
        "validation_metrics": validation_metrics,
        "test_metrics": test_metrics,
        "baselines": baseline_metrics,
        "model_path": str(model_path),
        "feature_importance_csv": str(importance_path),
        "feature_importance_json": str(importance_json_path),
        "feature_schema_json": str(feature_schema_path),
        "training_config_json": str(training_config_path),
        "test_confusion_matrix_csv": str(confusion_path),
        "trained_at": datetime.now(IST).isoformat(),
    }
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = settings.reports_dir / "nifty_training_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info(
        "Trained real-data LightGBM: train=%s validation=%s test=%s.",
        len(train),
        len(validation),
        len(test),
    )
    return report
