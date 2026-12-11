"""Synthetic, offline tests for response-boundary provenance capture."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import unittest
from unittest.mock import Mock, PropertyMock, patch

from src.angel.provenance_transport import capture_attempt
from src.angel.raw_historical_response import HistoricalRequestContext, ProvenanceError
from src.market_data import EvidenceStatus, TimestampConvention

BODY = (
    b'{"status":true,"data":['
    b'["2025-02-01T09:15:00+05:30",100,102,99,101,0],'
    b'["2025-02-01T09:20:00+05:30",101,103,100,102,null]]}'
)
OBSERVED = datetime(2025, 2, 1, 4, 0, tzinfo=timezone.utc)


def context() -> HistoricalRequestContext:
    return HistoricalRequestContext(
        instrument="NIFTY 50",
        series="unknown",
        exchange="NSE",
        symbol_token="123456",
        mapping_source="synthetic-master",
        interval="FIVE_MINUTE",
        from_date="2025-02-01 09:15",
        to_date="2025-02-01 15:30",
    )


def response(body: bytes, status: int = 200) -> Mock:
    result = Mock()
    result.content = body
    result.status_code = status
    result.headers = {
        "Content-Type": "application/json",
        "X-Request-ID": "fixture",
        "Authorization": "must-not-be-recorded",
        "Set-Cookie": "must-not-be-recorded",
    }
    return result


class ProvenanceTransportTests(unittest.TestCase):
    def test_capture_before_decode_and_map_same_bytes(self) -> None:
        fake = response(BODY)
        clock = Mock(return_value=OBSERVED)
        captured = capture_attempt(context(), fake, clock=clock)

        fake.json.assert_not_called()
        clock.assert_called_once_with()
        self.assertIs(captured.response.raw_body, BODY)
        self.assertEqual(captured.response.retrieved_at, OBSERVED)
        self.assertEqual(captured.response.http_status, 200)
        self.assertEqual(
            captured.response.headers,
            (("Content-Type", "application/json"), ("X-Request-ID", "fixture")),
        )
        self.assertEqual(captured.response.sha256, hashlib.sha256(BODY).hexdigest())

        record = captured.parse()
        self.assertIs(record.response, captured.response)
        record.require_success()
        candles = captured.map_five_minute_candles()
        self.assertEqual([c.raw_response_sha256 for c in candles], [record.response.sha256] * 2)
        self.assertEqual([c.raw_timestamp for c in candles], list(record.original_timestamps))
        self.assertEqual([c.volume for c in candles], [0, None])
        self.assertIs(candles[0].timezone_status, EvidenceStatus.UNKNOWN)
        self.assertIs(candles[0].timestamp_convention, TimestampConvention.UNKNOWN)
        self.assertIsNone(candles[0].timestamp)
        fake.json.assert_not_called()

    def test_hash_mismatch_is_rejected(self) -> None:
        captured = capture_attempt(context(), response(BODY), clock=lambda: OBSERVED)
        candles = captured.map_five_minute_candles()
        altered = (replace(candles[0], raw_response_sha256="0" * 64),)
        with patch("src.angel.provenance_transport.map_raw_response", return_value=altered):
            with self.assertRaisesRegex(ProvenanceError, "hash does not match"):
                captured.map_five_minute_candles()

    def test_mapping_rejects_bad_response_or_different_requested_interval(self) -> None:
        bad = capture_attempt(context(), response(BODY, 503), clock=lambda: OBSERVED)
        with self.assertRaisesRegex(ProvenanceError, "HTTP response failed"):
            bad.map_five_minute_candles()
        one_minute = replace(context(), interval="ONE_MINUTE")
        captured = capture_attempt(one_minute, response(BODY), clock=lambda: OBSERVED)
        with self.assertRaisesRegex(ProvenanceError, "FIVE_MINUTE"):
            captured.map_five_minute_candles()

    def test_observation_time_is_read_after_body(self) -> None:
        events: list[str] = []
        fake = response(BODY)
        content = PropertyMock(side_effect=lambda: events.append("body") or BODY)
        type(fake).content = content
        try:
            captured = capture_attempt(
                context(), fake, clock=lambda: events.append("clock") or OBSERVED
            )
        finally:
            del type(fake).content
        self.assertEqual(events, ["body", "clock"])
        self.assertEqual(content.call_count, 1)
        self.assertEqual(captured.response.retrieved_at, OBSERVED)

    def test_default_clock_records_current_utc_observation(self) -> None:
        before = datetime.now(timezone.utc)
        captured = capture_attempt(context(), response(BODY))
        after = datetime.now(timezone.utc)
        self.assertLessEqual(before, captured.response.retrieved_at)
        self.assertLessEqual(captured.response.retrieved_at, after)
        self.assertEqual(captured.response.retrieved_at.utcoffset(), timedelta(0))

    def test_each_mocked_attempt_preserves_success_and_failures(self) -> None:
        malformed = b'<invalid json>'
        api_failure = b'{"status":false,"message":"synthetic"}'
        transport = Mock()
        transport.send.side_effect = [response(malformed, 503), response(api_failure), response(BODY)]
        times = iter((OBSERVED, OBSERVED + timedelta(seconds=1), OBSERVED + timedelta(seconds=2)))
        attempts = [
            capture_attempt(context(), transport.send(), clock=lambda: next(times))
            for _ in range(3)
        ]
        records = [attempt.parse() for attempt in attempts]
        self.assertEqual(transport.send.call_count, 3)
        self.assertEqual([r.response.raw_body for r in records], [malformed, api_failure, BODY])
        self.assertEqual([r.response.http_status for r in records], [503, 200, 200])
        self.assertEqual(records[0].parse_error, "invalid_json")
        self.assertIs(records[1].api_status, False)
        for record in records[:2]:
            with self.assertRaises(ProvenanceError):
                record.require_success()
        records[2].require_success()
        self.assertEqual(len({id(record.response) for record in records}), 3)

    def test_capture_remains_available_if_parser_raises(self) -> None:
        attempt = capture_attempt(context(), response(BODY), clock=lambda: OBSERVED)
        with patch("src.angel.provenance_transport.record_response", side_effect=ValueError("parse")):
            with self.assertRaisesRegex(ValueError, "parse"):
                attempt.parse()
        self.assertEqual(attempt.response.raw_body, BODY)
        self.assertEqual(attempt.response.sha256, hashlib.sha256(BODY).hexdigest())

    def test_naive_clock_is_rejected(self) -> None:
        with self.assertRaisesRegex(ProvenanceError, "timezone-aware"):
            capture_attempt(context(), response(BODY), clock=lambda: OBSERVED.replace(tzinfo=None))

    def test_transport_failure_has_no_fabricated_response(self) -> None:
        transport = Mock()
        transport.send.side_effect = TimeoutError("synthetic transport failure")
        with self.assertRaises(TimeoutError):
            capture_attempt(context(), transport.send())


if __name__ == "__main__":
    unittest.main()
