"""Offline FastAPI integration tests using TestClient, tmp_path SQLite, and local fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_FIXTURES_DIR, Settings
from app.ingestion.service import IngestionService
from app.main import create_app
from app.services.scout_service import ScoutService
from app.storage.repository import CacheRepository


def _fixture_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_mode="fixture",
        db_path=tmp_path / "scoutlens_test.db",
        fixtures_dir=DEFAULT_FIXTURES_DIR,
    )


def test_health_competitions_and_seasons(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        health_payload = health.json()
        assert health_payload["status"] == "ok"
        assert health_payload["mode"] == "fixture"
        assert health_payload["cache_ready"] is True
        assert health_payload["version"] == "0.4.0"
        obs = health_payload["observability"]
        assert obs["storage_backend"] == "sqlite"
        assert isinstance(obs["cache_hits"], int)
        assert isinstance(obs["cache_misses"], int)
        assert isinstance(obs["stale_hits"], int)
        assert isinstance(obs["latest_ingestion_at"], str) and obs["latest_ingestion_at"]
        assert set(obs["seasons_freshness"].keys()) == {"2025", "2026"}
        assert all(obs["seasons_freshness"][yr] for yr in ("2025", "2026"))

        comps = client.get("/api/competitions")
        assert comps.status_code == 200
        comp_list = comps.json()
        assert len(comp_list) == 1
        la_liga = comp_list[0]
        assert la_liga["league_id"] == 140
        assert la_liga["league_name"] == "La Liga"
        assert la_liga["country"] == "Spain"
        by_year = {s["year"]: s for s in la_liga["seasons"]}
        assert set(by_year.keys()) == {2025, 2026}
        assert by_year[2025]["is_current"] is False
        assert by_year[2026]["is_current"] is True
        assert by_year[2025]["cached_players"] > 0
        assert by_year[2026]["cached_players"] > 0

        seasons = client.get("/api/seasons", params={"league_id": 140})
        assert seasons.status_code == 200
        assert seasons.json()["league_id"] == 140
        assert len(seasons.json()["seasons"]) == 2

        missing_comp = client.get("/api/seasons", params={"league_id": 99999})
        assert missing_comp.status_code == 404


def test_player_search_short_query_accents_position_and_transfers(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        # <4-char query works offline/cached and preserves both Bryan Gil transfer stints
        gil_resp = client.get(
            "/api/players/search",
            params={"q": "Gil", "league_id": 140, "season": 2026},
        )
        assert gil_resp.status_code == 200
        gil_data = gil_resp.json()
        gil_rows = [r for r in gil_data["results"] if r["player_id"] == 18420]
        assert {r["team_id"] for r in gil_rows} == {547, 536}

        # Accent-insensitive search
        alvarez_resp = client.get(
            "/api/players/search",
            params={"q": "alvarez", "league_id": 140, "season": 2026},
        )
        assert alvarez_resp.status_code == 200
        assert any("Álvarez" in r["name"] for r in alvarez_resp.json()["results"])

        # Position filtering ("Midfielder", "all", and invalid -> 422)
        mid_resp = client.get(
            "/api/players/search",
            params={"q": "", "league_id": 140, "season": 2026, "position": "Midfielder"},
        )
        assert mid_resp.status_code == 200
        assert mid_resp.json()["total"] > 0
        assert all(r["position_group"] == "Midfielder" for r in mid_resp.json()["results"])

        all_resp = client.get(
            "/api/players/search",
            params={"q": "Pedri", "position": "all"},
        )
        assert all_resp.status_code == 200
        assert all_resp.json()["total"] >= 1

        bad_pos = client.get(
            "/api/players/search",
            params={"q": "Pedri", "position": "Wingback"},
        )
        assert bad_pos.status_code == 422


def test_player_profile_transfer_disambiguation_and_available_seasons(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        girona = client.get(
            "/api/players/18420",
            params={"league_id": 140, "season": 2026, "team_id": 547},
        )
        assert girona.status_code == 200
        girona_json = girona.json()
        assert girona_json["selected_season"] == 2026
        assert girona_json["selected_team_id"] == 547
        assert girona_json["selected_team_name"] == "Girona FC"
        assert len(girona_json["available_seasons"]) >= 3

        sevilla = client.get(
            "/api/players/18420",
            params={"league_id": 140, "season": 2026, "team_id": 536},
        )
        assert sevilla.status_code == 200
        sevilla_json = sevilla.json()
        assert sevilla_json["selected_team_id"] == 536
        assert sevilla_json["selected_team_name"] == "Sevilla FC"
        assert sevilla_json["reliability"]["minutes_played"] == 440
        assert sevilla_json["reliability"]["sample_tier"] == "very_small_sample"


def test_player_profile_zero_minutes_and_sparse_null_semantics(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        # Gavi (296667) has 0 minutes in 2026
        gavi_resp = client.get(
            "/api/players/296667",
            params={"league_id": 140, "season": 2026},
        )
        assert gavi_resp.status_code == 200
        gavi = gavi_resp.json()
        assert gavi["reliability"]["sample_tier"] == "zero_minutes"
        assert gavi["reliability"]["minutes_played"] == 0
        assert gavi["reliability"]["small_sample_warning"] is not None
        by_key = {m["key"]: m for m in gavi["metrics"]}
        assert by_key["goals_total"]["raw_value"] == 0
        assert by_key["rating"]["raw_value"] is None
        assert by_key["passes_accuracy"]["raw_value"] is None
        assert all(m["per_90"] is None and m["percentile"] is None for m in gavi["metrics"])

        # Endrick (284400) has 285 mins and passes_accuracy=None in 2026
        endrick_resp = client.get(
            "/api/players/284400",
            params={"league_id": 140, "season": 2026},
        )
        assert endrick_resp.status_code == 200
        endrick = endrick_resp.json()
        assert endrick["reliability"]["sample_tier"] == "very_small_sample"
        e_metrics = {m["key"]: m for m in endrick["metrics"]}
        assert e_metrics["passes_accuracy"]["raw_value"] is None
        assert e_metrics["passes_accuracy"]["percentile"] is None
        assert e_metrics["goals_total"]["per_90"] is not None
        assert e_metrics["goals_total"]["percentile"] is not None


def test_cold_to_warm_cache_hit_behavior(tmp_path: Path) -> None:
    settings = _fixture_settings(tmp_path)
    cache = CacheRepository(settings.db_path)
    cache.initialize()
    try:
        ingestion = IngestionService(settings, cache)
        service = ScoutService(settings, cache, ingestion)

        first = service.search_players(q="Pedri", league_id=140, season=2026)
        assert first.is_cached is False
        assert first.source == "local-fixture"
        assert first.total >= 1

        second = service.search_players(q="Pedri", league_id=140, season=2026)
        assert second.is_cached is True
        assert second.source == "sqlite-cache"
        assert second.total == first.total

        profile = service.get_player_profile(player_id=133609, league_id=140, season=2026)
        assert profile.reliability.is_cached is True
        assert profile.reliability.source == "sqlite-cache"
    finally:
        cache.close()


def test_errors_validation_and_cors_headers(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/players/999999999").status_code == 404
        assert client.get("/api/players/133609", params={"season": 1999}).status_code == 404
        assert (
            client.get(
                "/api/players/133609",
                params={"season": 2026, "team_id": 999999},
            ).status_code
            == 404
        )
        assert client.get("/api/players/133609/charts/invalid").status_code == 422

        for origin in ("http://localhost:5173", "http://127.0.0.1:3000"):
            resp = client.get("/api/health", headers={"Origin": origin})
            assert resp.status_code == 200
            assert resp.headers.get("access-control-allow-origin") == origin


def test_chart_endpoints_return_png_bytes(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        for chart_type in ("pizza", "radar", "trend", "bars"):
            resp = client.get(
                f"/api/players/133609/charts/{chart_type}",
                params={"league_id": 140, "season": 2026},
            )
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "image/png"
            assert resp.content.startswith(b"\x89PNG\r\n\x1a\n")

        # 0-minute player and single-season player also return 200 valid PNGs
        gavi_chart = client.get(
            "/api/players/296667/charts/pizza",
            params={"league_id": 140, "season": 2026},
        )
        assert gavi_chart.status_code == 200
        assert gavi_chart.content.startswith(b"\x89PNG\r\n\x1a\n")

        single_trend = client.get(
            "/api/players/411000/charts/trend",
            params={"league_id": 140, "season": 2026},
        )
        assert single_trend.status_code == 200
        assert single_trend.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_hidden_gem_profile_and_sensitivity_endpoint(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        pedri = client.get(
            "/api/players/133609",
            params={"league_id": 140, "season": 2026},
        )
        assert pedri.status_code == 200
        pedri_json = pedri.json()
        hg = pedri_json["hidden_gem"]
        assert hg["version"] == "v0.1-no-market"
        assert hg["market_value_included"] is False
        assert 0.0 <= hg["score"] <= 100.0
        assert len(hg["components"]) == 3
        assert sum(c["effective_weight"] for c in hg["components"]) == pytest.approx(1.0, abs=1e-4)

        detail = client.get(
            "/api/players/133609/hidden-gem",
            params={"league_id": 140, "season": 2026, "delta": 0.05},
        )
        assert detail.status_code == 200
        detail_json = detail.json()
        assert detail_json["assessment"]["score"] == hg["score"]
        sens = detail_json["sensitivity"]
        assert sens["baseline_score"] == hg["score"]
        assert sens["min_score"] <= sens["baseline_score"] <= sens["max_score"]
        assert len(sens["scenarios"]) == 6

        # 0-minute player (Gavi 296667) yields unavailable score without errors
        gavi_hg = client.get(
            "/api/players/296667/hidden-gem",
            params={"league_id": 140, "season": 2026},
        )
        assert gavi_hg.status_code == 200
        gavi_json = gavi_hg.json()
        assert gavi_json["assessment"]["score"] is None
        assert gavi_json["assessment"]["signal_tier"] == "unavailable"
        assert gavi_json["sensitivity"]["scenarios"] == []

        assert client.get("/api/players/999999999/hidden-gem").status_code == 404
        assert (
            client.get("/api/players/133609/hidden-gem", params={"delta": 0.50}).status_code
            == 422
        )


def test_similarity_and_cluster_endpoints(tmp_path: Path) -> None:
    app = create_app(_fixture_settings(tmp_path))
    with TestClient(app) as client:
        sim_resp = client.get(
            "/api/players/133609/similar",
            params={"league_id": 140, "season": 2026, "top_k": 3, "scaler": "robust"},
        )
        assert sim_resp.status_code == 200
        sim = sim_resp.json()
        assert sim["available"] is True
        assert sim["scaler"] == "robust"
        assert len(sim["matches"]) == 3
        assert all(m["player_id"] != 133609 for m in sim["matches"])

        cluster_resp = client.get(
            "/api/players/133609/cluster",
            params={"league_id": 140, "season": 2026},
        )
        assert cluster_resp.status_code == 200
        cl = cluster_resp.json()
        assert cl["available"] is True
        assert cl["player_archetype"] is not None
        assert cl["validation"]["selected_k"] >= 2
        assert -1.0 <= cl["validation"]["silhouette_score"] <= 1.0

        # 0-minute player (Gavi 296667) returns 200 with available=False
        gavi_sim = client.get("/api/players/296667/similar", params={"season": 2026}).json()
        gavi_cl = client.get("/api/players/296667/cluster", params={"season": 2026}).json()
        assert gavi_sim["available"] is False
        assert gavi_sim["matches"] == []
        assert gavi_cl["available"] is False

        # Tiny Goalkeeper cohort (n=2) returns available=False for clustering cleanly
        oblak_resp = client.get("/api/players/54/cluster", params={"season": 2026})
        assert oblak_resp.status_code == 200
        oblak_cl = oblak_resp.json()
        assert oblak_cl["available"] is False
        assert oblak_cl["unavailable_reason"] is not None

        assert client.get("/api/players/999999999/similar").status_code == 404
        assert client.get("/api/players/133609/similar", params={"top_k": 50}).status_code == 422
        assert client.get("/api/players/133609/cluster", params={"scaler": "minmax"}).status_code == 422
