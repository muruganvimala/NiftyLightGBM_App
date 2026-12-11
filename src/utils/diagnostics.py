"""Safe formatting helpers for operational diagnostics."""

from __future__ import annotations

import os
import re
import traceback

_SENSITIVE_ENV_PARTS = (
    "API_KEY",
    "CLIENT_CODE",
    "CLIENT_ID",
    "PIN",
    "TOTP",
    "SECRET",
    "TOKEN",
    "PASSWORD",
)
_SENSITIVE_ASSIGNMENT = re.compile(
    r"""(?ix)
    (\b(?:api[_-]?key|client[_-]?(?:code|id|secret)|pin|totp(?:[_-]?secret)?|
    (?:jwt|refresh|feed|auth|access|session)[_-]?token|password|secret|
    private[_-]?key|access[_-]?key)\b
    ["']?\s*[:=]\s*["']?)
    ([^,\s;&"'<>\}]+)
    """
)
_HEADERS_FIELD = re.compile(r"(?is)(\bheaders?\b\s*[:=]\s*)(?:\{.*?\}|\[.*?\])")
_AUTHORIZATION_HEADER = re.compile(
    r"""(?ixm)
    (\b(?:authorization|proxy-authorization)\b["']?\s*[:=]\s*["']?)
    [^\r\n;}]+
    """
)
_COOKIE_HEADER = re.compile(
    r"""(?ixm)
    (\b(?:cookie|set-cookie)\b["']?\s*[:=]\s*["']?)
    [^\r\n}]+
    """
)
_SENSITIVE_HEADER = re.compile(
    r"""(?ixm)
    (\b(?:authorization|proxy-authorization|cookie|set-cookie|
    x-[a-z0-9_-]*(?:key|token|secret|password|credential))\b
    ["']?\s*[:=]\s*["']?)
    [^\r\n,;}]+
    """
)
_BEARER_TOKEN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")


def redact_diagnostic(value: str) -> str:
    safe_value = value
    for name, secret in os.environ.items():
        if (
            secret
            and len(secret) >= 4
            and any(part in name.upper() for part in _SENSITIVE_ENV_PARTS)
        ):
            secret_pattern = re.compile(
                rf"(?<![A-Za-z0-9]){re.escape(secret)}(?![A-Za-z0-9])"
            )
            safe_value = secret_pattern.sub("[REDACTED]", safe_value)
    safe_value = _HEADERS_FIELD.sub(r"\1[REDACTED]", safe_value)
    safe_value = _AUTHORIZATION_HEADER.sub(r"\1[REDACTED]", safe_value)
    safe_value = _COOKIE_HEADER.sub(r"\1[REDACTED]", safe_value)
    safe_value = _SENSITIVE_HEADER.sub(r"\1[REDACTED]", safe_value)
    safe_value = _BEARER_TOKEN.sub("Bearer [REDACTED]", safe_value)
    return _SENSITIVE_ASSIGNMENT.sub(r"\1[REDACTED]", safe_value)


def safe_exception_details(exc: Exception) -> tuple[str, str, str]:
    error_type = type(exc).__name__
    diagnostic_message = redact_diagnostic(str(exc))
    diagnostic_traceback = redact_diagnostic(
        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    )
    return error_type, diagnostic_message, diagnostic_traceback
