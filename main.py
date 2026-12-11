"""Command-line entry point for data collection, training, prediction, and backtesting."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from config.settings import settings
from src.angel.angel_client import AngelClient
from src.angel.derivatives_data import (
    IST,
    DerivativesDataCollector,
    validate_futures_collection,
)
from src.angel.derivatives_scheduler import (
    CalendarCoverageError,
    CollectionAlreadyRunningError,
    DerivativesCollectionScheduler,
)
from src.angel.historical_data import (
    HistoricalDataFetcher,
    save_historical_dataset,
    trading_windows_complete,
)
from src.angel.index_data import ProspectiveIndexCandleCollector
from src.angel.instrument_master import InstrumentMaster
from src.backtesting.backtest import backtest
from src.prediction.predict import predict_latest
from src.preprocessing.data_cleaner import DataCleaner
from src.preprocessing.dataset_builder import prepare_ml_dataset
from src.training.train import train_model
from src.training.train import train_processed_dataset
from src.diagnostics.model_diagnostics import (
    generate_diagnostics,
    write_diagnostic_report,
)
from src.experiments.controlled_experiments import run_controlled_experiments
from src.experiments.derivatives_experiments import run_derivatives_coverage_audit
from src.utils.logger import get_logger
from src.utils.trading_calendar import COLLECT_OK, resolve_calendar

logger = get_logger(__name__)

COLLECTION_EXIT_CODES = {
    "completed": 0,
    "outside_market_hours": 0,
    "unsupported_session": 0,
    "partial": 2,
    "failed": 1,
    "calendar_not_covered": 1,
    "unverified_calendar": 1,
}


def _read_candles(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Candle file not found: {path}. Run the fetch command first.")
    frame = pd.read_csv(path, parse_dates=["timestamp"])
    return DataCleaner().clean(frame)


def command_fetch(args: argparse.Namespace) -> None:
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)
    if start > end:
        raise ValueError("--start must be on or before --end.")
    existing = pd.DataFrame()
    if settings.raw_candles_path.exists():
        existing = pd.read_csv(
            settings.raw_candles_path, parse_dates=["timestamp"]
        )
    complete_windows, incomplete_windows = trading_windows_complete(
        existing, start, end
    )
    if complete_windows:
        print(
            f"Resume: skipping {len(complete_windows)} complete date window(s)."
        )
    if not incomplete_windows:
        print("Resume: requested range is already complete; no API requests made.")
        return

    with AngelClient() as client:
        instrument = InstrumentMaster().resolve_nifty_index(
            refresh=args.refresh_master
        )
        downloader = HistoricalDataFetcher(client)
        downloaded_frames = []
        api_requests_made = 0
        api_requests_successful = 0
        api_requests_failed = 0
        failed_dates: list[str] = []
        for window_start, window_end in incomplete_windows:
            try:
                batch, stats = downloader.fetch_range_with_progress(
                    instrument["token"],
                    window_start,
                    window_end,
                    exchange=instrument["exchange"],
                )
                downloaded_frames.append(batch)
                api_requests_made += stats["api_requests_made"]
                api_requests_successful += stats["api_requests_successful"]
                api_requests_failed += stats["api_requests_failed"]
                failed_dates.extend(stats["failed_dates"])
            except Exception as exc:
                api_requests_made += 1
                api_requests_failed += 1
                failed_dates.append(
                    f"{window_start.isoformat()}:{window_end.isoformat()}:{type(exc).__name__}"
                )
                logger.warning(
                    "Failed to download window %s through %s.",
                    window_start,
                    window_end,
                )
    if not downloaded_frames:
        raise RuntimeError(
            "No requested date windows downloaded successfully; existing CSV was not changed."
        )
    downloaded = pd.concat(downloaded_frames)
    api_stats = {
        "api_requests_made": api_requests_made,
        "api_requests_successful": api_requests_successful,
        "api_requests_failed": api_requests_failed,
        "failed_dates": failed_dates,
    }
    report = save_historical_dataset(
        settings.raw_candles_path,
        downloaded,
        requested_start=start,
        requested_end=end,
        api_stats=api_stats,
    )
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = settings.reports_dir / "nifty_historical_quality.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        "Fetch complete: "
        f"{report['total_candle_count']} total candles; "
        f"{api_requests_successful} successful requests; "
        f"{api_requests_failed} failed requests."
    )
    print(f"Quality report: {report_path}")
    logger.info(
        "Saved validated historical dataset to %s.",
        settings.raw_candles_path,
    )


def command_train(_: argparse.Namespace) -> None:
    processed_path = settings.processed_dir / "nifty_ml_dataset.csv"
    if processed_path.exists():
        result = train_processed_dataset(processed_path)
    else:
        result = train_model(_read_candles(settings.raw_candles_path))
    print(json.dumps(result, indent=2))


def command_predict(_: argparse.Namespace) -> None:
    prediction = predict_latest(_read_candles(settings.raw_candles_path))
    settings.predictions_dir.mkdir(parents=True, exist_ok=True)
    output = settings.predictions_dir / "latest_prediction.json"
    output.write_text(json.dumps(prediction, indent=2), encoding="utf-8")
    print(json.dumps(prediction, indent=2))


def command_backtest(_: argparse.Namespace) -> None:
    results, summary = backtest(_read_candles(settings.raw_candles_path))
    settings.processed_dir.mkdir(parents=True, exist_ok=True)
    results.to_csv(settings.processed_dir / "backtest.csv", index_label="timestamp")
    print(json.dumps(summary, indent=2))


def command_prepare(_: argparse.Namespace) -> None:
    dataset, report, _ = prepare_ml_dataset(settings.raw_candles_path)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = settings.reports_dir / "nifty_ml_dataset_quality.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"Processed dataset: {len(dataset)} usable samples, "
        f"{report['feature_count']} features."
    )
    print(
        "Class distribution: "
        + ", ".join(
            f"{name}={values['count']} ({values['percentage']:.2f}%)"
            for name, values in report["class_distribution"].items()
        )
    )
    print(f"Quality report: {report_path}")


def command_diagnose(_: argparse.Namespace) -> None:
    report = generate_diagnostics(
        settings.processed_dir / "nifty_ml_dataset.csv",
        settings.model_path,
    )
    _, markdown_path = write_diagnostic_report(report, settings.reports_dir)
    print(
        "Diagnostic report: "
        f"{markdown_path}"
    )


def command_experiments(_: argparse.Namespace) -> None:
    report = run_controlled_experiments()
    print(f"Experiment report: {Path(report['artifact_root']) / 'experiment_report.json'}")
    print(f"Candidate decision: {report['candidate_freeze']['decision']}")
    print(f"Selected candidate: {report['candidate_freeze']['selected_candidate']}")


def command_fetch_futures(args: argparse.Namespace) -> None:
    start = date.fromisoformat(args.start)
    now = datetime.now(IST)
    end = date.fromisoformat(args.end) if args.end else now.date() - timedelta(days=1)
    expiry = date.fromisoformat(args.expiry) if args.expiry else None
    calendar = resolve_calendar()
    validate_futures_collection(calendar, start, end, now, prospective=False)
    with AngelClient() as client:
        report = DerivativesDataCollector(client, calendar=calendar).fetch_futures(
            start,
            end,
            expiry=expiry,
            refresh_master=args.refresh_master,
        )
    print(json.dumps(report, indent=2))


def command_snapshot_options(args: argparse.Namespace) -> None:
    expiry = date.fromisoformat(args.expiry) if args.expiry else None
    calendar = resolve_calendar()
    status, _, reason = calendar.collection_status(datetime.now(IST).date())
    if status != COLLECT_OK:
        # A live options snapshot is prospective data: never store one on a non-session date.
        print(json.dumps({"status": status, "reason": reason, **calendar.metadata()}, indent=2))
        return
    with AngelClient() as client:
        report = DerivativesDataCollector(client, calendar=calendar).snapshot_options(
            expiry=expiry,
            refresh_master=args.refresh_master,
        )
    print(json.dumps(report, indent=2))


def command_collect_derivatives(args: argparse.Namespace) -> int:
    expiry = date.fromisoformat(args.expiry) if args.expiry else None
    if args.once:
        outside_market_hours = DerivativesCollectionScheduler.outside_market_hours_result(
            delay_seconds=args.delay_seconds,
        )
        if outside_market_hours is not None:
            print(json.dumps(outside_market_hours, indent=2))
            return COLLECTION_EXIT_CODES.get(outside_market_hours.get("status"), 1)
    calendar = resolve_calendar()
    with AngelClient() as client:
        scheduler = DerivativesCollectionScheduler(
            DerivativesDataCollector(client, calendar=calendar),
            interval_minutes=args.interval_minutes,
            delay_seconds=args.delay_seconds,
            expiry=expiry,
            index_collector=ProspectiveIndexCandleCollector(client, calendar=calendar),
            calendar=calendar,
        )
        if args.once:
            result = scheduler.collect_once()
            print(json.dumps(result, indent=2))
            return COLLECTION_EXIT_CODES.get(result.get("status"), 1)
        else:
            try:
                scheduler.run_forever(stop_after_close=args.stop_after_close)
            except CollectionAlreadyRunningError as exc:
                print(str(exc))
                return COLLECTION_EXIT_CODES["failed"]
            except CalendarCoverageError as exc:
                print(str(exc))
                return COLLECTION_EXIT_CODES["calendar_not_covered"]
            except KeyboardInterrupt:
                print("Collection stopped by operator.")
    return COLLECTION_EXIT_CODES["completed"]


def command_derivatives_audit(_: argparse.Namespace) -> None:
    report = run_derivatives_coverage_audit()
    print(f"Derivatives experiment report: {report['artifacts']['artifact_root']}")
    print(f"Status: {report['status']}")
    print(f"Reason: {report['reason']}")
    print(f"Production artifacts preserved: {report['production_preserved']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="NIFTY 50 next 5-minute direction research pipeline.")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch_parser = commands.add_parser("fetch", help="Download and validate historical NIFTY candles.")
    fetch_parser.add_argument("--start", required=True, help="Start date (YYYY-MM-DD), inclusive.")
    fetch_parser.add_argument("--end", help="End date (YYYY-MM-DD), inclusive; defaults to yesterday.")
    fetch_parser.add_argument(
        "--refresh-master", action="store_true", help="Download a fresh Angel One instrument master."
    )
    fetch_parser.set_defaults(handler=command_fetch)
    train_parser = commands.add_parser("train", help="Train/evaluate the chronological LightGBM model.")
    train_parser.set_defaults(handler=command_train)
    predict_parser = commands.add_parser("predict", help="Classify the next candle from latest saved data.")
    predict_parser.set_defaults(handler=command_predict)
    backtest_parser = commands.add_parser("backtest", help="Run the historical paper backtest.")
    backtest_parser.set_defaults(handler=command_backtest)
    prepare_parser = commands.add_parser(
        "prepare",
        help="Build the processed ML feature/target dataset without training.",
    )
    prepare_parser.set_defaults(handler=command_prepare)
    diagnose_parser = commands.add_parser(
        "diagnose",
        help="Generate read-only diagnostics for the frozen real-data test partition.",
    )
    diagnose_parser.set_defaults(handler=command_diagnose)
    experiments_parser = commands.add_parser(
        "experiments",
        help="Run isolated validation-only LightGBM experiments and freeze a candidate.",
    )
    experiments_parser.set_defaults(handler=command_experiments)
    futures_parser = commands.add_parser(
        "fetch-futures",
        help="Fetch read-only OHLCV and historical OI for one resolved NIFTY futures contract.",
    )
    futures_parser.add_argument("--start", required=True, help="Start date (YYYY-MM-DD), inclusive.")
    futures_parser.add_argument("--end", help="End date (YYYY-MM-DD), inclusive; defaults to yesterday.")
    futures_parser.add_argument(
        "--expiry",
        help="Exact current-master contract expiry (YYYY-MM-DD); defaults to nearest unexpired future.",
    )
    futures_parser.add_argument(
        "--refresh-master", action="store_true", help="Download a fresh Angel One instrument master."
    )
    futures_parser.set_defaults(handler=command_fetch_futures)
    options_parser = commands.add_parser(
        "snapshot-options",
        help="Capture a read-only FULL quote snapshot for one NIFTY options expiry.",
    )
    options_parser.add_argument(
        "--expiry",
        help="Exact current-master options expiry (YYYY-MM-DD); defaults to nearest unexpired expiry.",
    )
    options_parser.add_argument(
        "--refresh-master", action="store_true", help="Download a fresh Angel One instrument master."
    )
    options_parser.set_defaults(handler=command_snapshot_options)
    collect_parser = commands.add_parser(
        "collect-derivatives",
        help="Prospectively collect NIFTY index, futures, and options during market hours.",
    )
    collect_parser.add_argument(
        "--interval-minutes",
        type=int,
        default=settings.derivatives_collection_interval_minutes,
        help="Collection cadence in minutes (default from DERIVATIVES_COLLECTION_INTERVAL_MINUTES).",
    )
    collect_parser.add_argument(
        "--delay-seconds",
        type=int,
        default=settings.derivatives_collection_delay_seconds,
        help="Wait after each completed interval before querying (default from DERIVATIVES_COLLECTION_DELAY_SECONDS).",
    )
    collect_parser.add_argument(
        "--expiry",
        help="Exact current-master futures/options expiry (YYYY-MM-DD).",
    )
    collect_parser.add_argument(
        "--once",
        action="store_true",
        help="Collect one snapshot now if the exchange is open; otherwise skip.",
    )
    collect_parser.add_argument(
        "--stop-after-close",
        action="store_true",
        help="Continuous mode: exit after the last market-hours slot instead of waiting for the next session.",
    )
    collect_parser.set_defaults(handler=command_collect_derivatives)
    derivatives_parser = commands.add_parser(
        "derivatives-audit",
        help="Create isolated derivative datasets and check chronological coverage gates.",
    )
    derivatives_parser.set_defaults(handler=command_derivatives_audit)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = args.handler(args)
    return result if type(result) is int else 0


if __name__ == "__main__":
    raise SystemExit(main())
