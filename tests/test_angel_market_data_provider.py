"""Offline tests for the fail-closed Angel One provider adapter."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from src.angel.market_data_provider import (
    AngelAdapterError,
    AngelOneMarketDataProvider,
    map_raw_response,
)
from src.market_data import (
    CandleValidationError,
    CapabilityError,
    CapabilityStatus,
    EvidenceStatus,
    IMarketDataProvider,
    ProviderCapabilities,
    TimestampConvention,
    validate_candles,
)

FIVE_MINUTES = timedelta(minutes=5)
OBSERVED_AT = datetime(2025, 2, 1, 4, 0, tzinfo=timezone.utc)
RAW_RESPONSE = (
    b'{"status":true,"data":['
    b'["2025-02-01T09:15:00+05:30",100,102,99,101,0],'
    b'["2025-02-01T09:20:00+05:30",101,103,100,102,null]]}'
)


def map_fixture(raw: bytes = RAW_RESPONSE, *, retrieved_at: datetime = OBSERVED_AT):
    return map_raw_response(
        raw,
        instrument="NIFTY 50",
        series="unknown",
        interval=FIVE_MINUTES,
        retrieved_at=retrieved_at,
    )


def response_with_row(row: list[object]) -> bytes:
    return json.dumps({"status": True, "data": [row]}).encode("utf-8")


class AngelAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fetcher = Mock()
        self.provider = AngelOneMarketDataProvider(self.fetcher)

    def test_unknown_capability_prevents_fetch(self) -> None:
        provider: IMarketDataProvider = self.provider
        capabilities = provider.capabilities("NIFTY 50", "unknown", FIVE_MINUTES)
        self.assertIs(capabilities.native_historical, CapabilityStatus.UNKNOWN)
        self.assertIs(capabilities.native_live_candles, CapabilityStatus.UNKNOWN)
        with self.assertRaises(CapabilityError):
            provider.fetch_history(
                "NIFTY 50", "unknown", FIVE_MINUTES, OBSERVED_AT, OBSERVED_AT + FIVE_MINUTES
            )
        self.fetcher.fetch.assert_not_called()

    def test_even_a_verified_override_cannot_bypass_provenance_blocker(self) -> None:
        verified = ProviderCapabilities(native_historical=CapabilityStatus.VERIFIED)
        with patch.object(self.provider, "capabilities", return_value=verified):
            with self.assertRaisesRegex(AngelAdapterError, "raw response bytes"):
                self.provider.fetch_history(
                    "NIFTY 50", "unknown", FIVE_MINUTES, OBSERVED_AT, OBSERVED_AT + FIVE_MINUTES
                )
        self.fetcher.fetch.assert_not_called()

    def test_unknown_remains_default_for_other_requested_intervals(self) -> None:
        for interval in (timedelta(minutes=1), FIVE_MINUTES, timedelta(days=1)):
            with self.subTest(interval=interval):
                self.assertIs(
                    self.provider.capabilities("NIFTY 50", "unknown", interval).native_historical,
                    CapabilityStatus.UNKNOWN,
                )


class AngelResponseMappingTests(unittest.TestCase):
    def test_mapping_preserves_raw_provenance_and_unknown_timestamp_semantics(self) -> None:
        candles = map_fixture()
        self.assertEqual(len(candles), 2)
        first, second = candles
        self.assertEqual(first.provider, "angel_one")
        self.assertEqual((first.instrument, first.series, first.interval), ("NIFTY 50", "unknown", FIVE_MINUTES))
        self.assertEqual(first.raw_timestamp, "2025-02-01T09:15:00+05:30")
        self.assertEqual((first.open, first.high, first.low, first.close), (100, 102, 99, 101))
        self.assertEqual(first.volume, 0)
        self.assertIsNone(second.volume)
        self.assertEqual(first.retrieved_at, OBSERVED_AT)
        self.assertEqual(first.raw_response_sha256, hashlib.sha256(RAW_RESPONSE).hexdigest())
        self.assertEqual(second.raw_response_sha256, first.raw_response_sha256)
        self.assertIsNone(first.timestamp_timezone)
        self.assertIs(first.timezone_status, EvidenceStatus.UNKNOWN)
        self.assertIs(first.timestamp_convention, TimestampConvention.UNKNOWN)
        self.assertIs(first.convention_status, EvidenceStatus.UNKNOWN)
        self.assertIsNone(first.timestamp)
        with self.assertRaisesRegex(CandleValidationError, "not verified"):
            validate_candles(candles, expected_timestamps=[OBSERVED_AT])

    def test_rejects_unsuccessful_or_malformed_responses(self) -> None:
        cases = (
            b'not-json',
            b'{"status":false,"data":[]}',
            b'{"data":[]}',
            b'{"status":true,"data":[]}',
            b'{"status":true,"data":null}',
            b'{"status":true,"data":[["2025-02-01T09:15:00",100]]}',
            b'{"status":true,"data":[{"open":100}]}',
        )
        for raw in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(AngelAdapterError):
                    map_fixture(raw)

    def test_hash_covers_exact_bytes_not_reserialized_json(self) -> None:
        reformatted = json.dumps(json.loads(RAW_RESPONSE), indent=2).encode("utf-8")
        self.assertNotEqual(map_fixture()[0].raw_response_sha256, map_fixture(reformatted)[0].raw_response_sha256)

    def test_rejects_bad_prices_and_volume(self) -> None:
        for index, value in (
            (0, ""), (1, None), (1, True), (1, 0), (2, 99),
            (3, 104), (4, "nan"), (4, "inf"), (5, -1), (5, "invalid"),
        ):
            row: list[object] = ["2025-02-01T09:15:00", 100, 102, 99, 101, 0]
            row[index] = value
            with self.subTest(index=index, value=value):
                with self.assertRaises(AngelAdapterError):
                    map_fixture(response_with_row(row))

    def test_requires_observed_timezone_aware_retrieval_time(self) -> None:
        with self.assertRaisesRegex(AngelAdapterError, "timezone-aware"):
            map_fixture(retrieved_at=OBSERVED_AT.replace(tzinfo=None))

    def test_rejects_invalid_mapping_context(self) -> None:
        for context in (
            {"instrument": "", "series": "unknown", "interval": FIVE_MINUTES},
            {"instrument": "NIFTY 50", "series": "", "interval": FIVE_MINUTES},
            {"instrument": "NIFTY 50", "series": "unknown", "interval": timedelta(0)},
        ):
            with self.subTest(context=context):
                with self.assertRaises(AngelAdapterError):
                    map_raw_response(RAW_RESPONSE, retrieved_at=OBSERVED_AT, **context)


if __name__ == "__main__":
    unittest.main()
