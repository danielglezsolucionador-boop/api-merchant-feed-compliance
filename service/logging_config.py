from __future__ import annotations

import json
import logging
import sys
from typing import Any


SENSITIVE_HEADER_NAMES = {
    "x-rapidapi-key",
    "x-rapidapi-proxy-secret",
    "x-rapidapi-user",
    "x-rapidapi-subscription",
    "authorization",
    "cookie",
    "set-cookie",
}


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        headers = getattr(record, "headers", None)
        if isinstance(headers, dict):
            record.headers = redact_headers(headers)
        return True


def redact_headers(headers: dict[str, Any]) -> dict[str, str]:
    redacted: dict[str, str] = {}
    for key, value in headers.items():
        name = key.lower()
        redacted[key] = "[REDACTED]" if name in SENSITIVE_HEADER_NAMES else str(value)
    return redacted


def configure_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.addFilter(RedactingFilter())
        root.addHandler(handler)
    for existing_handler in root.handlers:
        existing_handler.addFilter(RedactingFilter())
    root.setLevel(logging.INFO)


def log_event(logger: logging.Logger, event: dict[str, Any]) -> None:
    logger.info(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
