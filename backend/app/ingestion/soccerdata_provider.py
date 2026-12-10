"""Optional soccerdata ingestion provider scaffold implementing FootballDataProvider."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.config import (
    DEFAULT_LEAGUE_ID,
    DEFAULT_LEAGUE_NAME,
    DEFAULT_SEASONS,
    DEFAULT_SOCCERDATA_CACHE_DIR,
    DEFAULT_SOCCERDATA_ENABLE_UNDERSTAT,
    DEFAULT_SOCCERDATA_LEAGUE,
    DEFAULT_SOCCERDATA_NO_STORE,
    Settings,
)
from app.ingestion.base import ProviderResponse, utc_now_iso
from app.ingestion.exceptions import OptionalDependencyError, ProviderQueryError

_COUNTRY_BY_PREFIX: dict[str, str] = {
    "ENG": "England",
    "ESP": "Spain",
    "FRA": "France",
    "GER": "Germany",
    "ITA": "Italy",
}

_INSTALL_HINT = (
    "Optional dependency 'soccerdata' is not installed. "
    'Install the [soccerdata] extra with `pip install -e "backend[soccerdata]"` '
    '(or `pip install -e ".[soccerdata]"` from `backend/`) to enable '
    "SCOUTLENS_DATA_MODE=soccerdata."
)


def format_soccerdata_season(season: int) -> str:
    """Convert an integer start year (e.g. 2025) to soccerdata code ('2526')."""
    if isinstance(season, bool) or not isinstance(season, int) or season < 1900:
        raise ProviderQueryError(
            f"Invalid soccerdata season: {season!r}; expected integer year >= 1900",
            source="soccerdata",
        )
    return f"{season % 100:02d}{(season + 1) % 100:02d}"


def _infer_country_name(league_key: str) -> str:
    prefix = league_key.split("-", 1)[0].strip().upper()
    return _COUNTRY_BY_PREFIX.get(prefix, "Unknown")


class SoccerDataProvider:
    """FootballDataProvider scaffold backed lazily by the optional `soccerdata` extra."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        league: str | None = None,
        seasons: tuple[int, ...] | None = None,
        cache_dir: Path | None = None,
        no_store: bool | None = None,
        enable_understat: bool | None = None,
        default_league_id: int | None = None,
        default_league_name: str | None = None,
        module_loader: Callable[[], Any] | None = None,
    ) -> None:
        self.league = (
            league.strip()
            if league is not None
            else (settings.soccerdata_league if settings is not None else DEFAULT_SOCCERDATA_LEAGUE)
        )
        if not self.league:
            raise ProviderQueryError(
                "soccerdata_league must not be empty",
                source="soccerdata",
            )
        self.seasons: tuple[int, ...] = (
            seasons
            if seasons is not None
            else (settings.default_seasons if settings is not None else DEFAULT_SEASONS)
        )
        self.cache_dir: Path = (
            cache_dir
            if cache_dir is not None
            else (
                settings.soccerdata_cache_dir
                if settings is not None
                else DEFAULT_SOCCERDATA_CACHE_DIR
            )
        )
        self.no_store: bool = (
            no_store
            if no_store is not None
            else (
                settings.soccerdata_no_store
                if settings is not None
                else DEFAULT_SOCCERDATA_NO_STORE
            )
        )
        self.enable_understat: bool = (
            enable_understat
            if enable_understat is not None
            else (
                settings.soccerdata_enable_understat
                if settings is not None
                else DEFAULT_SOCCERDATA_ENABLE_UNDERSTAT
            )
        )
        self.default_league_id: int = (
            default_league_id
            if default_league_id is not None
            else (settings.default_league_id if settings is not None else DEFAULT_LEAGUE_ID)
        )
        self.default_league_name: str = (
            default_league_name
            if default_league_name is not None
            else (settings.default_league_name if settings is not None else DEFAULT_LEAGUE_NAME)
        )
        self._module_loader: Callable[[], Any] = (
            module_loader
            if module_loader is not None
            else lambda: importlib.import_module("soccerdata")
        )

    def _require_soccerdata(self, *, endpoint: str) -> Any:
        """Load the optional `soccerdata` package lazily or raise an actionable error."""
        try:
            return self._module_loader()
        except ImportError as exc:
            raise OptionalDependencyError(
                _INSTALL_HINT,
                package="soccerdata",
                source="soccerdata",
                endpoint=endpoint,
            ) from exc

    def fetch_leagues(
        self,
        league_id: int = 140,
        season: int | None = None,
    ) -> ProviderResponse:
        """Return API-Football-compatible competition metadata for configured soccerdata scope."""
        endpoint = "/leagues"
        self._require_soccerdata(endpoint=endpoint)

        params: dict[str, Any] = {"id": league_id}
        if season is not None:
            params["season"] = season

        if league_id != self.default_league_id:
            payload: dict[str, Any] = {
                "get": "leagues",
                "parameters": params,
                "errors": [],
                "results": 0,
                "paging": {"current": 1, "total": 1},
                "response": [],
            }
            return ProviderResponse(
                payload=payload,
                source="soccerdata",
                fetched_at=utc_now_iso(),
                endpoint=endpoint,
                params=params,
            )

        target_seasons = sorted(self.seasons) if self.seasons else []
        latest_season = max(target_seasons) if target_seasons else None
        if season is not None:
            target_seasons = [yr for yr in target_seasons if yr == season]

        season_entries = [
            {
                "year": yr,
                "start": f"{yr}-08-01",
                "end": f"{yr + 1}-06-30",
                "current": yr == latest_season,
            }
            for yr in target_seasons
        ]
        country_name = _infer_country_name(self.league)
        league_entry = {
            "league": {
                "id": self.default_league_id,
                "name": self.default_league_name,
                "type": "League",
                "logo": None,
            },
            "country": {
                "name": country_name,
                "code": self.league.split("-", 1)[0].strip().upper()[:2] or None,
                "flag": None,
            },
            "seasons": season_entries,
        }
        payload = {
            "get": "leagues",
            "parameters": params,
            "errors": [],
            "results": 1,
            "paging": {"current": 1, "total": 1},
            "response": [league_entry],
        }
        return ProviderResponse(
            payload=payload,
            source="soccerdata",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )

    def fetch_player_seasons(
        self,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Return configured seasons available for soccerdata ingestion."""
        endpoint = "/players/seasons"
        self._require_soccerdata(endpoint=endpoint)

        params: dict[str, Any] = {"player": player_id} if player_id is not None else {}
        seasons_list = sorted(self.seasons)
        payload: dict[str, Any] = {
            "get": "players/seasons",
            "parameters": params,
            "errors": [],
            "results": len(seasons_list),
            "paging": {"current": 1, "total": 1},
            "response": seasons_list,
        }
        return ProviderResponse(
            payload=payload,
            source="soccerdata",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )

    def fetch_players(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Validate query and optional dependency; full FBref/Understat mapping arrives in #47."""
        endpoint = "/players"
        self._require_soccerdata(endpoint=endpoint)
        format_soccerdata_season(season)
        raise NotImplementedError(
            "SoccerDataProvider.fetch_players FBref/Understat mapping is tracked in issue #47."
        )
