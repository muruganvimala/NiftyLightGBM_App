"""Synthetic, offline tests for provider-independent candle contracts."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock

from src.market_data import (
    Candle,
    CandleValidationError,
    CapabilityError,
    CapabilityStatus,
    EvidenceStatus,
    IMarketDataProvider,
    ProviderCapabilities,
    TimestampConvention,
    require_native_history,
    validate_candles,
)

IST = timezone(timedelta(hours=5, minutes=30))
STEP = timedelta(minutes=5)
START = datetime(2025, 2, 1, 9, 15, tzinfo=IST)
GRID = tuple(START + i * STEP for i in range(3))


def candle(timestamp: datetime, *, volume: float | None = 0.0) -> Candle:
    return Candle(
        provider="synthetic",
        instrument="NIFTY 50",
        series="synthetic-index",
        interval=STEP,
        raw_timestamp=timestamp.isoformat(),
        timestamp_timezone="+05:30",
        timezone_status=EvidenceStatus.VERIFIED,
        timestamp_convention=TimestampConvention.START,
        convention_status=EvidenceStatus.VERIFIED,
        timestamp=timestamp,
        open=100.0,
        high=102.0,
        low=99.0,
        close=101.0,
        volume=volume,
        retrieved_at=timestamp + STEP,
        raw_response_sha256="a" * 64,
    )


class CandleValidationTests(unittest.TestCase):
    def test_complete_grid_preserves_missing_and_zero_volume(self) -> None:
        rows = [candle(GRID[0], volume=None), candle(GRID[1], volume=0), candle(GRID[2])]
        validate_candles(rows, expected_timestamps=GRID)
        self.assertIsNone(rows[0].volume)
        self.assertEqual(rows[1].volume, 0)
        self.assertEqual(rows[0].raw_timestamp, GRID[0].isoformat())
        self.assertEqual(rows[0].raw_response_sha256, "a" * 64)

    def test_invalid_prices_and_relationships_are_rejected(self) -> None:
        row = candle(GRID[0])
        for field, value in (
            ("open", 0.0), ("open", -1.0), ("close", float("nan")),
            ("high", float("inf")), ("low", float("-inf")),
            ("high", 99.5), ("low", 100.5),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(CandleValidationError):
                    validate_candles([replace(row, **{field: value})], expected_timestamps=GRID[:1])

    def test_invalid_volume_is_rejected_without_filling(self) -> None:
        for value in (-1.0, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(CandleValidationError, "volume"):
                    validate_candles([candle(GRID[0], volume=value)], expected_timestamps=GRID[:1])

    def test_duplicate_instants_are_detected_across_offsets(self) -> None:
        row = candle(GRID[0])
        same_instant = replace(row, timestamp=GRID[0].astimezone(timezone.utc))
        with self.assertRaisesRegex(CandleValidationError, "Duplicate"):
            validate_candles([row, same_instant], expected_timestamps=GRID[:1])

    def test_out_of_order_is_rejected_without_sorting(self) -> None:
        rows = [candle(GRID[1]), candle(GRID[0]), candle(GRID[2])]
        with self.assertRaisesRegex(CandleValidationError, "Out-of-order"):
            validate_candles(rows, expected_timestamps=GRID)

    def test_missing_and_unexpected_intervals_are_rejected(self) -> None:
        for rows, message in (
            ([candle(GRID[0]), candle(GRID[2])], "1 missing"),
            ([candle(GRID[1]), candle(GRID[2])], "1 missing"),
            ([], "3 missing"),
            ([candle(GRID[0]), candle(GRID[1]), candle(GRID[2] + STEP)], "1 unexpected"),
        ):
            with self.subTest(message=message, rows=len(rows)):
                with self.assertRaisesRegex(CandleValidationError, message):
                    validate_candles(rows, expected_timestamps=GRID)

    def test_expected_grid_can_span_explicit_session_boundaries(self) -> None:
        grid = (START, START + timedelta(days=2))
        validate_candles([candle(t) for t in grid], expected_timestamps=grid)

    def test_invalid_expected_grid_is_rejected(self) -> None:
        for grid in ((), (GRID[0], GRID[0]), (GRID[1], GRID[0]), (datetime(2025, 2, 1),)):
            with self.subTest(grid=grid):
                with self.assertRaises(CandleValidationError):
                    validate_candles([], expected_timestamps=grid)

    def test_unverified_or_naive_timestamp_is_not_accepted(self) -> None:
        row = candle(GRID[0])
        variants = (
            replace(row, timezone_status=EvidenceStatus.UNKNOWN),
            replace(row, timezone_status=EvidenceStatus.ASSUMED),
            replace(row, timestamp_timezone=None),
            replace(row, convention_status=EvidenceStatus.UNKNOWN),
            replace(row, timestamp_convention=TimestampConvention.UNKNOWN),
            replace(
                row, timestamp=None, timestamp_timezone=None,
                timezone_status=EvidenceStatus.UNKNOWN,
                timestamp_convention=TimestampConvention.UNKNOWN,
                convention_status=EvidenceStatus.UNKNOWN,
            ),
            replace(row, timestamp=GRID[0].replace(tzinfo=None)),
            replace(row, retrieved_at=GRID[0].replace(tzinfo=None)),
        )
        for variant in variants:
            with self.subTest(variant=variant):
                with self.assertRaises(CandleValidationError):
                    validate_candles([variant], expected_timestamps=GRID[:1])

    def test_verified_timestamp_without_normalization_is_rejected(self) -> None:
        with self.assertRaisesRegex(CandleValidationError, "not been normalized"):
            validate_candles(
                [replace(candle(GRID[0]), timestamp=None)], expected_timestamps=GRID[:1]
            )

    def test_invalid_provenance_and_mixed_identity_are_rejected(self) -> None:
        row = candle(GRID[0])
        for invalid in (
            replace(row, provider=""),
            replace(row, raw_timestamp=""),
            replace(row, raw_response_sha256="bad"),
            replace(row, interval=timedelta(0)),
        ):
            with self.subTest(row=invalid):
                with self.assertRaises(CandleValidationError):
                    validate_candles([invalid], expected_timestamps=GRID[:1])
        for change in (
            {"provider": "other"}, {"series": "other"}, {"instrument": "other"},
            {"interval": timedelta(minutes=1)}, {"timestamp_convention": TimestampConvention.END},
        ):
            with self.subTest(change=change):
                with self.assertRaisesRegex(CandleValidationError, "mixes"):
                    validate_candles([row, replace(candle(GRID[1]), **change)], expected_timestamps=GRID[:2])


class ProviderContractTests(unittest.TestCase):
    def test_unknown_capability_blocks_mock_provider_fetch(self) -> None:
        provider = Mock(spec=IMarketDataProvider)
        provider.capabilities.return_value = ProviderCapabilities()
        for status in (CapabilityStatus.UNKNOWN, CapabilityStatus.NOT_SUPPORTED):
            provider.capabilities.return_value = ProviderCapabilities(native_historical=status)
            with self.subTest(status=status):
                with self.assertRaises(CapabilityError):
                    require_native_history(provider.capabilities("NIFTY 50", "unknown", STEP))
                provider.fetch_history.assert_not_called()

    def test_verified_synthetic_provider_can_return_validated_candles(self) -> None:
        provider = Mock(spec=IMarketDataProvider)
        provider.capabilities.return_value = ProviderCapabilities(
            native_historical=CapabilityStatus.VERIFIED
        )
        rows = [candle(t) for t in GRID]
        provider.fetch_history.return_value = rows
        require_native_history(provider.capabilities("NIFTY 50", "synthetic-index", STEP))
        observed = provider.fetch_history("NIFTY 50", "synthetic-index", STEP, GRID[0], GRID[-1])
        validate_candles(observed, expected_timestamps=GRID)
        self.assertEqual(observed, rows)


if __name__ == "__main__":
    unittest.main()
