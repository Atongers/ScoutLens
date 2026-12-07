"""In-memory per-client sliding-window rate limiting middleware."""

from __future__ import annotations

import json
import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from starlette.types import ASGIApp, Receive, Scope, Send


class RateLimitMiddleware:
    """Limit HTTP requests by client IP with a thread-safe sliding window."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        enabled: bool = True,
        requests_per_window: int = 120,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.app = app
        self.enabled = enabled
        self.requests_per_window = requests_per_window
        self.window_seconds = window_seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._requests: defaultdict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.enabled or scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = str(client[0]) if client else "unknown"
        now = self._clock()
        blocked: tuple[list[tuple[bytes, bytes]], bytes] | None = None
        with self._lock:
            cutoff = now - self.window_seconds
            requests = self._requests[client_ip]
            while requests and requests[0] <= cutoff:
                requests.popleft()
            if len(self._requests) > 1024:
                for ip, events in list(self._requests.items()):
                    while events and events[0] <= cutoff:
                        events.popleft()
                    if not events:
                        del self._requests[ip]

                # The sweep may have removed this IP's now-empty deque.
                requests = self._requests[client_ip]

            if len(requests) >= self.requests_per_window:
                retry_after = max(1, math.ceil(requests[0] + self.window_seconds - now))
                reset_at = math.ceil(self._wall_clock() + retry_after)
                body = json.dumps(
                    {"detail": "Rate limit exceeded. Please try again later."}
                ).encode("utf-8")
                headers = [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"retry-after", str(retry_after).encode("ascii")),
                    (b"x-ratelimit-limit", str(self.requests_per_window).encode("ascii")),
                    (b"x-ratelimit-remaining", b"0"),
                    (b"x-ratelimit-reset", str(reset_at).encode("ascii")),
                ]
                blocked = (headers, body)
            else:
                requests.append(now)

        if blocked is not None:
            headers, body = blocked
            await self._send_response(send, 429, headers, body)
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _send_response(
        send: Send, status: int, headers: list[tuple[bytes, bytes]], body: bytes
    ) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": body})
