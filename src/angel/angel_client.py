"""Authenticated, rate-limited Angel One SmartAPI client."""

from __future__ import annotations

import binascii
import json
import random
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

import pyotp
import requests

from config.settings import settings
from src.utils.diagnostics import redact_diagnostic, safe_exception_details
from src.utils.logger import get_logger

T = TypeVar("T")
logger = get_logger(__name__)
ClientFactory = Callable[..., Any]
READ_ONLY_MARKET_DATA_METHODS = frozenset(
    {"getCandleData", "getOIData", "getMarketData"}
)
MAX_API_RETRIES = 5
CANDLE_REQUEST_FIELDS = (
    "exchange",
    "symboltoken",
    "interval",
    "fromdate",
    "todate",
)


class ReadOnlyMarketDataAPI:
    __slots__ = ("__sdk_client",)

    def __init__(self, sdk_client: Any) -> None:
        self.__sdk_client = sdk_client

    def getCandleData(self, *args: Any, **kwargs: Any) -> Any:
        return self.__sdk_client.getCandleData(*args, **kwargs)

    def getOIData(self, *args: Any, **kwargs: Any) -> Any:
        return self.__sdk_client.getOIData(*args, **kwargs)

    def getMarketData(self, *args: Any, **kwargs: Any) -> Any:
        return self.__sdk_client.getMarketData(*args, **kwargs)


class AngelAPIError(RuntimeError):
    """Raised when authentication or a SmartAPI request fails."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        diagnostic: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.diagnostic = diagnostic


def _request_parameters(
    operation: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> dict[str, str]:
    if getattr(operation, "__name__", "") != "getCandleData":
        return {}
    parameters: Any = kwargs
    if not parameters and args and isinstance(args[0], dict):
        parameters = args[0]
    if not isinstance(parameters, dict):
        return {}
    return {
        key: redact_diagnostic(str(parameters[key]))
        for key in CANDLE_REQUEST_FIELDS
        if key in parameters
        and isinstance(parameters[key], (str, int, float))
    }


def _http_status(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(exc, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _retryable_http_status(status: int | None) -> bool:
    return status in {408, 425, 429} or (
        status is not None and 500 <= status <= 599
    )


RATE_LIMIT_PHRASES = (
    "exceeding access rate",
    "exceeding access limit",
    "access rate",
    "rate limit",
    "too many requests",
)
RATE_LIMIT_RETRY_REASON = "provider_rate_limit"


def _is_rate_limit_text(text: str) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in RATE_LIMIT_PHRASES)


def _backoff_seconds(attempt: int, retry_reason: str) -> float:
    """Bounded wait; confirmed provider rate limits back off longer (max 20 s)."""
    if retry_reason == RATE_LIMIT_RETRY_REASON:
        return min(5.0 * (attempt + 1) + random.uniform(0.0, 0.5), 20.0)
    return min(2**attempt + random.uniform(0.0, 0.25), 8.0)


def _classify_sdk_exception(exc: Exception) -> tuple[bool, str, int | None]:
    status = _http_status(exc)
    if status is None and _is_rate_limit_text(
        redact_diagnostic(f"{type(exc).__name__}: {exc}")
    ):
        return True, RATE_LIMIT_RETRY_REASON, None
    if status == 429:
        return True, RATE_LIMIT_RETRY_REASON, status
    if status is not None:
        return (
            _retryable_http_status(status),
            "transient_http_status" if _retryable_http_status(status) else "non_retryable_http_status",
            status,
        )
    if isinstance(
        exc,
        (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True, "transient_transport_exception", None
    return False, "unclassified_sdk_exception", None


def _classify_error_response(
    response: dict[str, Any],
) -> tuple[bool, str, int | None, str, str | None]:
    message = redact_diagnostic(str(response.get("message", "unknown error")))
    code_value = response.get("errorcode", response.get("errorCode", response.get("code")))
    code = redact_diagnostic(str(code_value)) if code_value is not None else None
    status_value = response.get("statusCode", response.get("status_code"))
    try:
        status = int(status_value) if status_value is not None else None
    except (TypeError, ValueError):
        status = None
    lowered = f"{message} {code or ''}".lower()
    permanent_terms = (
        "auth",
        "unauthorized",
        "forbidden",
        "invalid api",
        "invalid token",
        "invalid parameter",
        "bad request",
    )
    if any(term in lowered for term in permanent_terms):
        retryable, reason = False, "authentication_or_validation_error"
    elif _retryable_http_status(status):
        retryable, reason = True, "transient_http_status"
    elif _is_rate_limit_text(lowered):
        retryable, reason = True, RATE_LIMIT_RETRY_REASON
    elif any(term in lowered for term in ("temporarily unavailable", "timeout")):
        retryable, reason = True, "transient_provider_response"
    else:
        retryable, reason = False, "unclassified_provider_response"
    return retryable, reason, status, message, code


def _log_request_failure(diagnostic: dict[str, Any], *, will_retry: bool) -> None:
    level = logger.warning if will_retry else logger.error
    level(
        "SmartAPI request failure %s",
        json.dumps(
            {"event": "smartapi_request_failure", **diagnostic},
            sort_keys=True,
        ),
    )


class AngelClient:
    def __init__(
        self,
        client_factory: ClientFactory | None = None,
        min_interval_seconds: float = settings.api_min_interval_seconds,
        max_retries: int = settings.api_max_retries,
    ) -> None:
        if min_interval_seconds < 1.0:
            raise ValueError("SmartAPI requests must be spaced at least one second apart.")
        if not 0 <= max_retries <= MAX_API_RETRIES:
            raise ValueError(f"max_retries must be between 0 and {MAX_API_RETRIES}.")
        self._client_factory = client_factory
        self._client: Any | None = None
        self._market_data_api: ReadOnlyMarketDataAPI | None = None
        self._auth_token: str | None = None
        self._feed_token: str | None = None
        self._lock = threading.Lock()
        self._min_interval = min_interval_seconds
        self._max_retries = max_retries
        self._last_request_at = 0.0

    @property
    def client(self) -> ReadOnlyMarketDataAPI:
        if self._client is None or self._market_data_api is None:
            raise AngelAPIError("Angel One session is not authenticated.")
        return self._market_data_api

    def login(self) -> None:
        required = {
            "ANGEL_API_KEY": settings.api_key,
            "ANGEL_CLIENT_CODE": settings.client_code,
            "ANGEL_PIN": settings.pin,
            "ANGEL_TOTP_SECRET": settings.totp_secret,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise AngelAPIError(f"Missing environment credentials: {', '.join(missing)}")
        try:
            totp = pyotp.TOTP(settings.totp_secret).now()
        except (binascii.Error, ValueError):
            raise AngelAPIError(
                "ANGEL_TOTP_SECRET must be a valid Base32 authenticator seed."
            ) from None
        try:
            client_factory = self._client_factory
            if client_factory is None:
                from SmartApi import SmartConnect
                from SmartApi import smartConnect as sdk_module

                sdk_module.logger.disabled = True
                client_factory = SmartConnect
            client = client_factory(api_key=settings.api_key)
            session = client.generateSession(
                settings.client_code,
                settings.pin,
                totp,
            )
        except Exception:
            raise AngelAPIError("Angel One login request failed.") from None
        if not isinstance(session, dict) or not session.get("status"):
            raise AngelAPIError(
                "Angel One authentication was rejected; check credentials and TOTP."
            )
        data = session.get("data") or {}
        self._auth_token = data.get("jwtToken")
        self._feed_token = client.getfeedToken()
        if not self._auth_token:
            raise AngelAPIError("Angel One login response did not contain a JWT token.")
        self._client = client
        self._market_data_api = ReadOnlyMarketDataAPI(client)
        logger.info("Authenticated with Angel One SmartAPI.")

    def request(self, operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Call an SDK method with shared throttling and bounded exponential retry."""
        if (
            self._market_data_api is None
            or getattr(operation, "__self__", None) is not self._market_data_api
            or getattr(operation, "__name__", "") not in READ_ONLY_MARKET_DATA_METHODS
        ):
            raise AngelAPIError(
                "Only read-only market-data API methods are allowed."
            )
        operation_name = getattr(operation, "__name__", "unknown")
        request_parameters = _request_parameters(operation, args, kwargs)
        for attempt in range(self._max_retries + 1):
            with self._lock:
                delay = self._min_interval - (time.monotonic() - self._last_request_at)
                if delay > 0:
                    time.sleep(delay)
                self._last_request_at = time.monotonic()
            try:
                result = operation(*args, **kwargs)
            except Exception as exc:
                retryable, retry_reason, status = _classify_sdk_exception(exc)
                error_type, message, diagnostic_traceback = safe_exception_details(exc)
                will_retry = retryable and attempt < self._max_retries
                diagnostic: dict[str, Any] = {
                    "operation": operation_name,
                    "request_parameters": request_parameters,
                    "attempt": attempt + 1,
                    "max_retries": self._max_retries,
                    "exception_type": error_type,
                    "diagnostic_message": message,
                    "http_status": status,
                    "retryable": retryable,
                    "retry_reason": retry_reason,
                }
                if not will_retry:
                    diagnostic["traceback"] = diagnostic_traceback
                _log_request_failure(diagnostic, will_retry=will_retry)
                if not will_retry:
                    raise AngelAPIError(
                        "SmartAPI request failed after retries."
                        if retryable
                        else "SmartAPI request failed with a non-retryable error.",
                        retryable=False,
                        diagnostic=diagnostic,
                    ) from exc
                wait = _backoff_seconds(attempt, retry_reason)
                logger.warning(
                    "Retrying SmartAPI request operation=%s attempt=%s/%s in %.2fs.",
                    operation_name,
                    attempt + 1,
                    self._max_retries,
                    wait,
                )
                time.sleep(wait)
                continue

            if isinstance(result, dict) and result.get("status") is False:
                (
                    retryable,
                    retry_reason,
                    status,
                    message,
                    code,
                ) = _classify_error_response(result)
                will_retry = retryable and attempt < self._max_retries
                diagnostic = {
                    "operation": operation_name,
                    "request_parameters": request_parameters,
                    "attempt": attempt + 1,
                    "max_retries": self._max_retries,
                    "exception_type": "SmartAPIResponseError",
                    "diagnostic_message": message,
                    "provider_error_code": code,
                    "http_status": status,
                    "retryable": retryable,
                    "retry_reason": retry_reason,
                }
                _log_request_failure(diagnostic, will_retry=will_retry)
                if not will_retry:
                    raise AngelAPIError(
                        "Angel One SmartAPI returned an error: " + message,
                        retryable=False,
                        diagnostic=diagnostic,
                    )
                wait = _backoff_seconds(attempt, retry_reason)
                logger.warning(
                    "Retrying SmartAPI response operation=%s attempt=%s/%s in %.2fs.",
                    operation_name,
                    attempt + 1,
                    self._max_retries,
                    wait,
                )
                time.sleep(wait)
                continue
            return result
        raise AngelAPIError("SmartAPI request exhausted retries.")

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.terminateSession(settings.client_code)
            except Exception:
                logger.error("Could not terminate Angel One session cleanly.")
            finally:
                self._client = None
                self._market_data_api = None
                self._auth_token = None
                self._feed_token = None

    def __enter__(self) -> "AngelClient":
        self.login()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
