"""Structured JSON/text logging configuration with strict secret redaction."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, TextIO
from urllib.parse import urlsplit

from app.config import Settings
from app.ingestion.exceptions import redact_secret
from app.observability.context import get_request_id

_BEARER_TOKEN_RE = re.compile(r"(?i)\b(bearer\s+)([^\s'\",;}\]]+)")
_HEADER_OR_KEY_ASSIGN_RE = re.compile(
    r"(?i)(x-apisports-key|api_key|api_football_key|scoutlens_llm_api_key|llm_api_key|authorization)"
    r"(\s*[:=]\s*)(['\"]?)(bearer\s+)?([^\s'\",;}\]]+)\3"
)
_DB_URL_PASSWORD_RE = re.compile(
    r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:\s/@]+:)([^@\s/]+)(@)"
)
_HEX_SECRET_TOKEN_RE = re.compile(r"\b[a-fA-F0-9]{32,}\b")

_STRUCTURED_HTTP_FIELDS = ("method", "path", "status_code", "duration_ms")
_CUSTOM_EXTRA_REDACT_FIELDS = (
    "method",
    "path",
    "error",
    "detail",
    "url",
    "endpoint",
)
_HANDLER_TAG_ATTR = "_scoutlens_observability"


def _extract_env_secrets() -> tuple[str, ...]:
    """Collect active credential env values and embedded DB passwords for redaction."""
    secrets: list[str] = []
    for env_key in (
        "API_KEY",
        "API_FOOTBALL_KEY",
        "DATABASE_URL",
        "SCOUTLENS_LLM_API_KEY",
        "LLM_API_KEY",
    ):
        raw = os.environ.get(env_key)
        if not raw or not raw.strip():
            continue
        cleaned = raw.strip()
        secrets.append(cleaned)
        if env_key == "DATABASE_URL":
            try:
                parsed = urlsplit(cleaned)
                if parsed.password:
                    secrets.append(parsed.password)
            except ValueError:
                pass
    return tuple(secrets)


def redact_log_text(text: str, extra_secrets: Iterable[str | None] = ()) -> str:
    """Redact known API keys, DB credentials, auth headers, and hex tokens from log text."""
    if not text:
        return text

    redacted = text
    candidates: list[str] = list(_extract_env_secrets())
    for item in extra_secrets:
        if item and item.strip():
            candidates.append(item.strip())
            try:
                parsed = urlsplit(item.strip())
                if parsed.password:
                    candidates.append(parsed.password)
            except ValueError:
                pass

    # Replace longest secret strings first so substring matches do not leave fragments.
    for secret in sorted(set(candidates), key=len, reverse=True):
        redacted = redact_secret(redacted, secret)

    # Mask Bearer tokens before generic header/key assignments so dict-style
    # "{'Authorization': 'Bearer <token>'}" never leaks the token after "Bearer".
    redacted = _BEARER_TOKEN_RE.sub(r"\1***", redacted)
    redacted = _HEADER_OR_KEY_ASSIGN_RE.sub(r"\1\2\3\4***\3", redacted)
    redacted = _DB_URL_PASSWORD_RE.sub(r"\1***\3", redacted)
    redacted = _HEX_SECRET_TOKEN_RE.sub("***", redacted)
    return redacted


class SecretRedactingFilter(logging.Filter):
    """Sanitize log messages, formatted args, tracebacks, and attach active request ID."""

    def __init__(self, secrets: Iterable[str | None] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(
            item.strip() for item in secrets if item and item.strip()
        )
        self._exc_formatter = logging.Formatter()

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_log_text(rendered, self._secrets)
        record.args = ()

        if record.exc_info:
            formatted_exc = self._exc_formatter.formatException(record.exc_info)
            record.exc_text = redact_log_text(formatted_exc, self._secrets)
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact_log_text(record.exc_text, self._secrets)

        if record.stack_info:
            record.stack_info = redact_log_text(record.stack_info, self._secrets)

        for field_name in _CUSTOM_EXTRA_REDACT_FIELDS:
            value = getattr(record, field_name, None)
            if isinstance(value, str):
                setattr(record, field_name, redact_log_text(value, self._secrets))

        active_request_id = getattr(record, "request_id", None) or get_request_id()
        if isinstance(active_request_id, str):
            active_request_id = redact_log_text(active_request_id, self._secrets)
        record.request_id = active_request_id
        return True


def _utc_timestamp_iso(created: float) -> str:
    return (
        datetime.fromtimestamp(created, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON log entries."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _utc_timestamp_iso(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_log_text(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None) or get_request_id()
        if request_id is not None:
            payload["request_id"] = request_id

        for field_name in _STRUCTURED_HTTP_FIELDS:
            value = getattr(record, field_name, None)
            if value is not None:
                payload[field_name] = value

        if record.exc_info and not record.exc_text:
            record.exc_text = self.formatException(record.exc_info)
        if record.exc_text:
            payload["exception"] = redact_log_text(record.exc_text)

        return redact_log_text(json.dumps(payload, ensure_ascii=False, default=str))


class TextLogFormatter(logging.Formatter):
    """Emit concise structured single-line text log entries."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = _utc_timestamp_iso(record.created)
        parts = [f"{timestamp} {record.levelname} {record.name}"]
        request_id = getattr(record, "request_id", None) or get_request_id()
        if request_id is not None:
            parts.append(f"request_id={request_id}")

        parts.append(f"message={redact_log_text(record.getMessage())}")

        for field_name in _STRUCTURED_HTTP_FIELDS:
            value = getattr(record, field_name, None)
            if value is not None:
                parts.append(f"{field_name}={value}")

        line = " ".join(parts)
        if record.exc_info and not record.exc_text:
            record.exc_text = self.formatException(record.exc_info)
        if record.exc_text:
            line = f"{line} exception={redact_log_text(record.exc_text)}"
        return redact_log_text(line)


def configure_logging(
    settings: Settings,
    *,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure the 'app' logger hierarchy with JSON/text output and secret redaction."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(getattr(logging, settings.log_level, logging.INFO))
    app_logger.propagate = True

    for existing_handler in list(app_logger.handlers):
        if getattr(existing_handler, _HANDLER_TAG_ATTR, False):
            app_logger.removeHandler(existing_handler)
            existing_handler.close()

    for existing_filter in list(app_logger.filters):
        if isinstance(existing_filter, SecretRedactingFilter):
            app_logger.removeFilter(existing_filter)

    redaction_filter = SecretRedactingFilter(
        secrets=(
            settings.get_api_key_value(),
            settings.get_database_url_value(),
            settings.get_llm_api_key_value(),
        )
    )
    formatter: logging.Formatter = (
        JsonLogFormatter() if settings.log_format == "json" else TextLogFormatter()
    )

    handler = logging.StreamHandler(stream)
    handler.setLevel(getattr(logging, settings.log_level, logging.INFO))
    handler.setFormatter(formatter)
    handler.addFilter(redaction_filter)
    setattr(handler, _HANDLER_TAG_ATTR, True)

    # Filter on the logger too so propagation targets (e.g., pytest caplog) receive redacted records.
    app_logger.addFilter(redaction_filter)
    app_logger.addHandler(handler)
    return app_logger
