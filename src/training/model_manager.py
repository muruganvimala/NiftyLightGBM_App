"""Versioned model bundle persistence."""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import joblib

from config.settings import settings


class ModelManager:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings.model_path

    def save(self, model: Any, feature_names: list[str], classes: list[str] | list[int]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backup_path = None
        if self.path.exists():
            backup_path = self.path.with_suffix(
                self.path.suffix
                + ".backup-"
                + datetime.now().strftime("%Y%m%d-%H%M%S")
            )
            shutil.copy2(self.path, backup_path)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        joblib.dump(
            {
                "model": model,
                "feature_names": feature_names,
                "classes": classes,
                "format_version": 1,
            },
            temporary,
        )
        os.replace(temporary, self.path)

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            raise FileNotFoundError(f"Trained model not found: {self.path}")
        bundle = joblib.load(self.path)
        required = {"model", "feature_names", "classes", "format_version"}
        if not isinstance(bundle, dict) or not required.issubset(bundle):
            raise ValueError(f"Invalid model bundle: {self.path}")
        if bundle["format_version"] != 1:
            raise ValueError(f"Unsupported model bundle version: {bundle['format_version']}")
        return bundle
