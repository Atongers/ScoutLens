"""Offline tests for rate limiting and security response headers."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_FIXTURES_DIR, Settings, get_settings
from app.main import create_app
from app.middleware.rate_limit import RateLimitMiddleware


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "data_mode": "fixture",
        "db_path": tmp_path / "middleware_test.db",
        "fixtures_dir": DEFAULT_FIXTURES_DIR,
    }
    values.update(overrides)
    return Settings(**values)


def test_rate_limit_returns_headers_and_cors_and_preflight_bypasses_limit(
    tmp_path: Path,
) -> None:
    app = create_app(
        _settings(
            tmp_path,
            rate_limit_per_minute=1,
            rate_limit_window_seconds=60,
        )
    )
    origin = "http://localhost:5173"
    preflight_headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "GET",
    }

    with TestClient(app) as client:
        first_preflight = client.options("/api/health", headers=preflight_headers)
        second_preflight = client.options("/api/health", headers=preflight_headers)
        assert first_preflight.status_code == second_preflight.status_code == 200

        ok = client.get("/api/health", headers={"Origin": origin})
        assert ok.status_code == 200
        blocked = client.get("/api/health", headers={"Origin": origin})

    assert blocked.status_code == 429
    assert blocked.json() == {
        "detail": "Rate limit exceeded. Please try again later."
    }
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-ratelimit-limit"] == "1"
    assert blocked.headers["x-ratelimit-remaining"] == "0"
    assert int(blocked.headers["x-ratelimit-reset"]) > 0
    assert blocked.headers["access-control-allow-origin"] == origin
    assert blocked.headers["x-content-type-options"] == "nosniff"
    assert blocked.headers["x-frame-options"] == "DENY"
    assert blocked.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_rate_limit_disabled_allows_exceeding_limit(tmp_path: Path) -> None:
    app = create_app(
        _settings(
            tmp_path,
            rate_limit_enabled=False,
            rate_limit_per_minute=1,
            rate_limit_window_seconds=60,
        )
    )
    with TestClient(app) as client:
        for _ in range(3):
            assert client.get("/api/health").status_code == 200


async def _ok_app(scope, receive, send):
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain")],
        }
    )
    await send({"type": "http.response.body", "body": b"ok"})


def _call(middleware: RateLimitMiddleware, ip: str) -> int:
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/health",
        "headers": [],
        "client": (ip, 12345),
    }
    asyncio.run(middleware(scope, receive, send))
    return sent[0]["status"]


def test_sliding_window_expiry_and_per_ip_isolation() -> None:
    now = [1000.0]
    middleware = RateLimitMiddleware(
        _ok_app,
        requests_per_window=2,
        window_seconds=60,
        clock=lambda: now[0],
        wall_clock=lambda: 1_700_000_000.0,
    )
    assert _call(middleware, "10.0.0.1") == 200
    assert _call(middleware, "10.0.0.1") == 200
    assert _call(middleware, "10.0.0.1") == 429
    # A different IP has its own budget.
    assert _call(middleware, "10.0.0.2") == 200
    # After the window slides past, the first IP is allowed again.
    now[0] += 61.0
    assert _call(middleware, "10.0.0.1") == 200


def test_security_headers_preserve_png_chart_response(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, rate_limit_enabled=False))

    with TestClient(app) as client:
        response = client.get(
            "/api/players/133609/charts/radar",
            params={"league_id": 140, "season": 2026},
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [("true", True), ("YES", True), ("1", True), ("false", False), ("off", False), ("0", False)],
)
def test_rate_limit_enabled_environment_values(
    monkeypatch: pytest.MonkeyPatch,
    raw_value: str,
    expected: bool,
) -> None:
    monkeypatch.setenv("SCOUTLENS_RATE_LIMIT_ENABLED", raw_value)
    assert get_settings(use_dotenv=False).rate_limit_enabled is expected


def test_invalid_rate_limit_enabled_environment_value_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCOUTLENS_RATE_LIMIT_ENABLED", "sometimes")

    with pytest.raises(ValueError, match="SCOUTLENS_RATE_LIMIT_ENABLED must be a boolean"):
        get_settings(use_dotenv=False)
