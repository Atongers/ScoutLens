"""Offline tests for API-Football retry/backoff, season TTL, and stale-cache fallback."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.config import DEFAULT_FIXTURES_DIR, Settings, get_settings
from app.ingestion.api_football import ApiFootballClient
from app.ingestion.exceptions import (
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from app.ingestion.service import IngestionService
from app.services.scout_service import ScoutService
from app.storage.repository import CacheRepository


def _player_envelope(
    *,
    player_id: int = 133609,
    name: str = "Pedri",
    team_id: int = 529,
    team_name: str = "FC Barcelona",
    league_id: int = 140,
    season: int = 2026,
    minutes: int = 1090,
    goals_total: int | None = 0,
    assists: int | None = None,
) -> dict[str, Any]:
    return {
        "get": "players",
        "parameters": {"league": str(league_id), "season": str(season)},
        "errors": [],
        "results": 1,
        "paging": {"current": 1, "total": 1},
        "response": [
            {
                "player": {
                    "id": player_id,
                    "name": name,
                    "firstname": name,
                    "lastname": name,
                    "age": 23,
                    "nationality": "Spain",
                    "height": "174 cm",
                    "weight": "60 kg",
                    "injured": False,
                },
                "statistics": [
                    {
                        "team": {"id": team_id, "name": team_name},
                        "league": {"id": league_id, "name": "La Liga", "season": season},
                        "games": {
                            "appearences": 13,
                            "lineups": 12,
                            "minutes": minutes,
                            "position": "Midfielder",
                            "rating": "7.50",
                        },
                        "goals": {"total": goals_total, "assists": assists},
                    }
                ],
            }
        ],
    }


def _live_settings(
    tmp_path: Path,
    *,
    data_mode: str = "live",
    active_ttl: int = 86400,
    completed_ttl: int = 2592000,
    cooldown_seconds: int = 300,
) -> Settings:
    return Settings(
        api_key=SecretStr("super-secret-resilience-key"),
        data_mode=data_mode,  # type: ignore[arg-type]
        db_path=tmp_path / "resilience.db",
        fixtures_dir=DEFAULT_FIXTURES_DIR,
        api_max_retries=2,
        api_retry_base_delay_seconds=0.5,
        api_retry_max_delay_seconds=4.0,
        cache_ttl_active_season_seconds=active_ttl,
        cache_ttl_completed_season_seconds=completed_ttl,
        auto_fallback_cooldown_seconds=cooldown_seconds,
    )


def test_retry_recovers_after_transient_timeout_and_5xx() -> None:
    attempts = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        if attempts == 2:
            return httpx.Response(503, json={"message": "upstream busy"})
        return httpx.Response(200, json={"errors": [], "response": [{"league": {"id": 140}}]})

    client = ApiFootballClient(
        api_key="test-key-xyz",
        max_retries=3,
        retry_base_delay=0.5,
        retry_max_delay=4.0,
        sleep_fn=delays.append,
        jitter_fn=lambda low, high: 0.0,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_leagues(league_id=140)
    assert attempts == 3
    assert delays == [0.5, 1.0]
    assert resp.payload["response"][0]["league"]["id"] == 140


def test_retry_honors_http_429_retry_after_and_payload_rate_limit() -> None:
    attempts = 0
    delays: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "3"}, json={})
        if attempts == 2:
            return httpx.Response(
                200,
                json={"errors": {"rateLimit": "Too many requests per minute"}, "response": []},
            )
        return httpx.Response(200, json=_player_envelope())

    client = ApiFootballClient(
        api_key="test-key-xyz",
        max_retries=3,
        retry_base_delay=0.5,
        retry_max_delay=2.0,
        sleep_fn=delays.append,
        jitter_fn=lambda low, high: 0.0,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_players(league_id=140, season=2026)
    assert attempts == 3
    assert delays == [3.0, 1.0]
    assert len(resp.payload["response"]) == 1


def test_retry_exhaustion_redacts_secret_in_logs_and_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "secret-token-999999"
    delays: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": f"bad gateway for {secret}"})

    client = ApiFootballClient(
        api_key=secret,
        max_retries=2,
        retry_base_delay=0.25,
        retry_max_delay=1.0,
        sleep_fn=delays.append,
        jitter_fn=lambda low, high: 0.0,
        transport=httpx.MockTransport(handler),
    )
    with caplog.at_level(logging.WARNING), pytest.raises(ProviderTransportError) as exc_info:
        client.fetch_leagues(league_id=140)

    assert len(delays) == 2
    assert secret not in str(exc_info.value)
    assert secret not in caplog.text


@pytest.mark.parametrize(
    ("status_code", "payload", "expected_exc"),
    [
        (401, {}, ProviderAuthError),
        (200, {"errors": {"plan": "Free plan cannot access season"}, "response": []}, ProviderPlanError),
        (400, {}, ProviderQueryError),
    ],
)
def test_non_transient_errors_fail_fast_without_retry(
    status_code: int,
    payload: dict[str, Any],
    expected_exc: type[Exception],
) -> None:
    calls = 0
    delays: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json=payload)

    client = ApiFootballClient(
        api_key="test-key-xyz",
        max_retries=3,
        sleep_fn=delays.append,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(expected_exc):
        client.fetch_leagues(league_id=140)

    assert calls == 1
    assert delays == []


def test_missing_api_key_fails_fast_without_retry() -> None:
    client = ApiFootballClient(api_key=None, max_retries=3)
    with pytest.raises(MissingApiKeyError):
        client.fetch_leagues(league_id=140)


def test_differentiated_season_ttls_and_stale_cache_fallback_over_fixtures(
    tmp_path: Path,
) -> None:
    now_ref = [datetime.now(UTC)]
    mode = {"fail": False}
    live_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal live_calls
        live_calls += 1
        if mode["fail"]:
            return httpx.Response(429, json={})
        season_param = int(request.url.params.get("season", "2026"))
        goals = 4 if season_param == 2026 else 2
        return httpx.Response(
            200,
            json=_player_envelope(season=season_param, goals_total=goals, assists=None),
        )

    settings = _live_settings(
        tmp_path,
        data_mode="auto",
        active_ttl=3600,
        completed_ttl=86400,
    )
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(
        settings,
        cache,
        live_client=live_client,
        clock=lambda: now_ref[0],
    )

    try:
        # Initial live fetches populate cache for completed (2025) and active (2026) seasons.
        res_2025 = service.ingest_players(league_id=140, season=2025)
        res_2026 = service.ingest_players(league_id=140, season=2026)
        assert res_2025.cache_status == "live" and res_2026.cache_status == "live"
        assert live_calls == 2

        # Advance 2 hours: active season (2026, TTL=1h) expires; completed season (2025, TTL=24h) stays fresh.
        now_ref[0] += timedelta(hours=2)
        fresh_2025 = service.ingest_players(league_id=140, season=2025)
        assert fresh_2025.is_cached is True
        assert fresh_2025.is_stale is False
        assert fresh_2025.cache_status == "fresh"
        assert live_calls == 2

        # Upstream hits 429: expired active season (2026) serves stale cache INSTEAD of fixture fallback.
        mode["fail"] = True
        stale_2026 = service.ingest_players(league_id=140, season=2026)
        assert live_calls == 3
        assert stale_2026.source == "sqlite-cache"
        assert stale_2026.is_cached is True
        assert stale_2026.is_stale is True
        assert stale_2026.fallback_used is True
        assert stale_2026.cache_status == "stale"
        assert "stale_cache_fallback:ProviderRateLimitError" in stale_2026.warnings
        assert len(stale_2026.records) == 1
        assert stale_2026.records[0].goals_total == 4
        assert stale_2026.records[0].assists is None

        latest_run = cache.get_latest_ingestion_run(league_id=140, season=2026)
        assert latest_run is not None
        assert latest_run["status"] == "fallback"

        # Verify ScoutService propagates stale status and warning to ReliabilityMetadata.
        scout_service = ScoutService(settings, cache, service)
        profile = scout_service.get_player_profile(player_id=133609, league_id=140, season=2026)
        assert profile.reliability.is_cached is True
        assert profile.reliability.is_stale is True
        assert "stale_cache_fallback:ProviderRateLimitError" in profile.reliability.validation_warnings
    finally:
        live_client.close()
        cache.close()


def test_stale_cache_fallback_in_live_mode_preserves_zero_and_null_and_disables_when_ttl_zero(
    tmp_path: Path,
) -> None:
    now_ref = [datetime.now(UTC)]
    mode = {"fail": False}

    def handler(_: httpx.Request) -> httpx.Response:
        if mode["fail"]:
            return httpx.Response(503, json={})
        return httpx.Response(
            200,
            json=_player_envelope(season=2026, goals_total=0, assists=None),
        )

    settings = _live_settings(tmp_path, data_mode="live", active_ttl=60)
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(settings, cache, live_client=live_client, clock=lambda: now_ref[0])

    try:
        initial = service.ingest_players(league_id=140, season=2026)
        assert initial.records[0].goals_total == 0
        assert initial.records[0].assists is None

        now_ref[0] += timedelta(minutes=5)
        mode["fail"] = True
        stale = service.ingest_players(league_id=140, season=2026)
        assert stale.is_stale is True
        assert stale.records[0].goals_total == 0
        assert stale.records[0].assists is None

        # TTL = 0 disables expiration completely -> returns fresh cache without calling upstream.
        no_ttl_settings = _live_settings(tmp_path, data_mode="live", active_ttl=0)
        no_ttl_service = IngestionService(
            no_ttl_settings,
            cache,
            live_client=live_client,
            clock=lambda: now_ref[0],
        )
        fresh = no_ttl_service.ingest_players(league_id=140, season=2026)
        assert fresh.is_cached is True
        assert fresh.is_stale is False
        assert fresh.cache_status == "fresh"
    finally:
        live_client.close()
        cache.close()


def test_resilience_settings_env_parsing_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCOUTLENS_API_MAX_RETRIES", "5")
    monkeypatch.setenv("SCOUTLENS_API_RETRY_BASE_DELAY_SECONDS", "0.25")
    monkeypatch.setenv("SCOUTLENS_API_RETRY_MAX_DELAY_SECONDS", "12.0")
    monkeypatch.setenv("SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS", "7200")
    monkeypatch.setenv("SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS", "0")

    loaded = get_settings(use_dotenv=False)
    assert loaded.api_max_retries == 5
    assert loaded.api_retry_base_delay_seconds == 0.25
    assert loaded.api_retry_max_delay_seconds == 12.0
    assert loaded.cache_ttl_active_season_seconds == 7200
    assert loaded.cache_ttl_completed_season_seconds == 0

    monkeypatch.setenv("SCOUTLENS_API_RETRY_MAX_DELAY_SECONDS", "0.1")
    with pytest.raises(ValueError, match="api_retry_max_delay_seconds"):
        get_settings(use_dotenv=False)


def test_switching_data_mode_isolates_cache_and_cohorts(tmp_path: Path) -> None:
    db_path = tmp_path / "mode_switch.db"
    cache = CacheRepository(db_path)

    try:
        # Step 1: Seed local-fixture mode.
        fx_settings = Settings(
            data_mode="fixture",
            db_path=db_path,
            fixtures_dir=DEFAULT_FIXTURES_DIR,
        )
        fx_ingestion = IngestionService(fx_settings, cache)
        fx_service = ScoutService(fx_settings, cache, fx_ingestion)
        fx_search = fx_service.search_players(q="Pedri", league_id=140, season=2026)
        assert fx_search.total == 1
        assert fx_search.source == "local-fixture"

        # Step 2: Switch to live mode on the SAME SQLite DB -> must NOT serve local-fixture cache!
        live_calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal live_calls
            live_calls += 1
            return httpx.Response(
                200,
                json=_player_envelope(player_id=133609, name="Pedri", season=2026, goals_total=7),
            )

        live_settings = _live_settings(tmp_path, data_mode="live", active_ttl=3600)
        live_settings = live_settings.model_copy(update={"db_path": db_path})
        live_client = ApiFootballClient(
            api_key=live_settings.get_api_key_value(),
            max_retries=0,
            transport=httpx.MockTransport(handler),
        )
        live_ingestion = IngestionService(live_settings, cache, live_client=live_client)
        live_service = ScoutService(live_settings, cache, live_ingestion)
        try:
            live_search = live_service.search_players(q="", league_id=140, season=2026)
            assert live_calls == 1
            assert live_search.total == 1
            assert live_search.source == "api-football"

            # Profile & cohort must see only api-football data (no duplicate fixture Pedri).
            profile = live_service.get_player_profile(player_id=133609, league_id=140, season=2026)
            assert profile.reliability.peer_group_size == 1
            goals_metric = next(m for m in profile.metrics if m.key == "goals_total")
            assert goals_metric.raw_value == 7

            # Fixture rows remain completely intact when switching back to fixture mode.
            fx_again = fx_service.search_players(q="Pedri", league_id=140, season=2026)
            assert fx_again.is_cached is True
            assert fx_again.total == 1
            fx_profile = fx_service.get_player_profile(player_id=133609, league_id=140, season=2026)
            assert fx_profile.reliability.peer_group_size >= 7
        finally:
            live_client.close()
    finally:
        cache.close()


def test_auto_mode_fallback_cooldown_prevents_cache_poisoning(tmp_path: Path) -> None:
    now_ref = [datetime.now(UTC)]
    state = {"fail": True}
    live_calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal live_calls
        live_calls += 1
        if state["fail"]:
            return httpx.Response(503, json={})
        return httpx.Response(
            200,
            json=_player_envelope(player_id=133609, name="Pedri", season=2026, goals_total=9),
        )

    settings = _live_settings(
        tmp_path,
        data_mode="auto",
        active_ttl=86400,
        cooldown_seconds=300,
    )
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(settings, cache, live_client=live_client, clock=lambda: now_ref[0])

    try:
        # Attempt 1: live fails -> falls back to local-fixture, enters 300s cooldown.
        first = service.ingest_players(league_id=140, season=2026)
        assert live_calls == 1
        assert first.fallback_used is True
        assert first.source == "local-fixture"
        assert first.data_source == "local-fixture"

        # Attempt 2 (within cooldown): serves fixture without burning live API calls.
        now_ref[0] += timedelta(seconds=60)
        second = service.ingest_players(league_id=140, season=2026)
        assert live_calls == 1
        assert second.fallback_used is True
        assert "auto_fallback_cooldown_active" in second.warnings

        # Attempt 3 (after cooldown expires): automatically retries live and switches cleanly!
        state["fail"] = False
        now_ref[0] += timedelta(seconds=241)
        third = service.ingest_players(league_id=140, season=2026)
        assert live_calls == 2
        assert third.fallback_used is False
        assert third.source == "api-football"
        assert third.data_source == "api-football"
        assert len(third.records) == 1
        assert third.records[0].goals_total == 9

        # Subsequent call hits fresh api-football cache.
        fourth = service.ingest_players(league_id=140, season=2026)
        assert live_calls == 2
        assert fourth.is_cached is True
        assert fourth.data_source == "api-football"
    finally:
        live_client.close()
        cache.close()


def test_leagues_metadata_source_isolation_and_ttl_stale_fallback(tmp_path: Path) -> None:
    now_ref = [datetime.now(UTC)]
    state = {"fail": False}
    live_calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal live_calls
        live_calls += 1
        if state["fail"]:
            return httpx.Response(503, json={})
        return httpx.Response(
            200,
            json={
                "errors": [],
                "response": [
                    {
                        "league": {"id": 140, "name": "La Liga Live", "logo": None},
                        "country": {"name": "Spain"},
                        "seasons": [{"year": 2025, "current": False}, {"year": 2026, "current": True}],
                    }
                ],
            },
        )

    db_path = tmp_path / "leagues_iso.db"
    cache = CacheRepository(db_path)
    try:
        # Seed fixture metadata first.
        fx_settings = Settings(data_mode="fixture", db_path=db_path, fixtures_dir=DEFAULT_FIXTURES_DIR)
        fx_service = ScoutService(fx_settings, cache, IngestionService(fx_settings, cache))
        assert fx_service.get_competitions()[0].league_name == "La Liga"

        # Switch to live mode with 60s TTL -> must fetch live metadata instead of fixture metadata.
        live_settings = _live_settings(tmp_path, data_mode="live", active_ttl=60).model_copy(
            update={"db_path": db_path}
        )
        live_client = ApiFootballClient(
            api_key=live_settings.get_api_key_value(),
            max_retries=0,
            transport=httpx.MockTransport(handler),
        )
        live_ingestion = IngestionService(
            live_settings, cache, live_client=live_client, clock=lambda: now_ref[0]
        )
        live_service = ScoutService(live_settings, cache, live_ingestion)
        try:
            assert live_service.get_competitions()[0].league_name == "La Liga Live"
            assert live_calls == 1

            # After TTL expires and upstream returns 503 -> serve stale live metadata instead of fixture.
            now_ref[0] += timedelta(seconds=120)
            state["fail"] = True
            assert live_service.get_competitions()[0].league_name == "La Liga Live"
            assert live_calls == 2
        finally:
            live_client.close()
    finally:
        cache.close()


def test_auto_fallback_cooldown_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS", "120")
    assert get_settings(use_dotenv=False).auto_fallback_cooldown_seconds == 120

    monkeypatch.setenv("SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS", "-5")
    with pytest.raises(ValueError, match="SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS"):
        get_settings(use_dotenv=False)


def test_plan_error_takes_precedence_over_access_auth_error() -> None:
    for errors_payload in (
        {"access": "Free plans do not have access to this season."},
        {"plan": "Access denied for this plan."},
        ["Free plans do not have access to this season."],
    ):
        with pytest.raises(ProviderPlanError):
            ApiFootballClient._classify_api_errors(errors_payload, "/players", "secret-key")

    with pytest.raises(ProviderAuthError):
        ApiFootballClient._classify_api_errors(
            {"token": "Invalid API key provided."}, "/players", "secret-key"
        )


def test_daily_quota_error_fails_fast_without_retry() -> None:
    calls = 0
    delays: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "errors": {"requests": "You have reached the request limit for the day."},
                "response": [],
            },
        )

    client = ApiFootballClient(
        api_key="test-key-daily",
        max_retries=3,
        sleep_fn=delays.append,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderRateLimitError) as exc_info:
        client.fetch_players(league_id=140, season=2026)

    assert exc_info.value.retryable is False
    assert calls == 1
    assert delays == []


def test_pagination_applies_page_delay_between_requests() -> None:
    requested_pages: list[str] = []
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        requested_pages.append(str(page))
        payload = _player_envelope(player_id=5000 + page, name=f"Player {page}")
        payload["paging"] = {"current": page, "total": 3}
        return httpx.Response(200, json=payload)

    client = ApiFootballClient(
        api_key="test-key-delay",
        max_pages=5,
        page_delay=0.5,
        max_retries=0,
        sleep_fn=delays.append,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_players(league_id=140, season=2026)
    assert requested_pages == ["1", "2", "3"]
    assert delays == [0.5, 0.5]
    assert len(resp.payload["response"]) == 3
    assert resp.payload["paging"]["truncated"] is False


def test_mid_pagination_failure_preserves_partial_pages_and_marks_partial_run(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        if page == 1:
            payload = _player_envelope(player_id=133609, name="Pedri")
            payload["paging"] = {"current": 1, "total": 3}
            return httpx.Response(200, json=payload)
        return httpx.Response(429, json={})

    settings = _live_settings(tmp_path, data_mode="live")
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_pages=5,
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(settings, cache, live_client=live_client)
    try:
        res = service.ingest_players(league_id=140, season=2026)
        assert len(res.records) == 1
        assert res.records[0].player_id == 133609
        assert "partial_pagination:ProviderRateLimitError" in res.warnings
        run = cache.get_latest_ingestion_run(league_id=140, season=2026)
        assert run is not None
        assert run["status"] == "partial"

        # Page 1 failure must still raise rather than silently succeeding.
        def fail_page_1(_: httpx.Request) -> httpx.Response:
            return httpx.Response(503, json={})

        failing_client = ApiFootballClient(
            api_key=settings.get_api_key_value(),
            max_retries=0,
            transport=httpx.MockTransport(fail_page_1),
        )
        try:
            with pytest.raises(ProviderTransportError):
                failing_client.fetch_players(league_id=140, season=2026)
        finally:
            failing_client.close()
    finally:
        live_client.close()
        cache.close()


def test_single_flight_lock_coalesces_concurrent_cache_misses(tmp_path: Path) -> None:
    calls = 0
    call_lock = threading.Lock()
    barrier = threading.Barrier(4)

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        with call_lock:
            calls += 1
        time.sleep(0.05)
        return httpx.Response(200, json=_player_envelope(player_id=133609, name="Pedri"))

    settings = _live_settings(tmp_path, data_mode="live", active_ttl=3600)
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(settings, cache, live_client=live_client)
    try:
        def worker(_: int):
            barrier.wait(timeout=5.0)
            return service.ingest_players(league_id=140, season=2026)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(worker, range(4)))

        assert calls == 1
        assert sum(1 for r in results if not r.is_cached) == 1
        assert sum(1 for r in results if r.is_cached) == 3
    finally:
        live_client.close()
        cache.close()


def test_search_cached_profile_emits_partial_cohort_warning_and_respects_ttl(
    tmp_path: Path,
) -> None:
    now_ref = [datetime.now(UTC)]
    state = {"fail": False}
    live_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal live_calls
        live_calls += 1
        if state["fail"]:
            return httpx.Response(503, json={})
        season_param = int(request.url.params.get("season", "2026"))
        return httpx.Response(
            200,
            json=_player_envelope(
                player_id=133609,
                name="Pedri",
                season=season_param,
                goals_total=3 if live_calls == 1 else 8,
            ),
        )

    settings = _live_settings(tmp_path, data_mode="live", active_ttl=60)
    cache = CacheRepository(settings.db_path)
    live_client = ApiFootballClient(
        api_key=settings.get_api_key_value(),
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    ingestion = IngestionService(
        settings, cache, live_client=live_client, clock=lambda: now_ref[0]
    )
    scout_service = ScoutService(settings, cache, ingestion)
    try:
        # Ingest only via >=4-char search so no full-season snapshot exists.
        ingestion.ingest_players(league_id=140, season=2026, search="Pedri")
        assert live_calls == 1

        # Fresh profile hits search-cached row and flags partial_cohort_from_search.
        fresh_profile = scout_service.get_player_profile(
            player_id=133609, league_id=140, season=2026
        )
        assert "partial_cohort_from_search" in fresh_profile.reliability.validation_warnings
        assert fresh_profile.reliability.peer_group_size == 1

        # Expire TTL and force upstream outage -> serves stale record with warning rather than caching forever.
        now_ref[0] += timedelta(seconds=120)
        state["fail"] = True
        calls_before = live_calls
        stale_profile = scout_service.get_player_profile(
            player_id=133609, league_id=140, season=2026
        )
        assert live_calls > calls_before
        assert stale_profile.reliability.is_stale is True
        assert "stale_cache_fallback:ProviderTransportError" in stale_profile.reliability.validation_warnings
        assert "partial_cohort_from_search" in stale_profile.reliability.validation_warnings
    finally:
        live_client.close()
        cache.close()


def test_pagination_settings_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCOUTLENS_API_MAX_PAGES", "35")
    monkeypatch.setenv("SCOUTLENS_API_PAGE_DELAY_SECONDS", "6.5")
    loaded = get_settings(use_dotenv=False)
    assert loaded.max_pages_per_query == 35
    assert loaded.api_page_delay_seconds == 6.5

    monkeypatch.setenv("SCOUTLENS_API_MAX_PAGES", "0")
    with pytest.raises(ValueError, match="SCOUTLENS_API_MAX_PAGES"):
        get_settings(use_dotenv=False)

    monkeypatch.setenv("SCOUTLENS_API_MAX_PAGES", "20")
    monkeypatch.setenv("SCOUTLENS_API_PAGE_DELAY_SECONDS", "-0.5")
    with pytest.raises(ValueError, match="SCOUTLENS_API_PAGE_DELAY_SECONDS"):
        get_settings(use_dotenv=False)
