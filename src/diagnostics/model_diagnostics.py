"""Read-only diagnostics for the frozen NIFTY LightGBM test partition."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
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
from src.training.train import chronological_split, majority_baseline

CLASS_NAMES = ("DOWN", "SIDEWAYS", "UP")


def _probability_baseline(y_true: np.ndarray, y_pred: np.ndarray) -> np.ndarray:
    probabilities = np.eye(3)[y_pred]
    return probabilities


def _classification(y_true: np.ndarray, y_pred: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    report = classification_report(
        y_true,
        y_pred,
        labels=[0, 1, 2],
        target_names=CLASS_NAMES,
        zero_division=0,
        output_dict=True,
    )
    one_hot = np.eye(3)[y_true]
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, labels=[0, 1, 2], average="macro", zero_division=0)),
        "weighted_f1": float(f1_score(y_true, y_pred, labels=[0, 1, 2], average="weighted", zero_division=0)),
        "multiclass_log_loss": float(log_loss(y_true, probabilities, labels=[0, 1, 2])),
        "multiclass_brier_score": float(
            np.mean(np.sum((probabilities - one_hot) ** 2, axis=1))
        ),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1, 2]).tolist(),
        "class_metrics": {
            name: {
                "precision": float(report[name]["precision"]),
                "recall": float(report[name]["recall"]),
                "f1": float(report[name]["f1-score"]),
                "support": int(report[name]["support"]),
            }
            for name in CLASS_NAMES
        },
    }


def feature_category(feature: str) -> str:
    lower = feature.lower()
    if any(token in lower for token in (
        "ema", "rsi", "macd", "atr", "adx", "bollinger", "roc",
        "minute_of_day", "day_of_week", "session_progress",
    )):
        if any(token in lower for token in ("minute_of_day", "day_of_week", "session_progress")):
            return "other"
        return "technical_indicators"
    if any(token in lower for token in (
        "support", "resistance", "rolling_", "distance_to_high",
        "distance_to_low", "higher_", "lower_", "structure",
        "bullish_bos", "bearish_bos", "bullish_choch", "bearish_choch",
        "liquidity_sweep",
    )):
        return "market_structure"
    if any(token in lower for token in (
        "open", "high", "low", "close", "candle", "wick", "range",
        "return", "bullish", "bearish", "inside_bar", "engulfing",
        "consecutive",
    )) or lower in {"open", "high", "low", "close"}:
        return "price_action"
    return "other"


def probability_diagnostics(y_true: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    confidence = probabilities.max(axis=1)
    predicted = probabilities.argmax(axis=1)
    correct = predicted == y_true
    bucket_edges = [1 / 3, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 1.01]
    buckets: list[dict[str, Any]] = []
    for lower, upper in zip(bucket_edges[:-1], bucket_edges[1:], strict=True):
        mask = (confidence >= lower) & (confidence < upper)
        if mask.any():
            buckets.append(
                {
                    "range": f"{lower:.2f}-{upper:.2f}",
                    "count": int(mask.sum()),
                    "percentage": float(mask.mean() * 100),
                    "accuracy": float(correct[mask].mean()),
                    "mean_confidence": float(confidence[mask].mean()),
                }
            )

    reliability: list[dict[str, Any]] = []
    for class_id, name in enumerate(CLASS_NAMES):
        target = (y_true == class_id).astype(float)
        predicted_probability = probabilities[:, class_id]
        bin_edges = np.linspace(0.0, 1.0, 11)
        bin_indices = np.digitize(predicted_probability, bin_edges[1:-1], right=True)
        points: list[dict[str, Any]] = []
        for bin_id in range(10):
            mask = bin_indices == bin_id
            if mask.any():
                points.append(
                    {
                        "mean_probability": float(predicted_probability[mask].mean()),
                        "observed_frequency": float(target[mask].mean()),
                        "count": int(mask.sum()),
                    }
                )
        reliability.append(
            {"class": name, "reliability_points": points}
        )

    return {
        "confidence_distribution": {
            "mean": float(confidence.mean()),
            "median": float(np.median(confidence)),
            "minimum": float(confidence.min()),
            "maximum": float(confidence.max()),
            "count_above_0.50": int((confidence >= 0.50).sum()),
            "count_above_0.60": int((confidence >= 0.60).sum()),
            "count_above_0.70": int((confidence >= 0.70).sum()),
        },
        "confidence_buckets": buckets,
        "class_reliability": reliability,
    }


def time_diagnostics(test: pd.DataFrame, y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    timestamp = test.index
    frame = pd.DataFrame(
        {
            "timestamp": timestamp,
            "actual": y_true,
            "predicted": y_pred,
            "correct": y_true == y_pred,
        }
    )
    frame["month"] = frame["timestamp"].dt.strftime("%Y-%m")
    frame["week"] = (
        frame["timestamp"].dt.normalize()
        - pd.to_timedelta(frame["timestamp"].dt.weekday, unit="D")
    ).dt.strftime("%Y-%m-%d")
    minute = frame["timestamp"].dt.hour * 60 + frame["timestamp"].dt.minute
    frame["session"] = pd.cut(
        minute,
        bins=[0, 11 * 60, 13 * 60, 24 * 60],
        labels=["morning_09:15-11:00", "midday_11:00-13:00", "afternoon_13:00-15:30"],
        include_lowest=True,
    ).astype(str)

    def summarize(column: str) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for key, group in frame.groupby(column, dropna=False):
            output[str(key)] = {
                "rows": int(len(group)),
                "accuracy": float(group["correct"].mean()),
                "actual_distribution": {
                    CLASS_NAMES[class_id]: int((group["actual"] == class_id).sum())
                    for class_id in range(3)
                },
                "prediction_distribution": {
                    CLASS_NAMES[class_id]: int((group["predicted"] == class_id).sum())
                    for class_id in range(3)
                },
            }
        return output

    return {
        "monthly": summarize("month"),
        "weekly": summarize("week"),
        "session_period": summarize("session"),
    }


def generate_diagnostics(
    processed_path: Path,
    model_path: Path | None = None,
) -> dict[str, Any]:
    bundle = ModelManager(model_path).load()
    dataset = pd.read_csv(processed_path, parse_dates=["timestamp"])
    dataset["timestamp"] = pd.to_datetime(dataset["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata")
    dataset = dataset.set_index("timestamp")
    _, _, test, split_info = chronological_split(dataset)
    feature_names = bundle["feature_names"]
    if list(feature_names) != [column for column in dataset.columns if column not in ("timestamp", "target")]:
        raise ValueError("Saved feature order does not match processed dataset feature order.")

    y_true = test["target"].to_numpy(dtype=int)
    X_test = test[feature_names]
    y_pred = bundle["model"].predict(X_test).astype(int)
    probabilities = bundle["model"].predict_proba(X_test)
    model_metrics = _classification(y_true, y_pred, probabilities)

    y_train = chronological_split(dataset)[0]["target"].to_numpy(dtype=int)
    majority = majority_baseline(y_true, y_train)
    previous = np.ones(len(test), dtype=int)
    prior = test["previous_candle_return"].fillna(0).to_numpy(dtype=float)
    previous[prior > settings.sideways_threshold] = 2
    previous[prior < -settings.sideways_threshold] = 0
    baselines = {
        "majority": _classification(
            y_true, majority, _probability_baseline(y_true, majority)
        ),
        "previous_candle_direction": _classification(
            y_true, previous, _probability_baseline(y_true, previous)
        ),
    }

    importance = pd.read_csv(settings.models_dir / "nifty_feature_importance.csv")
    top_gain = importance.sort_values("gain", ascending=False).head(20).to_dict(orient="records")
    top_split = importance.sort_values("split", ascending=False).head(20).to_dict(orient="records")
    zero_importance = importance[
        (importance["gain"] == 0) & (importance["split"] == 0)
    ]["feature"].tolist()

    grouped_gain: dict[str, float] = {}
    grouped_split: dict[str, int] = {}
    for category in ("technical_indicators", "price_action", "market_structure", "other"):
        rows = importance[importance["feature"].map(feature_category) == category]
        grouped_gain[category] = float(rows["gain"].sum())
        grouped_split[category] = int(rows["split"].sum())

    feature_data = dataset[feature_names]
    correlations = feature_data.corr(numeric_only=True).abs()
    upper = correlations.where(
        np.triu(np.ones(correlations.shape), k=1).astype(bool)
    )
    redundant_pairs = []
    for left, right in zip(*np.where(upper.to_numpy() >= 0.90)):
        redundant_pairs.append(
            {
                "left": upper.index[left],
                "right": upper.columns[right],
                "absolute_correlation": float(upper.iloc[left, right]),
            }
        )
    redundant_pairs.sort(key=lambda item: item["absolute_correlation"], reverse=True)

    actual_distribution = {
        name: int((y_true == class_id).sum())
        for class_id, name in enumerate(CLASS_NAMES)
    }
    predicted_distribution = {
        name: int((y_pred == class_id).sum())
        for class_id, name in enumerate(CLASS_NAMES)
    }

    probability = probability_diagnostics(y_true, probabilities)
    time_report = time_diagnostics(test, y_true, y_pred)

    adjacent = dataset.dropna(subset=["close"]).sort_index()
    adjacent["next_close"] = adjacent["close"].shift(-1)
    adjacent["next_is_exact"] = pd.Series(
        [
            position + 1 < len(adjacent.index)
            and adjacent.index[position + 1] - timestamp == pd.Timedelta(minutes=5)
            for position, timestamp in enumerate(adjacent.index)
        ],
        index=adjacent.index,
        dtype=bool,
    )
    adjacent["next_return"] = adjacent["next_close"].div(adjacent["close"]).sub(1)
    threshold_diagnostics = {}
    for basis_points in (1, 2, 3, 5, 10):
        threshold = basis_points / 10_000
        valid = adjacent["next_is_exact"].fillna(False)
        side = adjacent.loc[valid, "next_return"].abs() <= threshold
        threshold_diagnostics[str(basis_points)] = {
            "sideways_percentage": float(side.mean() * 100) if len(side) else 0.0,
            "down_percentage": float(
                (adjacent.loc[valid, "next_return"] < -threshold).mean() * 100
            ) if valid.sum() else 0.0,
            "up_percentage": float(
                (adjacent.loc[valid, "next_return"] > threshold).mean() * 100
            ) if valid.sum() else 0.0,
        }

    monthly_target = {}
    monthly_index = pd.DatetimeIndex(dataset.index)
    for month, group in dataset.groupby(monthly_index.strftime("%Y-%m")):
        counts = group["target"].value_counts()
        monthly_target[str(month)] = {
            name: {
                "count": int(counts.get(class_id, 0)),
                "percentage": float(100 * counts.get(class_id, 0) / len(group)),
            }
            for class_id, name in enumerate(CLASS_NAMES)
        }

    report = {
        "generated_at": datetime.now().isoformat(),
        "test_period": {
            "first": test.index.min().isoformat(),
            "last": test.index.max().isoformat(),
            "rows": len(test),
        },
        "model": model_metrics,
        "actual_class_distribution": actual_distribution,
        "predicted_class_distribution": predicted_distribution,
        "baselines": baselines,
        "feature_importance": {
            "top_20_gain": top_gain,
            "top_20_split": top_split,
            "zero_importance_features": zero_importance,
            "grouped_gain": grouped_gain,
            "grouped_split": grouped_split,
        },
        "redundant_features": redundant_pairs[:40],
        "probability": probability,
        "time_performance": time_report,
        "threshold_diagnostics": threshold_diagnostics,
        "monthly_target_distribution": monthly_target,
    }
    return report


def write_diagnostic_report(report: dict[str, Any], report_dir: Path) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "nifty_model_diagnostics.json"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    model = report["model"]
    md = [
        "# NIFTY 50 LightGBM Model Diagnostic Report",
        "",
        "## Test period",
        f"- Range: {report['test_period']['first']} to {report['test_period']['last']}",
        f"- Rows: {report['test_period']['rows']}",
        "",
        "## Current model",
        f"- Accuracy: {model['accuracy']:.6f}",
        f"- Balanced accuracy: {model['balanced_accuracy']:.6f}",
        f"- Macro F1: {model['macro_f1']:.6f}",
        f"- Weighted F1: {model['weighted_f1']:.6f}",
        f"- Multiclass log loss: {model['multiclass_log_loss']:.6f}",
        f"- Multiclass Brier score: {model['multiclass_brier_score']:.6f}",
        "",
        "## Class-wise test results",
        "",
        "| Class | Precision | Recall | F1 | Support |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in CLASS_NAMES:
        values = model["class_metrics"][name]
        md.append(
            f"| {name} | {values['precision']:.6f} | {values['recall']:.6f} "
            f"| {values['f1']:.6f} | {values['support']} |"
        )
    md.extend([
        "",
        "Actual versus predicted distribution:",
        f"- Actual: {json.dumps(report['actual_class_distribution'], sort_keys=True)}",
        f"- Predicted: {json.dumps(report['predicted_class_distribution'], sort_keys=True)}",
        "",
        "## Baseline comparison",
        "",
        "| Model | Accuracy | Balanced accuracy | Macro F1 |",
        "|---|---:|---:|---:|",
    ])
    md.append(
        f"| LightGBM | {model['accuracy']:.6f} | {model['balanced_accuracy']:.6f} | {model['macro_f1']:.6f} |"
    )
    for name in ("majority", "previous_candle_direction"):
        baseline = report["baselines"][name]
        md.append(
            f"| {name} | {baseline['accuracy']:.6f} | {baseline['balanced_accuracy']:.6f} "
            f"| {baseline['macro_f1']:.6f} |"
        )
    md.extend([
        "",
        "## Top gain features",
        "",
        "| Rank | Feature | Gain | Split count |",
        "|---:|---|---:|---:|",
    ])
    for rank, row in enumerate(report["feature_importance"]["top_20_gain"], start=1):
        md.append(
            f"| {rank} | {row['feature']} | {row['gain']:.6f} | {row['split']} |"
        )
    md.extend([
        "",
        "## Top split-count features",
        "",
        "| Rank | Feature | Split count | Gain |",
        "|---:|---|---:|---:|",
    ])
    for rank, row in enumerate(report["feature_importance"]["top_20_split"], start=1):
        md.append(
            f"| {rank} | {row['feature']} | {row['split']} | {row['gain']:.6f} |"
        )
    md.extend([
        "",
        "## Probability analysis",
        f"- Mean confidence: {report['probability']['confidence_distribution']['mean']:.6f}",
        f"- Median confidence: {report['probability']['confidence_distribution']['median']:.6f}",
        f"- Maximum confidence: {report['probability']['confidence_distribution']['maximum']:.6f}",
        "",
        "| Confidence bucket | Count | Percentage | Accuracy | Mean confidence |",
        "|---|---:|---:|---:|---:|",
    ])
    for bucket in report["probability"]["confidence_buckets"]:
        md.append(
            f"| {bucket['range']} | {bucket['count']} | "
            f"{bucket['percentage']:.2f}% | {bucket['accuracy']:.6f} | "
            f"{bucket['mean_confidence']:.6f} |"
        )
    md.extend([
        "",
        "## Feature categories",
        "",
        "| Category | Gain sum | Split sum |",
        "|---|---:|---:|",
    ])
    for category in ("technical_indicators", "price_action", "market_structure", "other"):
        md.append(
            f"| {category} | "
            f"{report['feature_importance']['grouped_gain'][category]:.6f} | "
            f"{report['feature_importance']['grouped_split'][category]} |"
        )
    md.extend([
        "",
        "### Zero-importance features",
        "",
    ])
    for feature in report["feature_importance"]["zero_importance_features"]:
        md.append(f"- `{feature}`")
    md.extend([
        "",
        "### Most redundant correlated pairs (absolute correlation >= 0.90)",
        "",
        "| Left feature | Right feature | Absolute correlation |",
        "|---|---|---:|",
    ])
    for pair in report["redundant_features"][:15]:
        md.append(
            f"| {pair['left']} | {pair['right']} | "
            f"{pair['absolute_correlation']:.6f} |"
        )
    md.extend([
        "",
        "## 2-basis-point target threshold sensitivity",
        "",
        "| Alternative threshold | DOWN % | SIDEWAYS % | UP % |",
        "|---|---:|---:|---:|",
    ])
    for basis_points, values in sorted(
        report["threshold_diagnostics"].items(), key=lambda item: int(item[0])
    ):
        md.append(
            f"| {basis_points} bps | {values['down_percentage']:.2f}% | "
            f"{values['sideways_percentage']:.2f}% | "
            f"{values['up_percentage']:.2f}% |"
        )
    md.extend([
        "",
        "## Monthly test performance",
        "",
        "| Month | Rows | Accuracy |",
        "|---|---:|---:|",
    ])
    for month, values in report["time_performance"]["monthly"].items():
        md.append(f"| {month} | {values['rows']} | {values['accuracy']:.6f} |")
    md.extend([
        "",
        "## Market session test performance",
        "",
        "| Session | Rows | Accuracy |",
        "|---|---:|---:|",
    ])
    for session, values in report["time_performance"]["session_period"].items():
        md.append(
            f"| {session} | {values['rows']} | {values['accuracy']:.6f} |"
        )
    md.extend([
        "",
        "The test period begins at 13:40 IST, so it contains no morning or "
        "midday session rows. Session-period conclusions are therefore limited.",
        "",
        "## Identified weaknesses",
        "- The model remains close to the random/majority level and is not profitable evidence.",
        "- DOWN has the lowest test recall in the shown confusion matrix.",
        "- SIDEWAYS is the strongest predicted class, but this may reflect class prevalence.",
        "- Several OHLC/EMA/Bollinger features are highly redundant; feature selection is a candidate experiment.",
        "- Zero/near-zero split features are candidates for removal, not immediate deletion.",
        "- Probability confidence buckets and reliability points should be checked before calibration.",
        "",
        "## Recommended next experiments",
        "- Validate on a newer rolling time window before changing features.",
        "- Remove redundant feature groups using validation-only ablation.",
        "- Test different sideways thresholds only on validation data.",
        "- Test class weights and probability calibration on validation data.",
        "- Compare monotonic, lag, or session-aware feature variants.",
        "- Do not tune against this untouched test partition.",
    ])
    md_path = report_dir / "NIFTY_MODEL_DIAGNOSTIC_REPORT.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    return json_path, md_path
