"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any

import structlog

_SECRET_KEYS = {
    "api_key",
    "groww_api_key",
    "secret",
    "api_secret",
    "groww_api_secret",
    "access_token",
    "groww_access_token",
    "totp_secret",
    "groww_totp_secret",
    "password",
    "admin_password",
    "authorization",
    "token",
    "jwt_secret_key",
    "openai_api_key",
    "anthropic_api_key",
    "google_api_key",
}

_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_KEY_VAL_PATTERN = re.compile(
    r"(api[_-]?key|api[_-]?secret|access[_-]?token|totp[_-]?secret|password)"
    r"([\"']?\s*[:=]\s*[\"']?)([^\"'\s,}]+)",
    re.IGNORECASE,
)


def redact_string(value: str) -> str:
    value = _BEARER_PATTERN.sub(r"\1[REDACTED]", value)
    value = _KEY_VAL_PATTERN.sub(r"\1\2[REDACTED]", value)
    return value


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in _SECRET_KEYS else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


def _secret_redaction_processor(
    logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    return redact_value(event_dict)


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_string(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_value(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_value(a) for a in record.args)
        return True


def configure_logging(log_level: str = "INFO", log_dir: str | None = None) -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if log_dir:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(path / "trader.log", encoding="utf-8")
        handlers.append(fh)

    redaction_filter = SecretRedactionFilter()
    for handler in handlers:
        handler.addFilter(redaction_filter)

    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=handlers,
        force=True,
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _secret_redaction_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
