"""Offline unit tests for optional [soccerdata] config, literals, provider, and FBref/Understat mapping."""

from __future__ import annotations

import json
import sqlite3
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.analytics.percentiles import analyze_player_against_cohort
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
from app.ingestion.exceptions import (
    IngestionError,
    OptionalDependencyError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from app.ingestion.local_fixture import LocalFixtureProvider
from app.ingestion.service import IngestionService
from app.ingestion.soccerdata_mapper import (
    canonical_team_key,
    deterministic_player_id,
    deterministic_team_id,
    map_soccerdata_position,
)
from app.ingestion.soccerdata_provider import SoccerDataProvider, format_soccerdata_season
from app.ingestion.sync_fixtures import main as sync_fixtures_main
from app.main import create_app
from app.schemas.api import HealthObservability, HealthResponse
from app.schemas.provider import ProviderResponse, RawSnapshot
from app.storage.repository import SQLiteCacheRepository
from app.validation.pipeline import validate_and_normalize_response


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

    unknown_league_players = provider.fetch_players(league_id=999, season=2025)
    assert unknown_league_players.source == "soccerdata"
    assert unknown_league_players.payload["results"] == 0
    assert unknown_league_players.payload["response"] == []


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


def _fbref_index(rows: list[tuple[str, str]], season_code: str = "2526") -> pd.MultiIndex:
    tuples = [("ESP-La Liga", season_code, team, player) for team, player in rows]
    return pd.MultiIndex.from_tuples(tuples, names=["league", "season", "team", "player"])


def _build_full_fbref_tables(season_code: str = "2526") -> dict[str, pd.DataFrame]:
    rows = [
        ("Barcelona", "Lamine Yamal"),
        ("Girona", "Bryan Gil"),
        ("Sevilla", "Bryan Gil"),
        ("Barcelona", "Gavi"),
        ("Real Madrid", "Thibaut Courtois"),
    ]
    idx = _fbref_index(rows, season_code=season_code)

    standard = pd.DataFrame(
        [
            ("es ESP", "FW,MF", "17-120", 30, 27, "2,100", 0, 12, 0, 0, 2, 0),
            ("es ESP", "FW", "24-045", 14, 10, 820, 2, 3, 1, 2, 3, 0),
            ("es ESP", "MF", "24-090", 12, 9, 700, 1, 2, 1, 1, 1, 0),
            ("es ESP", "MF", 20, 0, 0, 0, 0, 0, np.nan, np.nan, 0, 0),
            ("be BEL", "GK", "32-200", 28, 28, 2520, 0, 0, 0, 0, 1, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples(
            [
                ("", "Nation"),
                ("", "Pos"),
                ("", "Age"),
                ("Playing Time", "MP"),
                ("Playing Time", "Starts"),
                ("Playing Time", "Min"),
                ("Performance", "Gls"),
                ("Performance", "Ast"),
                ("Performance", "PK"),
                ("Performance", "PKatt"),
                ("Performance", "CrdY"),
                ("Performance", "CrdR"),
            ]
        ),
    )

    shooting = pd.DataFrame(
        [
            (65, 28),
            (20, 9),
            (15, 7),
            (0, 0),
            (0, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("Standard", "Sh"), ("Standard", "SoT")]),
    )

    passing = pd.DataFrame(
        [
            (1100, np.nan, 54),
            (320, 79.5, 18),
            (280, 81.0, 14),
            (np.nan, np.nan, np.nan),
            (720, 86.2, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples(
            [("Total", "Att"), ("Total", "Cmp%"), ("", "KP")]
        ),
    )

    defense = pd.DataFrame(
        [
            (18, 9, 7, 11),
            (12, 5, 6, 8),
            (10, 4, 5, 7),
            (0, 0, 0, 0),
            (1, 0, 2, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples(
            [
                ("Tackles", "Tkl"),
                ("Blocks", "Blocks"),
                ("", "Int"),
                ("Challenges", "Lost"),
            ]
        ),
    )

    possession = pd.DataFrame(
        [
            (95, 58),
            (34, 21),
            (28, 16),
            (0, 0),
            (0, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("Take-Ons", "Att"), ("Take-Ons", "Succ")]),
    )

    misc = pd.DataFrame(
        [
            (0, 15, 42, 1, 0, 8, 4),
            (0, 14, 19, 0, 0, 6, 6),
            (1, 11, 16, 0, 0, 5, 4),
            (0, 0, 0, np.nan, np.nan, 0, 0),
            (0, 1, 3, 0, 0, 12, 2),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples(
            [
                ("Performance", "2CrdY"),
                ("Performance", "Fls"),
                ("Performance", "Fld"),
                ("Performance", "PKwon"),
                ("Performance", "PKcon"),
                ("Aerial Duels", "Won"),
                ("Aerial Duels", "Lost"),
            ]
        ),
    )

    keepers = pd.DataFrame(
        [(22, 81, 2)],
        index=_fbref_index([("Real Madrid", "Thibaut Courtois")], season_code=season_code),
        columns=pd.MultiIndex.from_tuples(
            [("Performance", "GA"), ("Performance", "Saves"), ("Penalty Kicks", "PKsv")]
        ),
    )

    return {
        "standard": standard,
        "shooting": shooting,
        "passing": passing,
        "defense": defense,
        "possession": possession,
        "misc": misc,
        "keepers": keepers,
    }


def _make_fake_soccerdata_module(
    *,
    fbref_tables: dict[str, pd.DataFrame] | None = None,
    fbref_error: Exception | None = None,
    understat_df: pd.DataFrame | None = None,
    understat_error: Exception | None = None,
) -> Any:
    class _FakeFBref:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def read_player_season_stats(self, stat_type: str = "standard") -> pd.DataFrame:
            if fbref_error is not None:
                raise fbref_error
            assert fbref_tables is not None
            return fbref_tables[stat_type]

    class _FakeUnderstat:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def read_player_season_stats(self) -> pd.DataFrame:
            if understat_error is not None:
                raise understat_error
            return understat_df if understat_df is not None else pd.DataFrame()

    ns_attrs: dict[str, Any] = {"__name__": "soccerdata", "FBref": _FakeFBref}
    if understat_df is not None or understat_error is not None:
        ns_attrs["Understat"] = _FakeUnderstat
    return SimpleNamespace(**ns_attrs)


def test_fbref_multiindex_mapping_preserves_zero_vs_none_transfers_and_zero_minutes(
    tmp_path: Path,
) -> None:
    tables = _build_full_fbref_tables("2526")
    fake_sd = _make_fake_soccerdata_module(fbref_tables=tables)
    provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd.db",
            soccerdata_cache_dir=tmp_path / "soccerdata",
            soccerdata_enable_understat=False,
        ),
        module_loader=lambda: fake_sd,
    )

    resp = provider.fetch_players(league_id=140, season=2025)
    assert resp.source == "soccerdata"
    assert resp.endpoint == "/players"
    # 4 unique players (Bryan Gil has 2 club stints grouped under 1 player payload item)
    assert resp.payload["results"] == 4

    validation = validate_and_normalize_response(
        resp.payload,
        source="soccerdata",
        fetched_at=resp.fetched_at,
    )
    assert validation.rejected_count == 0
    assert len(validation.records) == 5

    by_name_team = {(rec.player_name, rec.team_name): rec for rec in validation.records}

    yamal = by_name_team[("Lamine Yamal", "Barcelona")]
    assert yamal.source == "soccerdata"
    assert yamal.position_group == "Attacker"
    assert yamal.age == 17
    assert yamal.nationality == "ESP"
    assert yamal.minutes == 2100
    assert yamal.goals_total == 0  # Observed 0 preserved
    assert yamal.passes_accuracy is None  # NaN stays None (no fillna(0))
    assert yamal.duels_won == 8
    assert yamal.duels_total == 12
    assert yamal.validation_warnings == []

    gil_girona = by_name_team[("Bryan Gil", "Girona")]
    gil_sevilla = by_name_team[("Bryan Gil", "Sevilla")]
    assert gil_girona.player_id == gil_sevilla.player_id
    assert gil_girona.team_id != gil_sevilla.team_id
    assert gil_girona.penalty_scored == 1
    assert gil_girona.penalty_missed == 1

    gavi = by_name_team[("Gavi", "Barcelona")]
    assert gavi.minutes == 0
    assert gavi.sample_tier == "zero_minutes"
    assert gavi.passes_total is None

    courtois = by_name_team[("Thibaut Courtois", "Real Madrid")]
    assert courtois.position_group == "Goalkeeper"
    assert courtois.goals_conceded == 22
    assert courtois.saves == 81
    assert courtois.penalty_saved == 2


def test_deterministic_cross_season_ids_and_accent_insensitive_search(tmp_path: Path) -> None:
    id_accented = deterministic_player_id("Julián Álvarez")
    id_ascii = deterministic_player_id("Julian Alvarez")
    assert id_accented == id_ascii
    assert 1_000_000_000 <= id_accented < 1_900_000_000

    assert canonical_team_key("FC Barcelona") == "barcelona"
    assert canonical_team_key("Atlético de Madrid") == "atletico madrid"
    assert deterministic_team_id("FC Barcelona") == deterministic_team_id("Barcelona")
    assert 2_000_000_000 <= deterministic_team_id("FC Barcelona") < 2_099_000_000

    assert map_soccerdata_position("FW,MF") == "Attacker"
    assert map_soccerdata_position("F M S") == "Attacker"
    assert map_soccerdata_position("S") is None

    def _season_table(season_code: str, player_name: str, team_name: str) -> dict[str, pd.DataFrame]:
        idx = _fbref_index([(team_name, player_name)], season_code=season_code)
        std = pd.DataFrame(
            [("ar ARG", "FW", 25, 20, 18, 1500, 10, 4, 1, 1, 2, 0)],
            index=idx,
            columns=pd.MultiIndex.from_tuples(
                [
                    ("", "Nation"),
                    ("", "Pos"),
                    ("", "Age"),
                    ("Playing Time", "MP"),
                    ("Playing Time", "Starts"),
                    ("Playing Time", "Min"),
                    ("Performance", "Gls"),
                    ("Performance", "Ast"),
                    ("Performance", "PK"),
                    ("Performance", "PKatt"),
                    ("Performance", "CrdY"),
                    ("Performance", "CrdR"),
                ]
            ),
        )
        return {"standard": std}

    p25 = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd25.db",
            soccerdata_enable_understat=False,
        ),
        module_loader=lambda: _make_fake_soccerdata_module(
            fbref_tables=_season_table("2526", "Julián Álvarez", "Atlético de Madrid")
        ),
    )
    p26 = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd26.db",
            soccerdata_enable_understat=False,
        ),
        module_loader=lambda: _make_fake_soccerdata_module(
            fbref_tables=_season_table("2627", "Julian Alvarez", "Atletico Madrid")
        ),
    )

    res25 = p25.fetch_players(league_id=140, season=2025, search="alvarez")
    res26 = p26.fetch_players(league_id=140, season=2026, player_id=id_accented)
    assert res25.payload["results"] == 1
    assert res26.payload["results"] == 1
    item25 = res25.payload["response"][0]
    item26 = res26.payload["response"][0]
    assert item25["player"]["id"] == item26["player"]["id"] == id_accented
    assert item25["statistics"][0]["team"]["id"] == item26["statistics"][0]["team"]["id"]


def test_understat_supplements_missing_fields_without_overwriting_zero(tmp_path: Path) -> None:
    idx_fb = _fbref_index([("FC Barcelona", "Pedri")], season_code="2526")
    fbref_tables = {
        "standard": pd.DataFrame(
            [("es ESP", "MF", 22, 18, 16, 1400, 0, 5, 0, 0, 1, 0)],
            index=idx_fb,
            columns=pd.MultiIndex.from_tuples(
                [
                    ("", "Nation"),
                    ("", "Pos"),
                    ("", "Age"),
                    ("Playing Time", "MP"),
                    ("Playing Time", "Starts"),
                    ("Playing Time", "Min"),
                    ("Performance", "Gls"),
                    ("Performance", "Ast"),
                    ("Performance", "PK"),
                    ("Performance", "PKatt"),
                    ("Performance", "CrdY"),
                    ("Performance", "CrdR"),
                ]
            ),
        ),
        "shooting": pd.DataFrame(
            [(np.nan, np.nan)],
            index=idx_fb,
            columns=pd.MultiIndex.from_tuples([("Standard", "Sh"), ("Standard", "SoT")]),
        ),
    }
    understat_df = pd.DataFrame(
        [("M S", 18, 1400, 5, 6, 24, 31, 1, 0)],
        index=_fbref_index([("Barcelona", "Pedri")], season_code="2526"),
        columns=[
            "position",
            "games",
            "time",
            "goals",
            "assists",
            "shots",
            "key_passes",
            "yellow_cards",
            "red_cards",
        ],
    )

    fake_sd = _make_fake_soccerdata_module(
        fbref_tables=fbref_tables,
        understat_df=understat_df,
    )
    provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_supp.db",
            soccerdata_enable_understat=True,
        ),
        module_loader=lambda: fake_sd,
    )
    resp = provider.fetch_players(league_id=140, season=2025)
    norm = validate_and_normalize_response(
        resp.payload, source="soccerdata", fetched_at=resp.fetched_at
    )
    assert len(norm.records) == 1
    pedri = norm.records[0]
    assert pedri.goals_total == 0  # FBref 0 NOT overwritten by Understat's 5
    assert pedri.shots_total == 24  # Missing FBref shots filled by Understat
    assert pedri.passes_key == 31  # Missing FBref key passes filled by Understat

    # Understat supplement failure still returns valid FBref records
    fake_sd_u_fail = _make_fake_soccerdata_module(
        fbref_tables=fbref_tables,
        understat_error=RuntimeError("understat timeout"),
    )
    provider_u_fail = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_supp2.db",
            soccerdata_enable_understat=True,
        ),
        module_loader=lambda: fake_sd_u_fail,
    )
    resp_u_fail = provider_u_fail.fetch_players(league_id=140, season=2025)
    assert resp_u_fail.payload["results"] == 1


def test_understat_fallback_and_scraper_error_translation(tmp_path: Path) -> None:
    understat_df = pd.DataFrame(
        [("F", 10, 900, 4, 2, 21, 11, 2, 0)],
        index=_fbref_index([("Real Madrid", "Vinicius Junior")], season_code="2526"),
        columns=[
            "position",
            "games",
            "time",
            "goals",
            "assists",
            "shots",
            "key_passes",
            "yellow_cards",
            "red_cards",
        ],
    )

    fallback_sd = _make_fake_soccerdata_module(
        fbref_error=RuntimeError("HTTP 403 Forbidden: Cloudflare challenge"),
        understat_df=understat_df,
    )
    fallback_provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_fb.db",
            soccerdata_enable_understat=True,
        ),
        module_loader=lambda: fallback_sd,
    )
    resp = fallback_provider.fetch_players(league_id=140, season=2025)
    norm = validate_and_normalize_response(
        resp.payload, source="soccerdata", fetched_at=resp.fetched_at
    )
    assert len(norm.records) == 1
    assert norm.records[0].goals_total == 4
    assert norm.records[0].position_group == "Attacker"

    blocked_sd = _make_fake_soccerdata_module(
        fbref_error=RuntimeError("429 Too Many Requests: rate limit exceeded"),
    )
    blocked_provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_rl.db",
            soccerdata_enable_understat=False,
        ),
        module_loader=lambda: blocked_sd,
    )
    with pytest.raises(ProviderRateLimitError) as rl_exc:
        blocked_provider.fetch_players(league_id=140, season=2025)
    assert rl_exc.value.source == "soccerdata"

    transport_sd = _make_fake_soccerdata_module(
        fbref_error=OSError("connection reset by peer"),
    )
    transport_provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_tr.db",
            soccerdata_enable_understat=False,
        ),
        module_loader=lambda: transport_sd,
    )
    with pytest.raises(ProviderTransportError) as tr_exc:
        transport_provider.fetch_players(league_id=140, season=2025)
    assert tr_exc.value.source == "soccerdata"


def test_sqlite_migrates_legacy_raw_snapshots_check_constraint_for_soccerdata(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_v040.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE raw_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint TEXT NOT NULL,
                params_hash TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('api-football', 'local-fixture')),
                fetched_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                UNIQUE (endpoint, params_hash)
            );
            INSERT INTO raw_snapshots (endpoint, params_hash, params_json, payload_json, source, fetched_at)
            VALUES ('/players', 'legacy-hash', '{"league":140,"season":2025}', '{"response":[]}', 'local-fixture', '2026-12-01T00:00:00Z');
            """
        )
        conn.commit()
    finally:
        conn.close()

    repo = SQLiteCacheRepository(db_path)
    assert repo.is_ready() is True

    # Existing snapshot row survived migration cleanly.
    legacy = repo.get_raw_snapshot("/players", "legacy-hash")
    assert legacy is not None
    assert legacy.source == "local-fixture"

    # Saving soccerdata snapshots now succeeds without CHECK constraint errors.
    repo.save_raw_snapshot(
        endpoint="/players",
        params_hash="sd-hash",
        payload={"response": []},
        source="soccerdata",
        fetched_at="2026-12-10T00:00:00Z",
        params={"league": 140, "season": 2026},
    )
    migrated = repo.get_raw_snapshot("/players", "sd-hash")
    assert migrated is not None
    assert migrated.source == "soccerdata"

    # Calling initialize() again must remain a safe no-op.
    repo.initialize()
    assert repo.get_raw_snapshot("/players", "sd-hash") is not None


def test_ingestion_service_soccerdata_cache_hit_ttl_and_stale_fallback(
    tmp_path: Path,
) -> None:
    now_holder = {"now": datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)}
    fetch_calls: list[int] = []
    should_fail = {"blocked": False}

    class _CountingSoccerDataProvider(SoccerDataProvider):
        def fetch_players(
            self,
            league_id: int,
            season: int,
            search: str | None = None,
            player_id: int | None = None,
        ) -> ProviderResponse:
            fetch_calls.append(season)
            if should_fail["blocked"]:
                raise ProviderRateLimitError(
                    "HTTP 403 Forbidden: Cloudflare block",
                    source="soccerdata",
                    endpoint="/players",
                )
            tables = _build_full_fbref_tables(format_soccerdata_season(season))
            self._module_loader = lambda: _make_fake_soccerdata_module(fbref_tables=tables)
            resp = super().fetch_players(league_id, season, search=search, player_id=player_id)
            resp.fetched_at = now_holder["now"].strftime("%Y-%m-%dT%H:%M:%SZ")
            return resp

    settings = Settings(
        data_mode="soccerdata",
        db_path=tmp_path / "sd_lifecycle.db",
        default_seasons=(2025, 2026),
        soccerdata_cache_dir=tmp_path / "soccerdata",
        soccerdata_enable_understat=False,
        cache_ttl_active_season_seconds=3600,
        cache_ttl_completed_season_seconds=86400,
    )
    repo = SQLiteCacheRepository(settings.db_path)
    provider = _CountingSoccerDataProvider(settings=settings)
    service = IngestionService(
        settings=settings,
        cache=repo,
        soccerdata_provider=provider,
        clock=lambda: now_holder["now"],
    )

    # 1. Cold miss on active season scrapes full league cohort once and returns filtered Yamal.
    res1 = service.ingest_players(league_id=140, season=2026, search="Yamal")
    assert res1.is_cached is False
    assert res1.is_stale is False
    assert res1.source == "soccerdata"
    assert [rec.player_name for rec in res1.records] == ["Lamine Yamal"]
    assert fetch_calls == [2026]
    assert service.get_cache_metrics() == {"cache_hits": 0, "cache_misses": 1, "stale_hits": 0}
    run1 = repo.get_latest_ingestion_run(140, 2026)
    assert run1 is not None
    assert run1["source"] == "soccerdata"
    assert run1["status"] == "success"

    # 2. Subsequent filtered search within TTL hits SQLite cache without re-scraping.
    now_holder["now"] += timedelta(seconds=1800)
    res2 = service.ingest_players(league_id=140, season=2026, search="Gil")
    assert res2.is_cached is True
    assert res2.is_stale is False
    assert res2.source == "sqlite-cache"
    assert {rec.team_name for rec in res2.records} == {"Girona", "Sevilla"}
    assert fetch_calls == [2026]
    assert service.get_cache_metrics() == {"cache_hits": 1, "cache_misses": 1, "stale_hits": 0}

    # 3. Completed season cached once remains fresh past active-season TTL (1800+3000 < 86400).
    res_prev = service.ingest_players(league_id=140, season=2025)
    assert res_prev.source == "soccerdata"
    assert len(res_prev.records) == 5
    assert fetch_calls == [2026, 2025]

    now_holder["now"] += timedelta(seconds=3000)
    res_prev_cached = service.ingest_players(league_id=140, season=2025, search="Courtois")
    assert res_prev_cached.is_cached is True
    assert res_prev_cached.is_stale is False
    assert [rec.player_name for rec in res_prev_cached.records] == ["Thibaut Courtois"]

    # 4. Active season (2026) expired (4800s >= 3600s); blocked refresh serves stale cache cleanly.
    should_fail["blocked"] = True
    res_stale = service.ingest_players(league_id=140, season=2026)
    assert res_stale.is_cached is True
    assert res_stale.is_stale is True
    assert res_stale.fallback_used is True
    assert res_stale.cache_status == "stale"
    assert res_stale.source == "sqlite-cache"
    assert len(res_stale.records) == 5
    assert any(w.startswith("stale_cache_fallback:") for w in res_stale.warnings)
    assert fetch_calls == [2026, 2025, 2026]
    assert service.get_cache_metrics()["stale_hits"] == 1
    run_stale = repo.get_latest_ingestion_run(140, 2026)
    assert run_stale is not None
    assert run_stale["status"] == "fallback"


def test_fastapi_soccerdata_mode_lazy_startup_health_search_profile_and_missing_extra(
    tmp_path: Path,
) -> None:
    def _missing_loader() -> Any:
        raise ModuleNotFoundError("No module named 'soccerdata'", name="soccerdata")

    missing_settings = Settings(
        data_mode="soccerdata",
        db_path=tmp_path / "sd_missing_api.db",
        soccerdata_cache_dir=tmp_path / "sd_cache_missing",
    )
    app_missing = create_app(missing_settings)
    with TestClient(app_missing) as client:
        # Startup succeeds lazily without calling soccerdata; cold miss yields 503 with install hint.
        health = client.get("/api/health")
        assert health.status_code == 200
        health_json = health.json()
        assert health_json["mode"] == "soccerdata"
        assert health_json["cache_ready"] is True
        assert health_json["observability"] == {
            "storage_backend": "sqlite",
            "cache_hits": 0,
            "cache_misses": 0,
            "stale_hits": 0,
            "latest_ingestion_at": None,
            "seasons_freshness": {"2025": None, "2026": None},
        }

        app_missing.state.ingestion.soccerdata_provider = SoccerDataProvider(
            settings=missing_settings,
            module_loader=_missing_loader,
        )
        search_err = client.get("/api/players/search", params={"q": "Yamal", "season": 2025})
        assert search_err.status_code == 503
        assert "soccerdata" in search_err.json()["detail"].lower()

    scrape_calls: list[int] = []

    class _MockedApiSoccerDataProvider(SoccerDataProvider):
        def fetch_leagues(self, league_id: int = 140, season: int | None = None) -> ProviderResponse:
            self._module_loader = lambda: SimpleNamespace(__name__="soccerdata")
            return super().fetch_leagues(league_id=league_id, season=season)

        def fetch_players(
            self,
            league_id: int,
            season: int,
            search: str | None = None,
            player_id: int | None = None,
        ) -> ProviderResponse:
            scrape_calls.append(season)
            tables = _build_full_fbref_tables(format_soccerdata_season(season))
            self._module_loader = lambda: _make_fake_soccerdata_module(fbref_tables=tables)
            return super().fetch_players(league_id, season, search=search, player_id=player_id)

    api_settings = Settings(
        data_mode="soccerdata",
        db_path=tmp_path / "sd_live_api.db",
        default_seasons=(2025, 2026),
        soccerdata_cache_dir=tmp_path / "sd_cache_live",
        soccerdata_enable_understat=False,
    )
    app_ok = create_app(api_settings)
    with TestClient(app_ok) as client:
        assert scrape_calls == []
        app_ok.state.ingestion.soccerdata_provider = _MockedApiSoccerDataProvider(
            settings=api_settings
        )

        # First search scrapes season 2025 once and caches cohort.
        resp1 = client.get(
            "/api/players/search",
            params={"q": "Yamal", "league_id": 140, "season": 2025},
        )
        assert resp1.status_code == 200
        body1 = resp1.json()
        assert body1["total"] == 1
        assert body1["source"] == "soccerdata"
        yamal_id = body1["results"][0]["player_id"]
        assert yamal_id == deterministic_player_id("Lamine Yamal")
        assert scrape_calls == [2025]

        # Repeat search on same season hits SQLite cache with zero re-scrape.
        resp2 = client.get(
            "/api/players/search",
            params={"q": "Gil", "league_id": 140, "season": 2025},
        )
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["is_cached"] is True
        assert body2["source"] == "sqlite-cache"
        assert body2["total"] == 2
        assert scrape_calls == [2025]

        # Player profile loads missing 2026 cohort lazily and serves 2025 from cache.
        profile = client.get(
            f"/api/players/{yamal_id}",
            params={"league_id": 140, "season": 2025},
        )
        assert profile.status_code == 200
        profile_json = profile.json()
        assert profile_json["reliability"]["is_cached"] is True
        assert profile_json["reliability"]["source"] == "sqlite-cache"
        assert {opt["season"] for opt in profile_json["available_seasons"]} == {2025, 2026}
        assert scrape_calls == [2025, 2026]

        comps = client.get("/api/competitions")
        assert comps.status_code == 200
        assert comps.json()[0]["league_id"] == 140

        health_after = client.get("/api/health")
        assert health_after.status_code == 200
        health_text = health_after.text
        assert str(tmp_path) not in health_text
        health_payload = json.loads(health_text)
        obs = health_payload["observability"]
        assert obs["cache_hits"] >= 1
        assert obs["cache_misses"] >= 1
        assert isinstance(obs["latest_ingestion_at"], str) and obs["latest_ingestion_at"]
        assert obs["seasons_freshness"]["2025"] is not None
        assert obs["seasons_freshness"]["2026"] is not None


def _build_sync_mock_provider(tmp_path: Path) -> SoccerDataProvider:
    class _SyncMockProvider(SoccerDataProvider):
        def fetch_leagues(
            self, league_id: int = 140, season: int | None = None
        ) -> ProviderResponse:
            self._module_loader = lambda: SimpleNamespace(__name__="soccerdata")
            return super().fetch_leagues(league_id=league_id, season=season)

        def fetch_player_seasons(self, player_id: int | None = None) -> ProviderResponse:
            self._module_loader = lambda: SimpleNamespace(__name__="soccerdata")
            return super().fetch_player_seasons(player_id=player_id)

        def fetch_players(
            self,
            league_id: int,
            season: int,
            search: str | None = None,
            player_id: int | None = None,
        ) -> ProviderResponse:
            tables = _build_full_fbref_tables(format_soccerdata_season(season))
            self._module_loader = lambda: _make_fake_soccerdata_module(fbref_tables=tables)
            return super().fetch_players(league_id, season, search=search, player_id=player_id)

    return _SyncMockProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sync_mock.db",
            soccerdata_cache_dir=tmp_path / "sd_cache",
            soccerdata_enable_understat=False,
        )
    )


def test_sync_fixtures_dry_run_validates_without_writing_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "dry_run_out"
    provider = _build_sync_mock_provider(tmp_path)

    exit_code = sync_fixtures_main(
        ["--league", "140", "--seasons", "2025", "2026", "--output", str(out_dir), "--dry-run"],
        provider=provider,
    )
    assert exit_code == 0
    assert not out_dir.exists()

    summary = json.loads(capsys.readouterr().out)
    assert summary["dry_run"] is True
    assert summary["files_written"] == []
    assert summary["records_by_season"] == {"2025": 5, "2026": 5}


def test_sync_fixtures_writes_valid_json_loadable_by_local_fixture_provider_and_api(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "exported_fixtures"
    provider = _build_sync_mock_provider(tmp_path)

    exit_code = sync_fixtures_main(
        ["--league", "140", "--seasons", "2025", "2026", "--output", str(out_dir)],
        provider=provider,
    )
    assert exit_code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["dry_run"] is False
    assert len(report["files_written"]) == 4

    leagues_json = json.loads((out_dir / "leagues_140.json").read_text(encoding="utf-8"))
    assert leagues_json["parameters"] == {"id": "140"}
    assert (out_dir / "players_seasons.json").is_file()
    assert (out_dir / "players_140_2025.json").is_file()
    assert (out_dir / "players_140_2026.json").is_file()

    # Load directly with LocalFixtureProvider and verify FastAPI fixture mode boots cleanly.
    local_provider = LocalFixtureProvider(out_dir)
    loaded_2025 = local_provider.fetch_players(league_id=140, season=2025)
    assert loaded_2025.payload["results"] == 4

    app = create_app(
        Settings(
            data_mode="fixture",
            db_path=tmp_path / "exported_app.db",
            fixtures_dir=out_dir,
        )
    )
    with TestClient(app) as client:
        comps = client.get("/api/competitions")
        assert comps.status_code == 200
        assert comps.json()[0]["league_id"] == 140

        gil_search = client.get("/api/players/search", params={"q": "Gil", "season": 2025})
        assert gil_search.status_code == 200
        assert gil_search.json()["total"] == 2

        yamal_id = deterministic_player_id("Lamine Yamal")
        profile = client.get(f"/api/players/{yamal_id}", params={"league_id": 140, "season": 2025})
        assert profile.status_code == 200
        stats_map = {m["key"]: m["raw_value"] for m in profile.json()["metrics"]}
        assert stats_map["goals_total"] == 0
        assert stats_map["passes_accuracy"] is None


def test_sync_fixtures_blocks_write_on_inconsistent_or_duplicate_payload(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "blocked_out"

    class _BadConsistencyProvider(SoccerDataProvider):
        def fetch_leagues(
            self, league_id: int = 140, season: int | None = None
        ) -> ProviderResponse:
            self._module_loader = lambda: SimpleNamespace(__name__="soccerdata")
            return super().fetch_leagues(league_id=league_id, season=season)

        def fetch_player_seasons(self, player_id: int | None = None) -> ProviderResponse:
            self._module_loader = lambda: SimpleNamespace(__name__="soccerdata")
            return super().fetch_player_seasons(player_id=player_id)

        def fetch_players(
            self,
            league_id: int,
            season: int,
            search: str | None = None,
            player_id: int | None = None,
        ) -> ProviderResponse:
            tables = _build_full_fbref_tables(format_soccerdata_season(season))
            # Corrupt shots_on > shots_total to violate domain consistency invariant.
            tables["shooting"].iloc[0] = (5, 25)
            self._module_loader = lambda: _make_fake_soccerdata_module(fbref_tables=tables)
            return super().fetch_players(league_id, season, search=search, player_id=player_id)

    bad_provider = _BadConsistencyProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "bad_sync.db",
            soccerdata_enable_understat=False,
        )
    )
    exit_code = sync_fixtures_main(
        ["--league", "140", "--seasons", "2025", "--output", str(out_dir)],
        provider=bad_provider,
    )
    assert exit_code == 2
    assert "inconsistent_shots" in capsys.readouterr().err
    assert not out_dir.exists()


def test_sync_fixtures_missing_optional_dependency_exits_cleanly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "missing_dep_out"
    missing_provider = SoccerDataProvider(
        settings=Settings(data_mode="soccerdata", db_path=tmp_path / "missing_sync.db"),
        module_loader=lambda: (_ for _ in ()).throw(
            ModuleNotFoundError("No module named 'soccerdata'", name="soccerdata")
        ),
    )
    exit_code = sync_fixtures_main(
        ["--league", "140", "--seasons", "2025", "--output", str(out_dir)],
        provider=missing_provider,
    )
    assert exit_code == 1
    assert "backend[soccerdata]" in capsys.readouterr().err
    assert not out_dir.exists()


def test_sqlite_migrates_legacy_player_season_stats_expected_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_stats_v040.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE player_season_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_id INTEGER NOT NULL,
                team_id INTEGER NOT NULL,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                player_name TEXT NOT NULL,
                firstname TEXT,
                lastname TEXT,
                age INTEGER,
                birth_date TEXT,
                birth_place TEXT,
                birth_country TEXT,
                nationality TEXT,
                height_cm INTEGER,
                weight_kg INTEGER,
                injured INTEGER,
                photo TEXT,
                team_name TEXT NOT NULL,
                team_logo TEXT,
                league_name TEXT NOT NULL,
                league_country TEXT,
                league_logo TEXT,
                position_raw TEXT,
                position_group TEXT NOT NULL,
                appearances INTEGER,
                lineups INTEGER,
                minutes INTEGER,
                jersey_number INTEGER,
                rating REAL,
                captain INTEGER,
                sub_in INTEGER,
                sub_out INTEGER,
                sub_bench INTEGER,
                shots_total INTEGER,
                shots_on INTEGER,
                goals_total INTEGER,
                goals_conceded INTEGER,
                assists INTEGER,
                saves INTEGER,
                passes_total INTEGER,
                passes_key INTEGER,
                passes_accuracy REAL,
                tackles_total INTEGER,
                tackles_blocks INTEGER,
                tackles_interceptions INTEGER,
                duels_total INTEGER,
                duels_won INTEGER,
                dribbles_attempts INTEGER,
                dribbles_success INTEGER,
                dribbles_past INTEGER,
                fouls_drawn INTEGER,
                fouls_committed INTEGER,
                cards_yellow INTEGER,
                cards_yellowred INTEGER,
                cards_red INTEGER,
                penalty_won INTEGER,
                penalty_committed INTEGER,
                penalty_scored INTEGER,
                penalty_missed INTEGER,
                penalty_saved INTEGER,
                source TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                completeness_ratio REAL NOT NULL,
                missing_fields_json TEXT NOT NULL,
                validation_warnings_json TEXT NOT NULL,
                sample_tier TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                UNIQUE (player_id, team_id, league_id, season)
            );
            INSERT INTO player_season_stats (
                player_id, team_id, league_id, season,
                player_name, team_name, league_name,
                position_group, appearances, lineups, minutes, goals_total,
                source, fetched_at, completeness_ratio, missing_fields_json, validation_warnings_json, sample_tier
            ) VALUES (
                154, 529, 140, 2025,
                'Legacy Player', 'FC Barcelona', 'La Liga',
                'Attacker', 10, 8, 720, 4,
                'local-fixture', '2026-12-01T00:00:00Z', 0.9, '[]', '[]', 'small_sample'
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    repo = SQLiteCacheRepository(db_path)
    legacy_rows = repo.get_player_records(player_id=154, league_id=140, season=2025)
    assert len(legacy_rows) == 1
    assert legacy_rows[0].xg is None
    assert legacy_rows[0].npxg is None
    assert legacy_rows[0].xa is None

    # Upsert with explicit 0.0 and non-null expected stats preserves 0.0 vs None cleanly.
    upgraded = legacy_rows[0].model_copy(update={"xg": 0.0, "npxg": 0.0, "xa": 2.4})
    assert repo.upsert_player_season_stats([upgraded]) == 1
    fetched = repo.get_player_records(player_id=154, league_id=140, season=2025)[0]
    assert fetched.xg == 0.0
    assert fetched.npxg == 0.0
    assert fetched.xa == pytest.approx(2.4)

    # Repeated initialize() must remain idempotent.
    repo.initialize()
    assert repo.get_player_records(player_id=154, league_id=140, season=2025)[0].xa == pytest.approx(
        2.4
    )


def test_soccerdata_expected_metrics_fbref_understat_and_per90_percentiles(
    tmp_path: Path,
) -> None:
    idx = _fbref_index(
        [
            ("Barcelona", "Lamine Yamal"),
            ("Real Madrid", "Kylian Mbappe"),
            ("Atletico Madrid", "Julian Alvarez"),
            ("Girona", "Bryan Gil"),
        ],
        season_code="2526",
    )
    fbref_tables = {
        "standard": pd.DataFrame(
            [
                ("es ESP", "FW", 17, 10, 10, 900, 1, 4, 0, 0, 1, 0, 0.0, 0.0, 4.5),
                ("fr FRA", "FW", 26, 20, 20, 1800, 12, 3, 2, 2, 1, 0, 10.0, 8.5, np.nan),
                ("ar ARG", "FW", 25, 10, 10, 900, 3, 2, 0, 0, 1, 0, 3.0, 3.0, np.nan),
                ("es ESP", "FW", 24, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.5, 0.5, 0.2),
            ],
            index=idx,
            columns=pd.MultiIndex.from_tuples(
                [
                    ("", "Nation"),
                    ("", "Pos"),
                    ("", "Age"),
                    ("Playing Time", "MP"),
                    ("Playing Time", "Starts"),
                    ("Playing Time", "Min"),
                    ("Performance", "Gls"),
                    ("Performance", "Ast"),
                    ("Performance", "PK"),
                    ("Performance", "PKatt"),
                    ("Performance", "CrdY"),
                    ("Performance", "CrdR"),
                    ("Expected", "xG"),
                    ("Expected", "npxG"),
                    ("Expected", "xAG"),
                ]
            ),
        )
    }
    understat_df = pd.DataFrame(
        [
            ("F", 10, 900, 1, 4, 20, 18, 1, 0, 5.5, 5.5, 6.0),
            ("F", 20, 1800, 12, 3, 70, 22, 1, 0, 11.0, 9.0, 4.0),
        ],
        index=_fbref_index(
            [("FC Barcelona", "Lamine Yamal"), ("Real Madrid", "Kylian Mbappe")],
            season_code="2526",
        ),
        columns=[
            "position",
            "games",
            "time",
            "goals",
            "assists",
            "shots",
            "key_passes",
            "yellow_cards",
            "red_cards",
            "xg",
            "npxg",
            "xa",
        ],
    )

    provider = SoccerDataProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "sd_xg.db",
            soccerdata_enable_understat=True,
        ),
        module_loader=lambda: _make_fake_soccerdata_module(
            fbref_tables=fbref_tables,
            understat_df=understat_df,
        ),
    )
    resp = provider.fetch_players(league_id=140, season=2025)
    validation = validate_and_normalize_response(
        resp.payload, source="soccerdata", fetched_at=resp.fetched_at
    )
    assert validation.rejected_count == 0
    assert len(validation.records) == 4

    repo = SQLiteCacheRepository(tmp_path / "sd_xg_persist.db")
    assert repo.upsert_player_season_stats(validation.records) == 4
    cohort = repo.get_peer_group(league_id=140, season=2025, position_group="Attacker")
    by_name = {rec.player_name: rec for rec in cohort}

    yamal = by_name["Lamine Yamal"]
    mbappe = by_name["Kylian Mbappe"]
    alvarez = by_name["Julian Alvarez"]
    gil_zero = by_name["Bryan Gil"]

    # FBref 0.0 NOT overwritten by Understat's 5.5; missing FBref xAG filled by Understat for Mbappe only.
    assert yamal.xg == 0.0
    assert yamal.npxg == 0.0
    assert yamal.xa == pytest.approx(4.5)
    assert mbappe.xa == pytest.approx(4.0)
    assert alvarez.xa is None

    # Clean-room per-90 and mid-rank percentiles across active Attacker peers (excludes zero-minute Gil and None xa Alvarez).
    yamal_analytics = analyze_player_against_cohort(yamal, cohort)
    yamal_metrics = {m.breakdown.key: m.breakdown for m in yamal_analytics.metrics}
    assert yamal_metrics["xg"].raw_value == 0.0
    assert yamal_metrics["xg"].per_90 == 0.0
    assert yamal_metrics["xg"].percentile == pytest.approx(16.67)
    assert yamal_metrics["xa"].raw_value == pytest.approx(4.5)
    assert yamal_metrics["xa"].per_90 == pytest.approx(0.45)
    # 2 valid peers with xa (Mbappe 0.20/90, Yamal 0.45/90): Yamal is rank 2/2 -> (1 + 0.5) / 2 * 100 = 75.0
    assert yamal_metrics["xa"].percentile == pytest.approx(75.0)

    gil_analytics = analyze_player_against_cohort(gil_zero, cohort)
    gil_metrics = {m.breakdown.key: m.breakdown for m in gil_analytics.metrics}
    assert gil_metrics["xg"].per_90 is None
    assert gil_metrics["xg"].percentile is None

    # Validate npxg > xg warning and negative xg nullification cleanly without completeness regression.
    inconsistent_payload = {
        "response": [
            {
                "player": {"id": 999001, "name": "Edge Case"},
                "statistics": [
                    {
                        "team": {"id": 529, "name": "FC Barcelona"},
                        "league": {"id": 140, "season": 2025, "name": "La Liga"},
                        "games": {"appearences": 5, "lineups": 5, "minutes": 450, "position": "Attacker"},
                        "expected": {"xg": 1.0, "npxg": 1.8, "xa": -0.3},
                    }
                ],
            }
        ]
    }
    edge = validate_and_normalize_response(
        inconsistent_payload,
        source="soccerdata",
        fetched_at="2026-12-10T00:00:00Z",
    )
    edge_rec = edge.records[0]
    assert "inconsistent_expected:npxg>xg" in edge_rec.validation_warnings
    assert "negative_value:xa" in edge_rec.validation_warnings
    assert edge_rec.xa is None

    # Fixture/API-Football records keep expected metrics as None without penalizing completeness_ratio.
    local_fixture_rec = LocalFixtureProvider(DEFAULT_FIXTURES_DIR).fetch_players(140, 2025)
    fixture_norm = validate_and_normalize_response(
        local_fixture_rec.payload,
        source="local-fixture",
        fetched_at=local_fixture_rec.fetched_at,
    )
    assert all(rec.xg is None and rec.npxg is None and rec.xa is None for rec in fixture_norm.records)
    assert all(
        set(rec.missing_fields).isdisjoint({"xg", "npxg", "xa"})
        for rec in fixture_norm.records
    )
