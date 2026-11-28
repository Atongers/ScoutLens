"""Offline tests for API-Football client, local fixture provider, config, and IngestionService."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings, get_settings
from app.ingestion import (
    ApiFootballClient,
    FootballDataProvider,
    IngestionService,
    LocalFixtureProvider,
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderTransportError,
)
from app.ingestion.base import ProviderResponse as BaseProviderResponse
from app.schemas.provider import ProviderResponse as SchemaProviderResponse
from app.storage.repository import CacheRepository


def _minimal_player_envelope(
    player_id: int = 133609,
    name: str = "Pedri",
    team_id: int = 529,
    team_name: str = "FC Barcelona",
    league_id: int = 140,
    season: int = 2026,
    minutes: int = 1090,
) -> dict:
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
                            "lineups": 13,
                            "minutes": minutes,
                            "position": "Midfielder",
                            "rating": "7.75",
                            "captain": False,
                        },
                        "substitutes": {"in": 0, "out": 2, "bench": 0},
                        "shots": {"total": 15, "on": 7},
                        "goals": {"total": 3, "conceded": 0, "assists": 4, "saves": None},
                        "passes": {"total": 850, "key": 30, "accuracy": "90"},
                        "tackles": {"total": 22, "blocks": 2, "interceptions": 12},
                        "duels": {"total": 100, "won": 60},
                        "dribbles": {"attempts": 25, "success": 18, "past": None},
                        "fouls": {"drawn": 20, "committed": 8},
                        "cards": {"yellow": 1, "yellowred": 0, "red": 0},
                        "penalty": {"won": 0, "commited": 0, "scored": 0, "missed": 0, "saved": None},
                    }
                ],
            }
        ],
    }


def test_provider_response_canonical_identity() -> None:
    assert BaseProviderResponse is SchemaProviderResponse
    assert ProviderResponse is SchemaProviderResponse
    resp = ProviderResponse({"ok": True}, "local-fixture", "2026-11-27T15:00:00Z")
    assert resp.source == "local-fixture"
    assert resp.payload == {"ok": True}


def test_config_secret_redaction_and_env_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_val = "ULTRA_SECRET_KEY_XYZ"
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setenv("API_FOOTBALL_KEY", secret_val)
    monkeypatch.setenv("SCOUTLENS_DATA_MODE", "fixture")

    settings = get_settings(env_file=tmp_path / "missing.env", use_dotenv=False)
    assert settings.has_api_key is True
    assert settings.get_api_key_value() == secret_val
    assert settings.data_mode == "fixture"
    assert secret_val not in repr(settings)
    assert secret_val not in str(settings)

    # Empty API_KEY env var overrides any .env fallback.
    fake_env = tmp_path / ".env"
    fake_env.write_text("API_KEY=SHOULD_NOT_BE_READ\n", encoding="utf-8")
    monkeypatch.setenv("API_KEY", "")
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    keyless = get_settings(env_file=fake_env, use_dotenv=True)
    assert keyless.has_api_key is False
    assert keyless.get_api_key_value() is None


def test_api_client_headers_and_base_url() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json=_minimal_player_envelope(),
            headers={"x-ratelimit-requests-remaining": "95"},
        )

    with ApiFootballClient(
        api_key="TEST_KEY_123",
        transport=httpx.MockTransport(handler),
    ) as client:
        assert isinstance(client, FootballDataProvider)
        response = client.fetch_players(league_id=140, season=2026, search="Pedri")

    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req.url.host == "v3.football.api-sports.io"
    assert req.url.path == "/players"
    assert req.headers["x-apisports-key"] == "TEST_KEY_123"
    assert response.source == "api-football"
    assert response.fetched_at.endswith("Z")
    assert response.rate_limit_remaining == 95


def test_api_client_missing_key_raises_without_http() -> None:
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP request to {request.url}")

    for blank_key in (None, "", "   "):
        client = ApiFootballClient(
            api_key=blank_key,
            transport=httpx.MockTransport(fail_if_called),
        )
        with pytest.raises(MissingApiKeyError):
            client.fetch_players(league_id=140, season=2026)
        client.close()


def test_api_client_redacts_secret_in_errors_and_repr() -> None:
    secret = "TEST_SECRET_999"

    def handler(request: httpx.Request) -> httpx.Response:
        if "force500" in str(request.url):
            return httpx.Response(500, text=f"Server error for {secret}")
        return httpx.Response(401, text=f"Unauthorized key {secret}")

    client = ApiFootballClient(api_key=secret, transport=httpx.MockTransport(handler))
    assert secret not in repr(client)
    assert secret not in str(client)

    with pytest.raises(ProviderAuthError) as auth_exc:
        client.fetch_players(league_id=140, season=2026)
    assert secret not in str(auth_exc.value)

    with pytest.raises(ProviderTransportError) as transport_exc:
        client._request("/players", params={"force500": 1})
    assert secret not in str(transport_exc.value)
    client.close()


def test_api_client_http200_errors_polymorphism() -> None:
    scenarios = [
        ([], None),
        ({}, None),
        ({"rateLimit": "Too many requests"}, ProviderRateLimitError),
        (
            {"requests": "You have reached the request limit for the day, upgrade your plan."},
            ProviderRateLimitError,
        ),
        ({"error": "Too many requests, please slow down."}, ProviderRateLimitError),
        ({"plan": "Free plans do not have access to this season."}, ProviderPlanError),
        (
            {"season": "Free plans do not have access to this season, try between 2021 and 2023."},
            ProviderPlanError,
        ),
        (["Free plans do not have access to this season."], ProviderPlanError),
        ({"token": "Invalid application key"}, ProviderAuthError),
        ({"error": "Invalid API key provided."}, ProviderAuthError),
        ({"season": "Invalid season"}, ProviderQueryError),
    ]

    for errors_field, expected_exc in scenarios:
        def handler(request: httpx.Request, err=errors_field) -> httpx.Response:
            payload = _minimal_player_envelope()
            payload["errors"] = err
            return httpx.Response(200, json=payload)

        client = ApiFootballClient(
            api_key="VALID_TEST_KEY",
            transport=httpx.MockTransport(handler),
        )
        if expected_exc is None:
            resp = client.fetch_players(league_id=140, season=2026)
            assert resp.payload["results"] == 1
        else:
            with pytest.raises(expected_exc):
                client.fetch_players(league_id=140, season=2026)
        client.close()


def test_api_client_search_min_4_chars_guard() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_minimal_player_envelope())

    client = ApiFootballClient(api_key="VALID_TEST_KEY", transport=httpx.MockTransport(handler))
    for short_query in ("Gil", " ab "):
        with pytest.raises(ProviderQueryError):
            client.fetch_players(league_id=140, season=2026, search=short_query)
    assert calls == 0

    resp = client.fetch_players(league_id=140, season=2026, search="Pedri")
    assert calls == 1
    assert resp.payload["results"] == 1
    client.close()


def test_api_client_pagination_merges_pages() -> None:
    requested_pages: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        requested_pages.append(str(page))
        payload = _minimal_player_envelope(player_id=1000 + page, name=f"Player {page}")
        payload["paging"] = {"current": page, "total": 3}
        return httpx.Response(200, json=payload)

    client = ApiFootballClient(
        api_key="VALID_TEST_KEY",
        max_pages=5,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_players(league_id=140, season=2026)
    client.close()

    assert requested_pages == ["1", "2", "3"]
    assert resp.pages_fetched == 3
    assert resp.payload["results"] == 3
    assert [item["player"]["id"] for item in resp.payload["response"]] == [1001, 1002, 1003]


def test_api_client_pagination_respects_max_pages() -> None:
    requested_pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        requested_pages.append(str(page))
        payload = _minimal_player_envelope(player_id=2000 + page, name=f"Player {page}")
        payload["paging"] = {"current": page, "total": 5}
        return httpx.Response(200, json=payload)

    client = ApiFootballClient(
        api_key="VALID_TEST_KEY",
        max_pages=2,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_players(league_id=140, season=2026)
    client.close()

    assert requested_pages == ["1", "2"]
    assert resp.payload["paging"]["truncated"] is True
    assert resp.payload["results"] == 2


def test_api_client_stagnant_pagination_marks_truncated() -> None:
    requested_pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        requested_pages.append(str(page))
        payload = _minimal_player_envelope(player_id=3000 + page, name=f"Player {page}")
        # Simulate buggy upstream repeating current=1 while total=3.
        payload["paging"] = {"current": 1, "total": 3}
        return httpx.Response(200, json=payload)

    client = ApiFootballClient(
        api_key="VALID_TEST_KEY",
        max_pages=5,
        transport=httpx.MockTransport(handler),
    )
    resp = client.fetch_players(league_id=140, season=2026)
    client.close()

    assert requested_pages == ["1", "2"]
    assert resp.pages_fetched == 2
    assert resp.payload["paging"]["truncated"] is True


def test_local_fixture_leagues_and_seasons() -> None:
    provider = LocalFixtureProvider()
    assert isinstance(provider, FootballDataProvider)

    leagues = provider.fetch_leagues(league_id=140)
    assert leagues.source == "local-fixture"
    seasons = leagues.payload["response"][0]["seasons"]
    by_year = {s["year"]: s for s in seasons}
    assert by_year[2025]["current"] is False
    assert by_year[2026]["current"] is True

    player_seasons = provider.fetch_player_seasons()
    assert player_seasons.payload["response"] == [2025, 2026]

    mastantuono_seasons = provider.fetch_player_seasons(player_id=411000)
    assert mastantuono_seasons.payload["response"] == [2026]


def test_local_fixture_search_short_and_accents() -> None:
    provider = LocalFixtureProvider()

    gil = provider.fetch_players(league_id=140, season=2026, search="gil")
    assert gil.payload["results"] == 1
    assert gil.payload["response"][0]["player"]["id"] == 18420
    assert len(gil.payload["response"][0]["statistics"]) == 2

    pau = provider.fetch_players(league_id=140, season=2026, search="PAU")
    assert any(item["player"]["id"] == 386829 for item in pau.payload["response"])

    alvarez = provider.fetch_players(league_id=140, season=2025, search="alvarez")
    assert any(item["player"]["id"] == 154 for item in alvarez.payload["response"])


def test_ingestion_service_cache_hit_skips_provider(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_minimal_player_envelope(player_id=133609, name="Pedri"))

    settings = Settings(
        api_key=SecretStr("LIVE_TEST_KEY"),
        data_mode="live",
        db_path=tmp_path / "cache.db",
    )
    cache = CacheRepository(settings.db_path)
    client = ApiFootballClient(api_key="LIVE_TEST_KEY", transport=httpx.MockTransport(handler))
    service = IngestionService(settings=settings, cache=cache, live_client=client)

    first = service.ingest_players(league_id=140, season=2026, search="Pedri")
    assert calls == 1
    assert first.is_cached is False
    assert first.source == "api-football"
    assert len(first.records) == 1

    second = service.ingest_players(league_id=140, season=2026, search="Pedri")
    assert calls == 1
    assert second.is_cached is True
    assert second.source == "sqlite-cache"
    assert len(second.records) == 1

    refreshed = service.ingest_players(
        league_id=140,
        season=2026,
        search="Pedri",
        force_refresh=True,
    )
    assert calls == 2
    assert refreshed.is_cached is False
    client.close()


def test_ingestion_service_auto_fallback_on_plan_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = _minimal_player_envelope()
        payload["errors"] = {"plan": "Free plans do not have access to this season."}
        return httpx.Response(200, json=payload)

    auto_settings = Settings(
        api_key=SecretStr("FREE_PLAN_KEY"),
        data_mode="auto",
        db_path=tmp_path / "auto.db",
    )
    cache = CacheRepository(auto_settings.db_path)
    client = ApiFootballClient(api_key="FREE_PLAN_KEY", transport=httpx.MockTransport(handler))
    auto_service = IngestionService(settings=auto_settings, cache=cache, live_client=client)

    result = auto_service.ingest_players(league_id=140, season=2026)
    assert result.fallback_used is True
    assert result.source == "local-fixture"
    assert len(result.records) == 25
    latest_run = cache.get_latest_ingestion_run(league_id=140, season=2026)
    assert latest_run is not None
    assert latest_run["status"] == "fallback"

    live_settings = Settings(
        api_key=SecretStr("FREE_PLAN_KEY"),
        data_mode="live",
        db_path=tmp_path / "live.db",
    )
    live_cache = CacheRepository(live_settings.db_path)
    live_service = IngestionService(settings=live_settings, cache=live_cache, live_client=client)
    with pytest.raises(ProviderPlanError):
        live_service.ingest_players(league_id=140, season=2026)
    client.close()


def test_ingestion_service_auto_fallback_on_season_plan_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = _minimal_player_envelope()
        payload["errors"] = {
            "season": "Free plans do not have access to this season, try between 2021 and 2023."
        }
        payload["response"] = []
        return httpx.Response(200, json=payload)

    auto_settings = Settings(
        api_key=SecretStr("FREE_PLAN_KEY"),
        data_mode="auto",
        db_path=tmp_path / "auto_season.db",
    )
    cache = CacheRepository(auto_settings.db_path)
    client = ApiFootballClient(api_key="FREE_PLAN_KEY", transport=httpx.MockTransport(handler))
    auto_service = IngestionService(settings=auto_settings, cache=cache, live_client=client)

    result = auto_service.ingest_players(league_id=140, season=2026)
    assert result.fallback_used is True
    assert result.source == "local-fixture"
    assert len(result.records) == 25
    assert "fallback_to_fixture:ProviderPlanError" in result.warnings
    client.close()


def test_ingestion_service_short_search_live_or_auto(tmp_path: Path) -> None:
    seen_queries: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_queries.append(request.url.params.get("search"))
        fixture_payload = json.loads(
            Path(__file__).resolve().parent.parent.joinpath("fixtures/players_140_2026.json").read_text(
                encoding="utf-8"
            )
        )
        return httpx.Response(200, json=fixture_payload)

    settings = Settings(
        api_key=SecretStr("LIVE_TEST_KEY"),
        data_mode="auto",
        db_path=tmp_path / "short_search.db",
    )
    cache = CacheRepository(settings.db_path)
    client = ApiFootballClient(api_key="LIVE_TEST_KEY", transport=httpx.MockTransport(handler))
    service = IngestionService(settings=settings, cache=cache, live_client=client)

    first = service.ingest_players(league_id=140, season=2026, search="Gil")
    assert seen_queries == [None]
    assert len(first.records) == 2
    assert all(r.player_id == 18420 for r in first.records)

    # Second short search (even for a different <4-char query!) reuses full-league snapshot.
    second = service.ingest_players(league_id=140, season=2026, search="Pau")
    assert seen_queries == [None]
    assert second.is_cached is True
    assert any(r.player_id == 386829 for r in second.records)
    client.close()


def test_ingestion_service_player_id_reuses_full_season_cache(tmp_path: Path) -> None:
    requested_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_params.append(dict(request.url.params))
        fixture_payload = json.loads(
            Path(__file__).resolve().parent.parent.joinpath("fixtures/players_140_2026.json").read_text(
                encoding="utf-8"
            )
        )
        return httpx.Response(200, json=fixture_payload)

    settings = Settings(
        api_key=SecretStr("LIVE_TEST_KEY"),
        data_mode="live",
        db_path=tmp_path / "player_id_cache.db",
    )
    cache = CacheRepository(settings.db_path)
    client = ApiFootballClient(api_key="LIVE_TEST_KEY", transport=httpx.MockTransport(handler))
    service = IngestionService(settings=settings, cache=cache, live_client=client)

    season_res = service.ensure_season_cached(league_id=140, season=2026)
    assert season_res.is_cached is False
    assert len(requested_params) == 1

    # Complete full-season snapshot satisfies player_id queries without extra API calls.
    gil = service.ingest_players(league_id=140, season=2026, player_id=18420)
    assert len(requested_params) == 1
    assert gil.is_cached is True
    assert gil.source == "sqlite-cache"
    assert len(gil.records) == 2

    missing = service.ingest_players(league_id=140, season=2026, player_id=999999)
    assert len(requested_params) == 1
    assert missing.is_cached is True
    assert missing.records == []
    client.close()


def test_ingestion_service_truncated_season_cache_fetches_missing_player_id(
    tmp_path: Path,
) -> None:
    requested_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_params.append(dict(request.url.params))
        if request.url.params.get("id") == "999":
            return httpx.Response(200, json=_minimal_player_envelope(player_id=999, name="Late Page"))
        payload = _minimal_player_envelope(player_id=133609, name="Pedri")
        payload["paging"] = {"current": 1, "total": 3}
        return httpx.Response(200, json=payload)

    settings = Settings(
        api_key=SecretStr("LIVE_TEST_KEY"),
        data_mode="live",
        max_pages_per_query=1,
        db_path=tmp_path / "truncated_player_id.db",
    )
    cache = CacheRepository(settings.db_path)
    client = ApiFootballClient(
        api_key="LIVE_TEST_KEY",
        max_pages=1,
        transport=httpx.MockTransport(handler),
    )
    service = IngestionService(settings=settings, cache=cache, live_client=client)

    service.ensure_season_cached(league_id=140, season=2026)
    assert len(requested_params) == 1

    # Player present in cached rows reuses cache even if full snapshot was truncated.
    pedri = service.ingest_players(league_id=140, season=2026, player_id=133609)
    assert len(requested_params) == 1
    assert pedri.is_cached is True
    assert len(pedri.records) == 1

    # Player absent from truncated snapshot triggers provider fetch for that player_id.
    late = service.ingest_players(league_id=140, season=2026, player_id=999)
    assert len(requested_params) == 2
    assert requested_params[1]["id"] == "999"
    assert late.is_cached is False
    assert len(late.records) == 1
    assert late.records[0].player_id == 999
    client.close()


def test_m2_no_pandas_or_mplsoccer_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pandas", None)
    monkeypatch.setitem(sys.modules, "mplsoccer", None)

    import app.config  # noqa: F401
    import app.ingestion  # noqa: F401
    import app.schemas  # noqa: F401
    import app.storage  # noqa: F401
    import app.validation  # noqa: F401


def test_settings_preview_cors_origins_and_sample_threshold_order() -> None:
    defaults = Settings()
    assert "http://localhost:4173" in defaults.cors_origins
    assert "http://127.0.0.1:4173" in defaults.cors_origins

    with pytest.raises(ValidationError, match="very_small_sample_minutes"):
        Settings(very_small_sample_minutes=900, small_sample_minutes=900)

    with pytest.raises(ValidationError, match="very_small_sample_minutes"):
        Settings(very_small_sample_minutes=1000, small_sample_minutes=450)


def test_api_client_http200_list_errors_match_dict_classification() -> None:
    list_scenarios = [
        (["Invalid key provided"], ProviderAuthError),
        (["rate_limit exceeded"], ProviderRateLimitError),
        (["Daily request limit reached"], ProviderRateLimitError),
    ]
    for errors_field, expected_exc in list_scenarios:
        def handler(request: httpx.Request, err=errors_field) -> httpx.Response:
            payload = _minimal_player_envelope()
            payload["errors"] = err
            return httpx.Response(200, json=payload)

        client = ApiFootballClient(
            api_key="VALID_TEST_KEY",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(expected_exc):
            client.fetch_players(league_id=140, season=2026)
        client.close()


def test_ingestion_service_empty_search_does_not_rehydrate_materialized_season(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        data_mode="fixture",
        db_path=tmp_path / "no_rehydrate.db",
    )
    cache = CacheRepository(settings.db_path)
    service = IngestionService(settings=settings, cache=cache)

    warm = service.ensure_season_cached(league_id=140, season=2026)
    assert len(warm.records) == 25

    upsert_calls = 0
    original_upsert = cache.upsert_player_season_stats

    def spy_upsert(records):  # type: ignore[no-untyped-def]
        nonlocal upsert_calls
        upsert_calls += 1
        return original_upsert(records)

    monkeypatch.setattr(cache, "upsert_player_season_stats", spy_upsert)

    miss = service.ingest_players(league_id=140, season=2026, search="ZZZZNONEXISTENT999")
    assert miss.is_cached is True
    assert miss.source == "sqlite-cache"
    assert miss.records == []
    assert upsert_calls == 0


def test_ingestion_service_auto_mode_logs_api_football_source_on_live_failure(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = _minimal_player_envelope()
        payload["errors"] = {"season": "Invalid season parameter"}
        return httpx.Response(200, json=payload)

    settings = Settings(
        api_key=SecretStr("AUTO_MODE_KEY"),
        data_mode="auto",
        db_path=tmp_path / "auto_fail_source.db",
    )
    cache = CacheRepository(settings.db_path)
    client = ApiFootballClient(api_key="AUTO_MODE_KEY", transport=httpx.MockTransport(handler))
    service = IngestionService(settings=settings, cache=cache, live_client=client)

    with pytest.raises(ProviderQueryError):
        service.ingest_players(league_id=140, season=2026)
    client.close()

    latest = cache.get_latest_ingestion_run(league_id=140, season=2026)
    assert latest is not None
    assert latest["status"] == "failed"
    assert latest["source"] == "api-football"
