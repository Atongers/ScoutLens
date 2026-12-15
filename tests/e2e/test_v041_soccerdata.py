"""Offline E2E suite verifying soccerdata mode, CLI fixture sync, charts, and docs."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.exceptions import ProviderRateLimitError
from app.ingestion.service import IngestionService
from app.ingestion.soccerdata_mapper import deterministic_player_id
from app.ingestion.soccerdata_provider import SoccerDataProvider, format_soccerdata_season
from app.ingestion.sync_fixtures import main as sync_fixtures_main
from app.main import create_app
from app.schemas.provider import ProviderResponse
from app.services.scout_service import ScoutService
from tests.e2e.helpers import VALID_CHART_TYPES, assert_no_secrets_leaked, assert_valid_png

pytestmark = [pytest.mark.tier1, pytest.mark.api, pytest.mark.offline]

_MARKDOWN_LINK_RE = re.compile(r"(?<!\!)\[[^\]]+\]\(([^)]+)\)")


def _synthetic_fbref_tables(season_code: str) -> dict[str, pd.DataFrame]:
    rows = [
        ("Barcelona", "Lamine Yamal"),
        ("Real Madrid", "Kylian Mbappe"),
        ("Atletico Madrid", "Julian Alvarez"),
        ("Athletic Club", "Inaki Williams"),
        ("Girona", "Bryan Gil"),
        ("Sevilla", "Bryan Gil"),
        ("Barcelona", "Gavi"),
        ("Real Madrid", "Thibaut Courtois"),
    ]
    idx = pd.MultiIndex.from_tuples(
        [("ESP-La Liga", season_code, team, player) for team, player in rows],
        names=["league", "season", "team", "player"],
    )
    standard = pd.DataFrame(
        [
            ("es ESP", "FW", "17-120", 30, 27, 2100, 0, 12, 0, 0, 2, 0),
            ("fr FRA", "FW", "26-010", 29, 28, 2400, 18, 4, 3, 4, 2, 0),
            ("ar ARG", "FW", "25-050", 28, 25, 2150, 14, 5, 2, 2, 3, 0),
            ("gh GHA", "FW", "30-100", 27, 24, 1980, 9, 6, 0, 0, 2, 0),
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
            (92, 46),
            (74, 34),
            (58, 24),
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
            (890, 82.4, 39),
            (820, 80.1, 41),
            (760, 77.3, 35),
            (320, 79.5, 18),
            (280, 81.0, 14),
            (np.nan, np.nan, np.nan),
            (720, 86.2, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("Total", "Att"), ("Total", "Cmp%"), ("", "KP")]),
    )
    defense = pd.DataFrame(
        [
            (18, 9, 7, 11),
            (6, 2, 3, 5),
            (22, 10, 9, 10),
            (19, 8, 8, 9),
            (12, 5, 6, 8),
            (10, 4, 5, 7),
            (0, 0, 0, 0),
            (1, 0, 2, 0),
        ],
        index=idx,
        columns=pd.MultiIndex.from_tuples(
            [("Tackles", "Tkl"), ("Blocks", "Blocks"), ("", "Int"), ("Challenges", "Lost")]
        ),
    )
    possession = pd.DataFrame(
        [(95, 58), (88, 51), (52, 30), (64, 38), (34, 21), (28, 16), (0, 0), (0, 0)],
        index=idx,
        columns=pd.MultiIndex.from_tuples([("Take-Ons", "Att"), ("Take-Ons", "Succ")]),
    )
    misc = pd.DataFrame(
        [
            (0, 15, 42, 1, 0, 8, 4),
            (0, 12, 35, 2, 0, 10, 6),
            (0, 19, 28, 1, 0, 14, 9),
            (0, 16, 24, 0, 0, 11, 7),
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
        index=pd.MultiIndex.from_tuples(
            [("ESP-La Liga", season_code, "Real Madrid", "Thibaut Courtois")],
            names=["league", "season", "team", "player"],
        ),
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


def _make_fake_module(tables_by_season: dict[str, dict[str, pd.DataFrame]]) -> Any:
    class _FakeFBref:
        def __init__(self, *, seasons: str, **_kwargs: Any) -> None:
            self.season_code = seasons

        def read_player_season_stats(self, stat_type: str = "standard") -> pd.DataFrame:
            return tables_by_season[self.season_code][stat_type]

    return SimpleNamespace(__name__="soccerdata", FBref=_FakeFBref)


def test_v041_soccerdata_end_to_end_cache_stale_fallback_and_charts(tmp_path: Path) -> None:
    """Exercise search, profile, all 4 PNG charts, TTL expiry, and stale fallback offline."""
    now_holder = {"now": datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)}
    should_block = {"active": False}
    scrape_calls: list[int] = []

    tables_by_season = {
        "2526": _synthetic_fbref_tables("2526"),
        "2627": _synthetic_fbref_tables("2627"),
    }

    class _ControlledSoccerDataProvider(SoccerDataProvider):
        def fetch_leagues(
            self, league_id: int = 140, season: int | None = None
        ) -> ProviderResponse:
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
            if should_block["active"]:
                raise ProviderRateLimitError(
                    "HTTP 403 Forbidden: Cloudflare challenge",
                    source="soccerdata",
                    endpoint="/players",
                )
            self._module_loader = lambda: _make_fake_module(tables_by_season)
            resp = super().fetch_players(league_id, season, search=search, player_id=player_id)
            resp.fetched_at = now_holder["now"].strftime("%Y-%m-%dT%H:%M:%SZ")
            return resp

    settings = Settings(
        data_mode="soccerdata",
        db_path=tmp_path / "e2e_sd.db",
        default_seasons=(2025, 2026),
        soccerdata_cache_dir=tmp_path / "sd_cache",
        soccerdata_enable_understat=False,
        cache_ttl_active_season_seconds=3600,
        cache_ttl_completed_season_seconds=86400,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert scrape_calls == []
        cache = app.state.cache
        provider = _ControlledSoccerDataProvider(settings=settings)
        ingestion = IngestionService(
            settings=settings,
            cache=cache,
            soccerdata_provider=provider,
            clock=lambda: now_holder["now"],
        )
        app.state.ingestion = ingestion
        app.state.scout_service = ScoutService(settings=settings, cache=cache, ingestion=ingestion)

        search_resp = client.get(
            "/api/players/search",
            params={"q": "Yamal", "league_id": 140, "season": 2026},
        )
        assert search_resp.status_code == 200
        yamal_id = search_resp.json()["results"][0]["player_id"]
        assert yamal_id == deterministic_player_id("Lamine Yamal")
        assert scrape_calls == [2026]

        profile_resp = client.get(
            f"/api/players/{yamal_id}",
            params={"league_id": 140, "season": 2026},
        )
        assert profile_resp.status_code == 200
        profile_json = profile_resp.json()
        assert profile_json["reliability"]["is_cached"] is True
        assert scrape_calls == [2026, 2025]

        # Render all 4 mplsoccer PNG charts cleanly from cached soccerdata cohort.
        for chart_type in VALID_CHART_TYPES:
            chart_resp = client.get(
                f"/api/players/{yamal_id}/charts/{chart_type}",
                params={"league_id": 140, "season": 2026},
            )
            assert chart_resp.status_code == 200, f"Chart {chart_type} failed"
            assert chart_resp.headers["content-type"].startswith("image/png")
            assert_valid_png(chart_resp.content)

        # Advance clock past active-season TTL and block FBref -> stale cache serves cleanly.
        now_holder["now"] += timedelta(seconds=7200)
        should_block["active"] = True
        stale_profile = client.get(
            f"/api/players/{yamal_id}",
            params={"league_id": 140, "season": 2026},
        )
        assert stale_profile.status_code == 200
        reliability = stale_profile.json()["reliability"]
        assert reliability["is_cached"] is True
        assert reliability["is_stale"] is True
        assert "stale_cache_fallback:ProviderRateLimitError" in reliability["validation_warnings"]

        health = client.get("/api/health")
        assert health.status_code == 200
        assert_no_secrets_leaked(health.text)
        assert str(tmp_path) not in health.text
        obs = health.json()["observability"]
        assert obs["stale_hits"] >= 1


def test_v041_cli_fixture_sync_roundtrip_serves_offline_api(tmp_path: Path) -> None:
    """Export fixtures via sync CLI to tmp_path and serve full offline API from them."""
    tables_by_season = {
        "2526": _synthetic_fbref_tables("2526"),
        "2627": _synthetic_fbref_tables("2627"),
    }

    class _CliMockProvider(SoccerDataProvider):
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
            format_soccerdata_season(season)
            self._module_loader = lambda: _make_fake_module(tables_by_season)
            return super().fetch_players(league_id, season, search=search, player_id=player_id)

    synced_dir = tmp_path / "synced_fixtures"
    cli_provider = _CliMockProvider(
        settings=Settings(
            data_mode="soccerdata",
            db_path=tmp_path / "cli_dummy.db",
            soccerdata_enable_understat=False,
        )
    )
    exit_code = sync_fixtures_main(
        ["--league", "140", "--seasons", "2025", "2026", "--output", str(synced_dir)],
        provider=cli_provider,
    )
    assert exit_code == 0

    offline_app = create_app(
        Settings(
            data_mode="fixture",
            db_path=tmp_path / "offline_synced.db",
            fixtures_dir=synced_dir,
        )
    )
    with TestClient(offline_app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["mode"] == "fixture"

        mbappe_resp = client.get("/api/players/search", params={"q": "Mbappe", "season": 2026})
        assert mbappe_resp.status_code == 200
        assert mbappe_resp.json()["total"] == 1
        mbappe_id = mbappe_resp.json()["results"][0]["player_id"]

        pizza = client.get(
            f"/api/players/{mbappe_id}/charts/pizza",
            params={"league_id": 140, "season": 2026},
        )
        assert pizza.status_code == 200
        assert_valid_png(pizza.content)


@pytest.mark.repo
def test_v041_soccerdata_docs_exist_secret_free_and_links_resolve(repo_root: Path) -> None:
    """Verify soccerdata mode, caveats, and fixture sync docs are accurate and link-clean."""
    required_docs = (
        repo_root / "docs" / "data-source.md",
        repo_root / "docs" / "deployment.md",
        repo_root / "README.md",
    )
    combined = []
    for doc_path in required_docs:
        assert doc_path.is_file(), f"Missing doc: {doc_path}"
        content = doc_path.read_text(encoding="utf-8")
        assert_no_secrets_leaked(content)
        combined.append(content)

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

    all_text = "\n".join(combined)
    for required_term in (
        "[soccerdata]",
        "SCOUTLENS_DATA_MODE=soccerdata",
        "SCOUTLENS_SOCCERDATA_LEAGUE",
        "app.ingestion.sync_fixtures",
        "Cloudflare",
    ):
        assert required_term in all_text, f"Documentation missing {required_term!r}"
