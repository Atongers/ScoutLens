"""Offline unit tests for optional [soccerdata] config, literals, and provider scaffold."""

from __future__ import annotations

import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import (
    BACKEND_DIR,
    DEFAULT_FIXTURES_DIR,
    DEFAULT_SOCCERDATA_CACHE_DIR,
    DEFAULT_SOCCERDATA_LEAGUE,
    REPO_ROOT,
    Settings,
    get_settings,
)
from app.ingestion.base import FootballDataProvider
from app.ingestion.exceptions import IngestionError, OptionalDependencyError, ProviderQueryError
from app.ingestion.soccerdata_provider import SoccerDataProvider, format_soccerdata_season
from app.main import create_app
from app.schemas.api import HealthObservability, HealthResponse
from app.schemas.provider import ProviderResponse, RawSnapshot


def test_pyproject_defines_optional_soccerdata_extra_only() -> None:
    pyproject_path = BACKEND_DIR / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    project = data["project"]
    core_deps = [str(dep).lower() for dep in project["dependencies"]]
    assert not any(dep.startswith("soccerdata") for dep in core_deps)

    extras = project["optional-dependencies"]
    assert "soccerdata" in extras
    assert any(str(dep).startswith("soccerdata>=") for dep in extras["soccerdata"])


def test_settings_parses_soccerdata_mode_and_env_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "SCOUTLENS_DATA_MODE",
        "SCOUTLENS_SOCCERDATA_LEAGUE",
        "SCOUTLENS_SOCCERDATA_CACHE_DIR",
        "SCOUTLENS_SOCCERDATA_NO_STORE",
        "SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT",
    ):
        monkeypatch.delenv(key, raising=False)

    defaults = get_settings(use_dotenv=False)
    assert defaults.soccerdata_league == DEFAULT_SOCCERDATA_LEAGUE == "ESP-La Liga"
    assert defaults.soccerdata_cache_dir == DEFAULT_SOCCERDATA_CACHE_DIR
    assert defaults.soccerdata_no_store is False
    assert defaults.soccerdata_enable_understat is True

    monkeypatch.setenv("SCOUTLENS_DATA_MODE", "soccerdata")
    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_LEAGUE", "ESP-La Liga")
    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_CACHE_DIR", "backend/data/custom_sd")
    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_NO_STORE", "true")
    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT", "false")

    configured = get_settings(use_dotenv=False)
    assert configured.data_mode == "soccerdata"
    assert configured.soccerdata_league == "ESP-La Liga"
    assert configured.soccerdata_cache_dir == REPO_ROOT / "backend" / "data" / "custom_sd"
    assert configured.soccerdata_no_store is True
    assert configured.soccerdata_enable_understat is False

    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_LEAGUE", "   ")
    with pytest.raises(ValueError, match="soccerdata_league"):
        get_settings(use_dotenv=False)

    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_LEAGUE", "ESP-La Liga")
    monkeypatch.setenv("SCOUTLENS_SOCCERDATA_NO_STORE", "maybe")
    with pytest.raises(ValueError, match="SCOUTLENS_SOCCERDATA_NO_STORE"):
        get_settings(use_dotenv=False)


def test_provider_and_health_schemas_accept_soccerdata_literals() -> None:
    resp = ProviderResponse(
        payload={"response": []},
        source="soccerdata",
        fetched_at="2026-12-10T00:00:00Z",
    )
    assert resp.source == "soccerdata"

    snapshot = RawSnapshot(
        endpoint="/players",
        params_hash="abc123",
        payload={"response": []},
        source="soccerdata",
        fetched_at="2026-12-10T00:00:00Z",
    )
    assert snapshot.source == "soccerdata"

    health = HealthResponse(
        mode="soccerdata",
        cache_ready=True,
        version="0.4.0",
        observability=HealthObservability(storage_backend="sqlite"),
    )
    assert health.mode == "soccerdata"


def test_soccerdata_provider_protocol_and_lazy_import_missing_dependency() -> None:
    loader_calls = 0

    def _missing_loader() -> object:
        nonlocal loader_calls
        loader_calls += 1
        raise ModuleNotFoundError("No module named 'soccerdata'", name="soccerdata")

    provider = SoccerDataProvider(module_loader=_missing_loader)
    assert isinstance(provider, FootballDataProvider)
    assert loader_calls == 0

    for call in (
        lambda: provider.fetch_leagues(league_id=140),
        lambda: provider.fetch_player_seasons(),
        lambda: provider.fetch_players(league_id=140, season=2025),
    ):
        with pytest.raises(OptionalDependencyError) as exc_info:
            call()
        err = exc_info.value
        assert isinstance(err, IngestionError)
        assert isinstance(err, ImportError)
        assert err.package == "soccerdata"
        assert err.name == "soccerdata"
        assert "backend[soccerdata]" in str(err)


def test_soccerdata_provider_scaffold_with_mocked_module(tmp_path: Path) -> None:
    assert format_soccerdata_season(2025) == "2526"
    assert format_soccerdata_season(2026) == "2627"
    assert format_soccerdata_season(1999) == "9900"

    for bad_season in (1899, "2025", True):
        with pytest.raises(ProviderQueryError):
            format_soccerdata_season(bad_season)  # type: ignore[arg-type]

    settings = Settings(
        data_mode="soccerdata",
        db_path=tmp_path / "sd.db",
        soccerdata_cache_dir=tmp_path / "soccerdata",
    )
    provider = SoccerDataProvider(
        settings=settings,
        module_loader=lambda: SimpleNamespace(__name__="soccerdata"),
    )

    leagues_all = provider.fetch_leagues(league_id=140)
    assert leagues_all.source == "soccerdata"
    assert leagues_all.payload["results"] == 1
    assert [s["year"] for s in leagues_all.payload["response"][0]["seasons"]] == [2025, 2026]
    assert leagues_all.payload["response"][0]["country"]["name"] == "Spain"

    leagues_filtered = provider.fetch_leagues(league_id=140, season=2025)
    assert [s["year"] for s in leagues_filtered.payload["response"][0]["seasons"]] == [2025]

    leagues_unknown = provider.fetch_leagues(league_id=999)
    assert leagues_unknown.payload["results"] == 0
    assert leagues_unknown.payload["response"] == []

    seasons_resp = provider.fetch_player_seasons()
    assert seasons_resp.source == "soccerdata"
    assert seasons_resp.payload["response"] == [2025, 2026]

    with pytest.raises(NotImplementedError, match="#47"):
        provider.fetch_players(league_id=140, season=2025)


def test_fixture_app_startup_unaffected_without_soccerdata(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            data_mode="fixture",
            db_path=tmp_path / "fixture_startup.db",
            fixtures_dir=DEFAULT_FIXTURES_DIR,
        )
    )
    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["mode"] == "fixture"
        assert payload["cache_ready"] is True
