import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

import src.angel.derivatives_data as dd
from src.angel.angel_client import (
    AngelAPIError,
    AngelClient,
    ReadOnlyMarketDataAPI,
    _classify_sdk_exception,
)
from src.angel.derivatives_data import IST, DerivativesDataError

RATE_TEXT = (
    "Couldn't parse the JSON response received from the server: "
    "b'Access denied because of exceeding access rate'"
)


class DataException(Exception):
    """Stand-in for SmartApi.smartExceptions.DataException."""


def make_client(sdk: object, max_retries: int = 3) -> AngelClient:
    client = AngelClient(max_retries=max_retries)
    client._client = sdk
    client._market_data_api = ReadOnlyMarketDataAPI(sdk)
    return client


class RateLimitTests(unittest.TestCase):
    def test_access_rate_exception_is_classified_transient(self) -> None:
        self.assertEqual(
            _classify_sdk_exception(DataException(RATE_TEXT)),
            (True, "provider_rate_limit", None),
        )

    def test_other_data_exception_stays_non_retryable(self) -> None:
        retryable, reason, _ = _classify_sdk_exception(
            DataException("Couldn't parse the JSON response: b'<html>'")
        )
        self.assertFalse(retryable)
        self.assertEqual(reason, "unclassified_sdk_exception")

    def test_rate_limit_retried_then_succeeds_with_bounded_waits(self) -> None:
        calls: list[int] = []

        class SDK:
            def getCandleData(self, params):
                calls.append(1)
                if len(calls) < 3:
                    raise DataException(RATE_TEXT)
                return {"status": True, "data": []}

        sleeps: list[float] = []
        sdk = SDK()
        client = make_client(sdk, 3)
        with patch("src.angel.angel_client.time.sleep", sleeps.append):
            result = client.request(client.client.getCandleData, {})
        self.assertEqual(result, {"status": True, "data": []})
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(wait <= 20.0 for wait in sleeps))

    def test_rate_limit_retries_are_bounded(self) -> None:
        calls: list[int] = []

        class SDK:
            def getCandleData(self, params):
                calls.append(1)
                raise DataException(RATE_TEXT)

        client = make_client(SDK(), 2)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError) as caught:
                client.request(client.client.getCandleData, {})
        self.assertEqual(len(calls), 3)
        diagnostic = caught.exception.diagnostic
        self.assertEqual(diagnostic["retry_reason"], "provider_rate_limit")
        self.assertEqual(diagnostic["attempt"], 3)

    def test_non_rate_limit_exception_not_retried(self) -> None:
        calls: list[int] = []

        class SDK:
            def getCandleData(self, params):
                calls.append(1)
                raise DataException("bad payload")

        client = make_client(SDK(), 3)
        with patch("src.angel.angel_client.time.sleep"):
            with self.assertRaises(AngelAPIError):
                client.request(client.client.getCandleData, {})
        self.assertEqual(len(calls), 1)

    def test_rate_limit_response_dict_is_retried(self) -> None:
        responses = [
            {"status": False, "message": "Access denied because of exceeding access rate"},
            {"status": True, "data": []},
        ]

        class SDK:
            def getCandleData(self, params):
                return responses.pop(0)

        client = make_client(SDK(), 1)
        with patch("src.angel.angel_client.time.sleep"):
            self.assertTrue(client.request(client.client.getCandleData, {})["status"])

    def test_throttle_is_global_across_operations(self) -> None:
        class SDK:
            def getCandleData(self, params):
                return {"status": True, "data": []}

            def getOIData(self, params):
                return {"status": True, "data": []}

            def getMarketData(self, mode, tokens):
                return {"status": True, "data": {}}

        client = make_client(SDK(), 0)
        clock = {"now": 100.0}
        sleeps: list[float] = []

        def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            clock["now"] += seconds

        with (
            patch("src.angel.angel_client.time.monotonic", lambda: clock["now"]),
            patch("src.angel.angel_client.time.sleep", fake_sleep),
        ):
            client.request(client.client.getCandleData, {})
            client.request(client.client.getOIData, {})
            client.request(client.client.getMarketData, "FULL", {})
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(all(wait >= 0.99 for wait in sleeps))


class UnderlyingTimestampTests(unittest.TestCase):
    @staticmethod
    def _collector(feed_text: str) -> dd.DerivativesDataCollector:
        class Master:
            def resolve_nifty_index(self):
                return {"exchange": "NSE", "token": "99926000", "symbol": "Nifty 50"}

        class Client:
            def __init__(self):
                self.client = SimpleNamespace(getMarketData=None)
                self.client.getMarketData = lambda *a, **k: None

            def request(self, operation, *args, **kwargs):
                return {
                    "status": True,
                    "data": {
                        "fetched": [
                            {
                                "symbolToken": "99926000",
                                "ltp": 24000.0,
                                "exchFeedTime": feed_text,
                            }
                        ]
                    },
                }

        return dd.DerivativesDataCollector(Client(), Master())

    @staticmethod
    def _fmt(ts: pd.Timestamp) -> str:
        return ts.strftime("%d-%b-%Y %H:%M:%S")

    def _run(self, now: datetime, feed_text: str):
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz) if tz else now

        with patch.object(dd, "datetime", FrozenDatetime):
            collector = self._collector(feed_text)
            return collector, collector._fetch_underlying_quote(2)

    def test_subsecond_feed_lead_is_accepted(self) -> None:
        now = datetime(2026, 12, 10, 12, 10, 20, 981054, tzinfo=IST)
        _, quote = self._run(now, "10-Dec-2026 12:10:21")
        self.assertEqual(
            quote["source_timestamp"], pd.Timestamp("2026-12-10 12:10:21", tz=IST)
        )

    def test_genuinely_future_feed_is_rejected_ist(self) -> None:
        now = datetime(2026, 12, 10, 12, 10, 20, tzinfo=IST)
        for lead in (2, 30, 3600):
            text = self._fmt(pd.Timestamp(now) + pd.Timedelta(seconds=lead))
            with self.assertRaisesRegex(DerivativesDataError, "future-dated"):
                self._run(now, text)

    def test_utc_clock_does_not_shift_ist_feed_time(self) -> None:
        now_utc = datetime(2026, 12, 10, 6, 40, 20, tzinfo=timezone.utc)
        _, quote = self._run(now_utc, "10-Dec-2026 12:10:19")
        self.assertEqual(quote["source_timestamp"].utcoffset(), timedelta(hours=5, minutes=30))

    def test_utc_labelled_as_ist_is_rejected_as_stale_or_future(self) -> None:
        # A feed time wrongly expressed in UTC would be 5.5 h behind IST (stale).
        now = datetime(2026, 12, 10, 12, 10, 20, tzinfo=IST)
        with self.assertRaisesRegex(DerivativesDataError, "stale"):
            self._run(now, "10-Dec-2026 06:40:19")

    def test_date_rollover_does_not_create_false_future(self) -> None:
        now = datetime(2026, 12, 11, 0, 0, 1, tzinfo=IST)
        _, quote = self._run(now, "10-Dec-2026 23:59:59")
        self.assertEqual(
            quote["source_timestamp"], pd.Timestamp("2026-12-10 23:59:59", tz=IST)
        )
        with self.assertRaisesRegex(DerivativesDataError, "future-dated"):
            self._run(
                datetime(2026, 12, 10, 23, 59, 50, tzinfo=IST), "11-Dec-2026 00:00:10"
            )


if __name__ == "__main__":
    unittest.main()
