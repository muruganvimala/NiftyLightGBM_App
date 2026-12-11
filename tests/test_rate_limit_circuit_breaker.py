from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src.angel.angel_client import AngelAPIError, AngelClient, ReadOnlyMarketDataAPI
from src.angel.derivatives_scheduler import (
    DerivativesCollectionScheduler,
    rate_limit_exhausted,
)

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 10, 12, 10, 10, tzinfo=IST)


def diagnostic(**overrides: object) -> dict:
    base = {
        "retry_reason": "provider_rate_limit",
        "retryable": True,
        "attempt": 4,
        "max_retries": 3,
    }
    base.update(overrides)
    return base


class FailingSDK:
    def __init__(self, message: str = "Access denied because of exceeding access rate") -> None:
        self.calls = 0
        self.message = message

    def getCandleData(self, *args: object, **kwargs: object) -> dict:
        self.calls += 1
        raise Exception(self.message)

    def getOIData(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("not used")

    def getMarketData(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("not used")


class StubIndex:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def collect(self) -> dict:
        self.calls += 1
        if self.error:
            raise self.error
        return {"status": "completed"}


class StubCollector:
    def __init__(self, futures_error: Exception | None = None) -> None:
        self.futures_error = futures_error
        self.futures_calls = 0
        self.options_calls = 0

    def fetch_futures(self, *args: object, **kwargs: object) -> dict:
        self.futures_calls += 1
        if self.futures_error:
            raise self.futures_error
        return {"status": "completed"}

    def snapshot_options(self, *args: object, **kwargs: object) -> dict:
        self.options_calls += 1
        return {"status": "completed"}


def api_error(**overrides: object) -> AngelAPIError:
    return AngelAPIError("failed", diagnostic=diagnostic(**overrides))


def cycle(index: StubIndex, collector: StubCollector) -> dict:
    scheduler = DerivativesCollectionScheduler(
        collector, index_collector=index, holidays="", clock=lambda: NOW
    )
    with patch("src.angel.derivatives_scheduler._update_quality_report"):
        return scheduler.collect_once(NOW)


class CircuitBreakerTests(unittest.TestCase):
    def test_exhausted_rate_limit_skips_futures_but_not_options(self) -> None:
        index, collector = StubIndex(api_error()), StubCollector()
        result = cycle(index, collector)
        self.assertTrue(result["rate_limit_circuit_open"])
        self.assertEqual(collector.futures_calls, 0)
        self.assertEqual(collector.options_calls, 1)
        self.assertEqual(result["futures"]["status"], "skipped")
        self.assertEqual(result["futures"]["skip_reason"], "rate_limit_circuit_open")
        self.assertEqual(result["index"]["status"], "failed")
        self.assertEqual(result["index"]["api_diagnostic"]["retry_reason"], "provider_rate_limit")
        self.assertEqual(result["status"], "partial")

    def test_non_rate_limit_failure_does_not_open_circuit(self) -> None:
        index = StubIndex(api_error(retry_reason="transient_http_status", retryable=True))
        collector = StubCollector()
        result = cycle(index, collector)
        self.assertFalse(result["rate_limit_circuit_open"])
        self.assertEqual(collector.futures_calls, 1)

    def test_non_retryable_error_does_not_open_circuit(self) -> None:
        index = StubIndex(api_error(retryable=False))
        result = cycle(index, StubCollector())
        self.assertFalse(result["rate_limit_circuit_open"])

    def test_unexhausted_retries_do_not_open_circuit(self) -> None:
        self.assertFalse(
            rate_limit_exhausted({"status": "failed", "api_diagnostic": diagnostic(attempt=2)})
        )

    def test_missing_diagnostic_does_not_open_circuit(self) -> None:
        index = StubIndex(RuntimeError("boom"))
        collector = StubCollector()
        result = cycle(index, collector)
        self.assertFalse(result["rate_limit_circuit_open"])
        self.assertEqual(collector.futures_calls, 1)

    def test_futures_rate_limit_reports_diagnostic_and_still_tries_options(self) -> None:
        collector = StubCollector(futures_error=api_error())
        result = cycle(StubIndex(), collector)
        self.assertEqual(result["futures"]["status"], "failed")
        self.assertEqual(result["futures"]["api_diagnostic"]["retry_reason"], "provider_rate_limit")
        self.assertTrue(result["rate_limit_circuit_open"])
        self.assertEqual(collector.options_calls, 1)

    def test_circuit_resets_next_cycle(self) -> None:
        index, collector = StubIndex(api_error()), StubCollector()
        scheduler = DerivativesCollectionScheduler(
            collector, index_collector=index, holidays="", clock=lambda: NOW
        )
        with patch("src.angel.derivatives_scheduler._update_quality_report"):
            first = scheduler.collect_once(NOW)
            index.error = None
            second = scheduler.collect_once(NOW)
        self.assertTrue(first["rate_limit_circuit_open"])
        self.assertFalse(second["rate_limit_circuit_open"])
        self.assertEqual(collector.futures_calls, 1)

    def test_skipped_futures_with_failed_index_is_failed_cycle_only_if_all_fail(self) -> None:
        collector = StubCollector()
        collector.snapshot_options = lambda *a, **k: {"status": "failed"}  # type: ignore[method-assign]
        result = cycle(StubIndex(api_error()), collector)
        self.assertEqual(result["status"], "failed")


class RealClientRetryTests(unittest.TestCase):
    def make_client(self, sdk: FailingSDK) -> AngelClient:
        client = AngelClient(min_interval_seconds=1.0, max_retries=3)
        client._market_data_api = ReadOnlyMarketDataAPI(sdk)
        return client

    def test_confirmed_rate_limit_retries_are_bounded_and_trip_breaker(self) -> None:
        sdk = FailingSDK()
        client = self.make_client(sdk)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError) as ctx:
                client.request(client._market_data_api.getCandleData, {})
        self.assertEqual(sdk.calls, 4)
        self.assertTrue(
            rate_limit_exhausted({"status": "failed", "api_diagnostic": ctx.exception.diagnostic})
        )

    def test_unrelated_exception_is_not_retried_or_tripping(self) -> None:
        sdk = FailingSDK("some parsing problem")
        client = self.make_client(sdk)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError) as ctx:
                client.request(client._market_data_api.getCandleData, {})
        self.assertEqual(sdk.calls, 1)
        self.assertFalse(
            rate_limit_exhausted({"status": "failed", "api_diagnostic": ctx.exception.diagnostic})
        )


if __name__ == "__main__":
    unittest.main()
