"""Pure-ASGI HTTP request tracing and latency logging middleware."""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.observability.context import reset_request_id, set_request_id

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_http_logger = logging.getLogger("app.http")


def _extract_valid_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers") or ():
        if name.lower() == b"x-request-id":
            decoded = value.decode("latin-1").strip()
            if _REQUEST_ID_PATTERN.fullmatch(decoded):
                return decoded
            return None
    return None


class RequestTracingMiddleware:
    """Assign/propagate X-Request-ID on every HTTP response and log request latency."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _extract_valid_request_id(scope) or str(uuid.uuid4())
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))
        start = time.perf_counter()
        status_code = 500
        errored = False

        token = set_request_id(request_id)
        request_id_bytes = request_id.encode("ascii")

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id_bytes))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            errored = True
            raise
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            log_extra = {
                "request_id": request_id,
                "method": method,
                "path": path,
                "status_code": status_code,
                "duration_ms": duration_ms,
            }
            if errored:
                _http_logger.error(
                    "%s %s failed with status=%s duration_ms=%.2f",
                    method,
                    path,
                    status_code,
                    duration_ms,
                    exc_info=True,
                    extra=log_extra,
                )
            else:
                _http_logger.info(
                    "%s %s completed with status=%s duration_ms=%.2f",
                    method,
                    path,
                    status_code,
                    duration_ms,
                    extra=log_extra,
                )
            reset_request_id(token)
