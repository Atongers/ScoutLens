"""Offline unit tests for optional [soccerdata] config, literals, provider, and FBref/Understat mapping."""

from __future__ import annotations

import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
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
from app.ingestion.exceptions import (
    IngestionError,
    OptionalDependencyError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from app.ingestion.soccerdata_mapper import (
    canonical_team_key,
    deterministic_player_id,
    deterministic_team_id,
    map_soccerdata_position,
)
from app.ingestion.soccerdata_provider import SoccerDataProvider, format_soccerdata_season
from app.main import create_app
from app.schemas.api import HealthObservability, HealthResponse
from app.schemas.provider import ProviderResponse, RawSnapshot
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
