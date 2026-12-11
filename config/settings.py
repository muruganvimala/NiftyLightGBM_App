"""Environment-backed project settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return default if value is None else int(value)


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return default if value is None else float(value)


@dataclass(frozen=True)
class Settings:
    root_dir: Path = ROOT_DIR
    api_key: str = os.getenv("ANGEL_API_KEY", "")
    client_code: str = os.getenv("ANGEL_CLIENT_CODE", "")
    pin: str = os.getenv("ANGEL_PIN", "")
    totp_secret: str = os.getenv("ANGEL_TOTP_SECRET", "")
    instrument_master_url: str = os.getenv(
        "ANGEL_INSTRUMENT_MASTER_URL",
        "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json",
    )
    exchange: str = os.getenv("ANGEL_EXCHANGE", "NSE")
    index_name: str = os.getenv("INDEX_NAME", "NIFTY")
    candle_interval: str = "FIVE_MINUTE"
    history_window_days: int = _env_int("HISTORY_WINDOW_DAYS", 7)
    api_min_interval_seconds: float = _env_float("API_MIN_INTERVAL_SECONDS", 1.0)
    api_max_retries: int = _env_int("API_MAX_RETRIES", 3)
    derivatives_collection_interval_minutes: int = _env_int(
        "DERIVATIVES_COLLECTION_INTERVAL_MINUTES", 5
    )
    derivatives_collection_delay_seconds: int = _env_int(
        "DERIVATIVES_COLLECTION_DELAY_SECONDS", 10
    )
    derivatives_max_staleness_minutes: int = _env_int(
        "DERIVATIVES_MAX_STALENESS_MINUTES", 5
    )
    decision_max_index_delay_seconds: int = _env_int(
        "DECISION_MAX_INDEX_DELAY_SECONDS", 120
    )
    decision_max_futures_delay_seconds: int = _env_int(
        "DECISION_MAX_FUTURES_DELAY_SECONDS", 120
    )
    decision_max_oi_delay_seconds: int = _env_int(
        "DECISION_MAX_OI_DELAY_SECONDS", 120
    )
    decision_max_options_age_seconds: int = _env_int(
        "DECISION_MAX_OPTIONS_AGE_SECONDS", 300
    )
    decision_options_max_wait_seconds: int = _env_int(
        "DECISION_OPTIONS_MAX_WAIT_SECONDS", 30
    )
    incremental_collection_enabled: bool = os.getenv(
        "INCREMENTAL_COLLECTION", "1"
    ).strip().lower() not in {"0", "false", "no", "off"}
    incremental_overlap_candles: int = _env_int("INCREMENTAL_OVERLAP_CANDLES", 2)
    nse_holidays: str = os.getenv("NSE_HOLIDAYS", "")
    nse_calendar_path: str = os.getenv("NSE_CALENDAR_PATH", "")
    max_prediction_age_minutes: int = _env_int("MAX_PREDICTION_AGE_MINUTES", 15)
    sideways_threshold: float = _env_float("SIDEWAYS_THRESHOLD", 0.0002)
    train_fraction: float = _env_float("TRAIN_FRACTION", 0.70)
    validation_fraction: float = _env_float("VALIDATION_FRACTION", 0.15)
    random_state: int = _env_int("RANDOM_STATE", 42)
    fee_bps: float = _env_float("BACKTEST_FEE_BPS", 2.0)
    market_open: time = time(9, 15)
    market_close: time = time(15, 30)

    @property
    def raw_dir(self) -> Path:
        return self.root_dir / "data" / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.root_dir / "data" / "processed"

    @property
    def predictions_dir(self) -> Path:
        return self.root_dir / "data" / "predictions"

    @property
    def reports_dir(self) -> Path:
        return self.root_dir / "reports"

    @property
    def models_dir(self) -> Path:
        return self.root_dir / "models"

    @property
    def logs_dir(self) -> Path:
        return self.root_dir / "logs"

    @property
    def raw_candles_path(self) -> Path:
        return self.raw_dir / "nifty_5min.csv"

    @property
    def model_path(self) -> Path:
        return self.models_dir / "nifty_lightgbm.joblib"

    @property
    def nse_calendar_file(self) -> Path:
        configured = self.nse_calendar_path.strip()
        return Path(configured) if configured else self.root_dir / "config" / "nse_calendar.json"


settings = Settings()
