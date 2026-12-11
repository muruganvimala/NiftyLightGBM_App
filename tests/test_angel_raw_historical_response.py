"""Offline tests for raw Angel response provenance."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
import unittest
from unittest.mock import Mock

from src.angel.market_data_provider import map_raw_response
from src.angel.raw_historical_response import (
    CapturedHTTPResponse,
    HistoricalRequestContext,
    ProvenanceError,
    record_response,
    record_responses,
)
from src.market_data import EvidenceStatus, TimestampConvention

T1 = datetime(2025, 2, 1, 4, 0, 0, tzinfo=timezone.utc)
T2 = T1 + timedelta(seconds=2)
BODY1 = b'{"status":true,"data":[["2025-02-01T09:15:00+05:30",100,102,99,101,0]]}'
BODY2 = b'{ "status": true, "data": [["2025-02-03 09:15:00",101,103,100,102,null]] }'


def request() -> HistoricalRequestContext:
    return HistoricalRequestContext(
        instrument="NIFTY 50",
        series="unknown",
        exchange="NSE",
        symbol_token="123456",
        mapping_source="synthetic-master",
        mapping_observed_at=T1,
        interval="FIVE_MINUTE",
        from_date="2025-02-01 09:15",
        to_date="2025-02-01 15:30",
    )


class RawHistoricalResponseTests(unittest.TestCase):
    def test_multiple_mocked_responses_keep_separate_context_and_bytes(self) -> None:
        first = request()
        second = replace(first, from_date="2025-02-03 09:15", to_date="2025-02-03 15:30")
        observed1 = CapturedHTTPResponse(
            BODY1, 200, T1, (("Content-Type", "application/json"), ("X-Request-ID", "synthetic-1"))
        )
        observed2 = CapturedHTTPResponse(BODY2, 200, T2)
        transport = Mock()
        transport.receive.side_effect = [observed1, observed2]
        observations = [(window, transport.receive(window)) for window in (first, second)]
        records = record_responses(observations)

        self.assertEqual(transport.receive.call_count, 2)
        self.assertEqual([record.request for record in records], [first, second])
        self.assertEqual([record.provider for record in records], ["angel_one", "angel_one"])
        self.assertEqual([record.response.raw_body for record in records], [BODY1, BODY2])
        self.assertEqual([record.response.retrieved_at for record in records], [T1, T2])
        self.assertEqual(records[0].response.sha256, hashlib.sha256(BODY1).hexdigest())
        self.assertEqual(records[1].response.sha256, hashlib.sha256(BODY2).hexdigest())
        self.assertEqual(records[0].original_timestamps, ("2025-02-01T09:15:00+05:30",))
        self.assertEqual(records[1].original_timestamps, ("2025-02-03 09:15:00",))
        self.assertEqual(records[0].response.headers[1], ("X-Request-ID", "synthetic-1"))
        for record in records:
            record.require_success()

    def test_offline_adapter_mapping_uses_same_exact_response(self) -> None:
        record = record_response(request(), CapturedHTTPResponse(BODY1, 200, T1))
        record.require_success()
        candles = map_raw_response(
            record.response.raw_body,
            instrument=record.request.instrument,
            series=record.request.series,
            interval=timedelta(minutes=5),
            retrieved_at=record.response.retrieved_at,
        )
        self.assertEqual(candles[0].raw_response_sha256, record.response.sha256)
        self.assertEqual(candles[0].raw_timestamp, record.original_timestamps[0])
        self.assertIs(candles[0].timezone_status, EvidenceStatus.UNKNOWN)
        self.assertIs(candles[0].timestamp_convention, TimestampConvention.UNKNOWN)
        self.assertIsNone(candles[0].timestamp)

    def test_failed_or_malformed_responses_are_retained_and_rejected(self) -> None:
        cases = (
            (b'not json', 200, None, "invalid_json"),
            (b'{"status":false,"message":"failure"}', 200, False, None),
            (b'{"status":true,"data":[]}', 503, True, None),
            (b'{"data":[]}', 200, None, "invalid_envelope"),
            (b'{"status":true,"data":null}', 200, True, "invalid_data"),
            (b'{"status":true,"data":[["",1,2,1,1,0]]}', 200, True, "invalid_candle_rows"),
            (b'{"status":true,"data":[["time",1,2]]}', 200, True, "invalid_candle_rows"),
        )
        for body, http, api_status, parse_error in cases:
            with self.subTest(body=body, http=http):
                result = record_response(request(), CapturedHTTPResponse(body, http, T1))
                self.assertEqual(result.response.raw_body, body)
                self.assertEqual(result.response.sha256, hashlib.sha256(body).hexdigest())
                self.assertIs(result.api_status, api_status)
                self.assertEqual(result.parse_error, parse_error)
                with self.assertRaises(ProvenanceError):
                    result.require_success()

    def test_valid_empty_response_is_distinct_from_unparsed_response(self) -> None:
        result = record_response(
            request(), CapturedHTTPResponse(b'{"status":true,"data":[]}', 200, T1)
        )
        result.require_success()
        self.assertEqual(result.original_timestamps, ())
        self.assertIsNone(result.parse_error)
        failed = record_response(
            request(), CapturedHTTPResponse(b'{"status":false}', 200, T1)
        )
        self.assertIsNone(failed.original_timestamps)

    def test_batch_keeps_failed_window_between_successful_windows(self) -> None:
        failure = CapturedHTTPResponse(b'{"status":false}', 200, T2)
        records = record_responses(
            [
                (request(), CapturedHTTPResponse(BODY1, 200, T1)),
                (request(), failure),
                (request(), CapturedHTTPResponse(BODY2, 200, T2)),
            ]
        )
        self.assertEqual(len(records), 3)
        self.assertEqual(records[1].response, failure)
        records[0].require_success()
        with self.assertRaises(ProvenanceError):
            records[1].require_success()
        records[2].require_success()

    def test_raw_capture_is_immutable_and_does_not_expose_body_in_repr(self) -> None:
        observed = CapturedHTTPResponse(BODY1, 200, T1)
        with self.assertRaises(FrozenInstanceError):
            observed.raw_body = b"changed"
        self.assertNotIn(BODY1.decode(), repr(observed))

    def test_invalid_capture_metadata_is_rejected(self) -> None:
        for status in (99, 600, True):
            with self.subTest(status=status):
                with self.assertRaises(ProvenanceError):
                    CapturedHTTPResponse(BODY1, status, T1)
        with self.assertRaisesRegex(ProvenanceError, "timezone-aware"):
            CapturedHTTPResponse(BODY1, 200, T1.replace(tzinfo=None))
        with self.assertRaisesRegex(ProvenanceError, "immutable"):
            CapturedHTTPResponse(bytearray(BODY1), 200, T1)
        with self.assertRaisesRegex(ProvenanceError, "allowlisted"):
            CapturedHTTPResponse(BODY1, 200, T1, (("Authorization", "secret"),))
        with self.assertRaisesRegex(ProvenanceError, "unique"):
            CapturedHTTPResponse(BODY1, 200, T1, (("Date", "a"), ("date", "b")))

    def test_invalid_request_context_or_empty_observation_list_is_rejected(self) -> None:
        for change in (
            {"symbol_token": "unknown"}, {"symbol_token": "١٢٣"}, {"mapping_source": ""},
            {"from_date": ""}, {"mapping_observed_at": T1.replace(tzinfo=None)},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ProvenanceError):
                    replace(request(), **change)
        with self.assertRaisesRegex(ProvenanceError, "No captured responses"):
            record_responses([])


if __name__ == "__main__":
    unittest.main()
