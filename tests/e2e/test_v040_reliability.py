"""Offline E2E reliability and documentation verification suite for ScoutLens v0.4.0 (Phase 5)."""

from __future__ import annotations

import re
import sqlite3
import uuid
from pathlib import Path

import pytest

from tests.e2e.helpers import (
    assert_no_secrets_leaked,
    assert_valid_png,
    discover_search_results,
    parse_iso8601,
)

pytestmark = [pytest.mark.tier1, pytest.mark.api, pytest.mark.offline]

_MARKDOWN_LINK_RE = re.compile(r"(?<!\!)\[[^\]]+\]\(([^)]+)\)")


def test_v040_health_observability_and_cache_counters(api_client) -> None:
    """Verify /api/health preserves legacy fields and reports Phase 5 observability metrics."""
    initial = api_client.get("/api/health")
    assert initial.status_code == 200
    assert_no_secrets_leaked(initial.text)
    payload = initial.json()

    assert payload["status"] == "ok"
    assert payload["mode"] == "fixture"
    assert payload["cache_ready"] is True
    assert payload["version"] == "0.4.1"

    obs = payload["observability"]
    assert obs["storage_backend"] == "sqlite"
    assert isinstance(obs["cache_hits"], int)
    assert isinstance(obs["cache_misses"], int)
    assert isinstance(obs["stale_hits"], int)
    parse_iso8601(obs["latest_ingestion_at"])
    assert set(obs["seasons_freshness"].keys()) == {"2025", "2026"}
    for season_key in ("2025", "2026"):
        parse_iso8601(obs["seasons_freshness"][season_key])

    search_resp = api_client.get("/api/players/search", params={"league_id": 140, "season": 2026})
    assert search_resp.status_code == 200
    assert api_client.get("/api/competitions").status_code == 200
    assert api_client.get("/api/competitions").status_code == 200

    after = api_client.get("/api/health")
    assert after.status_code == 200
    obs_after = after.json()["observability"]
    assert obs_after["cache_hits"] > obs["cache_hits"]
    assert obs_after["cache_misses"] >= obs["cache_misses"]


def test_v040_request_id_and_security_headers_across_endpoints(api_client) -> None:
    """Verify X-Request-ID tracing and baseline security headers across 200/404/OPTIONS/PNG."""
    expected_security = {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "strict-origin-when-cross-origin",
    }

    auto_resp = api_client.get("/api/health")
    assert auto_resp.status_code == 200
    auto_id = auto_resp.headers.get("x-request-id")
    assert auto_id is not None and str(uuid.UUID(auto_id)) == auto_id
    for header_name, expected_val in expected_security.items():
        assert auto_resp.headers.get(header_name) == expected_val

    custom_id = "e2e-v040-trace.001"
    custom_resp = api_client.get("/api/health", headers={"X-Request-ID": custom_id})
    assert custom_resp.status_code == 200
    assert custom_resp.headers.get("x-request-id") == custom_id

    not_found = api_client.get("/api/does-not-exist", headers={"X-Request-ID": "bad id/with spaces"})
    assert not_found.status_code == 404
    replaced_id = not_found.headers.get("x-request-id")
    assert replaced_id is not None and replaced_id != "bad id/with spaces"
    assert str(uuid.UUID(replaced_id)) == replaced_id
    for header_name, expected_val in expected_security.items():
        assert not_found.headers.get(header_name) == expected_val

    preflight = api_client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "X-Request-ID": "e2e-preflight-1",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("x-request-id") == "e2e-preflight-1"
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"

    players = discover_search_results(api_client, league_id=140, season=2026)["results"]
    first = players[0]
    chart_resp = api_client.get(
        f"/api/players/{first['player_id']}/charts/pizza",
        params={"league_id": 140, "season": 2026, "team_id": first["team_id"]},
        headers={"X-Request-ID": "e2e-chart-1"},
    )
    assert chart_resp.status_code == 200
    assert chart_resp.headers.get("x-request-id") == "e2e-chart-1"
    for header_name, expected_val in expected_security.items():
        assert chart_resp.headers.get(header_name) == expected_val
    assert_valid_png(chart_resp.content)


def test_v040_rate_limit_429_headers_and_cors_preflight(make_api_client, tmp_path: Path) -> None:
    """Verify sliding-window 429 behavior preserves CORS preflight, X-Request-ID, and security headers."""
    client = make_api_client(
        tmp_path / "rate_limit_e2e.db",
        extra_env={
            "SCOUTLENS_RATE_LIMIT_ENABLED": "true",
            "SCOUTLENS_RATE_LIMIT_PER_MINUTE": "2",
            "SCOUTLENS_RATE_LIMIT_WINDOW_SECONDS": "60",
        },
    )
    origin = "http://localhost:5173"
    preflight_headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "GET",
        "X-Request-ID": "rl-preflight-ok",
    }

    assert client.options("/api/health", headers=preflight_headers).status_code == 200
    assert client.options("/api/health", headers=preflight_headers).status_code == 200

    assert client.get("/api/health", headers={"Origin": origin}).status_code == 200
    assert client.get("/api/health", headers={"Origin": origin}).status_code == 200

    limited = client.get(
        "/api/health",
        headers={"Origin": origin, "X-Request-ID": "rl-blocked-429"},
    )
    assert limited.status_code == 429
    assert limited.json() == {"detail": "Rate limit exceeded. Please try again later."}
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers["x-ratelimit-limit"] == "2"
    assert limited.headers["x-ratelimit-remaining"] == "0"
    assert int(limited.headers["x-ratelimit-reset"]) > 0
    assert limited.headers["x-request-id"] == "rl-blocked-429"
    assert limited.headers["access-control-allow-origin"] == origin
    assert limited.headers["x-content-type-options"] == "nosniff"
    assert limited.headers["x-frame-options"] == "DENY"
    assert limited.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_v040_stale_cache_fallback_offline(
    make_api_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify expired cached snapshots fall back to stale cache when live refresh fails."""
    db_path = tmp_path / "stale_fallback_e2e.db"
    seed_client = make_api_client(db_path)
    players = discover_search_results(seed_client, league_id=140, season=2026)["results"]
    target = players[0]

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE raw_snapshots SET source = 'api-football', fetched_at = '2020-01-01T00:00:00Z'"
        )
        conn.execute("UPDATE player_season_stats SET source = 'api-football'")
        conn.commit()

    stale_client = make_api_client(
        db_path,
        extra_env={
            "SCOUTLENS_DATA_MODE": "auto",
            "API_KEY": "dummy-e2e-test-key",
            "SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS": "60",
            "SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS": "60",
            "SCOUTLENS_API_MAX_RETRIES": "0",
        },
    )

    from app.ingestion.exceptions import ProviderTransportError

    def _failing_fetch(*_args, **_kwargs):
        raise ProviderTransportError(
            "Simulated upstream outage during E2E test",
            source="api-football",
            endpoint="/players",
        )

    assert stale_client.app.state.ingestion.live_client is not None
    monkeypatch.setattr(stale_client.app.state.ingestion.live_client, "fetch_players", _failing_fetch)

    prof_resp = stale_client.get(
        f"/api/players/{target['player_id']}",
        params={
            "league_id": 140,
            "season": 2026,
            "team_id": target["team_id"],
        },
    )
    assert prof_resp.status_code == 200
    assert_no_secrets_leaked(prof_resp.text)
    profile = prof_resp.json()
    reliability = profile["reliability"]
    assert reliability["is_cached"] is True
    assert reliability["is_stale"] is True
    assert "stale_cache_fallback:ProviderTransportError" in reliability["validation_warnings"]

    health = stale_client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["observability"]["stale_hits"] >= 1


@pytest.mark.repo
def test_v040_engineering_docs_exist_secret_free_and_links_resolve(repo_root: Path) -> None:
    """Verify v0.4.0 engineering docs exist, leak zero secrets, and have valid relative links."""
    doc_paths = (
        repo_root / "docs" / "deployment.md",
        repo_root / "docs" / "architecture.md",
        repo_root / "README.md",
        repo_root / "CONTRIBUTING.md",
        repo_root / "CHANGELOG.md",
    )

    for doc_path in doc_paths:
        assert doc_path.is_file(), f"Missing documentation file: {doc_path}"
        content = doc_path.read_text(encoding="utf-8")
        assert content.strip(), f"Documentation file is empty: {doc_path}"
        assert_no_secrets_leaked(content)

        for raw_target in _MARKDOWN_LINK_RE.findall(content):
            target = raw_target.strip().strip("<>").split()[0]
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            rel_path = target.split("#", 1)[0]
            if not rel_path:
                continue
            resolved = (doc_path.parent / rel_path).resolve()
            assert resolved.exists(), (
                f"Broken relative link {raw_target!r} in {doc_path.relative_to(repo_root)} -> {resolved}"
            )
