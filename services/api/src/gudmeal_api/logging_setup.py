"""Structured JSON logging compatible with Cloud Logging (severity / message / trace fields)."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

_REDACT_EXACT = {
    "authorization",
    "password",
    "otp",
    "delivery_code",
    "pickup_code",
    "cvv",
    "pin",
    "card_number",
    "account_number",
    "bvn",
    "nin",
}
_REDACT_SUBSTR = ("secret", "api_key", "apikey", "id_token", "access_token", "refresh_token")


def _is_sensitive(key: str) -> bool:
    k = key.lower()
    return k in _REDACT_EXACT or any(s in k for s in _REDACT_SUBSTR)


def redact(value: object) -> object:
    """Recursively redact sensitive keys in log payloads. A switch with such a name (`pickup_code`: on or off) is none."""
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if _is_sensitive(str(k)) and not isinstance(v, bool) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
        }
        rid = request_id_var.get()
        if rid:
            payload["request_id"] = rid
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(redact(extra))  # type: ignore[arg-type]
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "google", "urllib3", "aiosqlite", "asyncio"):
        logging.getLogger(noisy).setLevel("WARNING")


#: A question to a database that takes this many seconds is worth looking at (docs/DEPLOYMENT.md, "Watching it").
SLOW = 0.7


@contextmanager
def watch_time(logger: logging.Logger, **what: object) -> Iterator[None]:
    """Logs what took too long. `what` never holds what somebody typed or an order's data, only names of fields."""
    started = time.perf_counter()
    try:
        yield
    finally:
        took = time.perf_counter() - started
        if took >= SLOW:
            log_event(logger, "slow query", logging.WARNING, ms=round(took * 1000), **what)


def log_event(logger: logging.Logger, message: str, level: int = logging.INFO, **fields: object) -> None:
    logger.log(level, message, extra={"extra_fields": fields})
