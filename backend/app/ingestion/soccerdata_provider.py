"""Optional soccerdata ingestion provider implementing FootballDataProvider."""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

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
from app.ingestion.exceptions import (
    IngestionError,
    OptionalDependencyError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from app.ingestion.soccerdata_mapper import (
    FBREF_STAT_TYPES,
    build_players_envelope,
    extract_fbref_stints,
    extract_understat_stints,
    merge_fbref_and_understat_stints,
)

logger = logging.getLogger(__name__)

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


_RATE_LIMIT_MARKERS: tuple[str, ...] = (
    "429",
    "rate limit",
    "too many requests",
    "cloudflare",
    "403",
    "forbidden",
    "blocked",
    "captcha",
    "just a moment",
)


def _translate_scraper_error(exc: Exception, *, endpoint: str) -> IngestionError:
    """Translate upstream scraper/HTTP failures into ScoutLens ingestion exceptions."""
    if isinstance(exc, IngestionError):
        return exc
    status_code = getattr(getattr(exc, "response", None), "status_code", None)
    lower_msg = str(exc).lower()
    if status_code in (403, 429) or any(marker in lower_msg for marker in _RATE_LIMIT_MARKERS):
        return ProviderRateLimitError(
            f"soccerdata upstream rate-limited or blocked: {exc}",
            source="soccerdata",
            endpoint=endpoint,
        )
    return ProviderTransportError(
        f"soccerdata upstream request failed: {exc}",
        source="soccerdata",
        endpoint=endpoint,
    )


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

    def _build_scraper(self, scraper_cls: Any, *, season_code: str) -> Any:
        """Instantiate a soccerdata scraper class with cache_dir and optional no_store."""
        kwargs: dict[str, Any] = {
            "leagues": self.league,
            "seasons": season_code,
            "data_dir": self.cache_dir,
            "no_store": self.no_store,
        }
        try:
            return scraper_cls(**kwargs)
        except TypeError:
            kwargs.pop("no_store", None)
            return scraper_cls(**kwargs)

    def _fetch_fbref_tables(
        self,
        sd_module: Any,
        *,
        season_code: str,
        endpoint: str,
    ) -> dict[str, pd.DataFrame | None]:
        fbref_cls = getattr(sd_module, "FBref", None)
        if fbref_cls is None:
            raise ProviderTransportError(
                "soccerdata module does not expose FBref scraper",
                source="soccerdata",
                endpoint=endpoint,
            )
        fbref = self._build_scraper(fbref_cls, season_code=season_code)
        tables: dict[str, pd.DataFrame | None] = {}
        tables["standard"] = fbref.read_player_season_stats(stat_type="standard")
        for stat_type in FBREF_STAT_TYPES:
            if stat_type == "standard":
                continue
            try:
                tables[stat_type] = fbref.read_player_season_stats(stat_type=stat_type)
            except Exception as exc:
                logger.warning(
                    "FBref secondary table '%s' unavailable for season %s (%s); continuing with partial tables.",
                    stat_type,
                    season_code,
                    type(exc).__name__,
                )
                tables[stat_type] = None
        return tables

    def _fetch_understat_table(
        self,
        sd_module: Any,
        *,
        season_code: str,
        endpoint: str,
    ) -> pd.DataFrame | None:
        understat_cls = getattr(sd_module, "Understat", None)
        if understat_cls is None:
            raise ProviderTransportError(
                "soccerdata module does not expose Understat scraper",
                source="soccerdata",
                endpoint=endpoint,
            )
        understat = self._build_scraper(understat_cls, season_code=season_code)
        return understat.read_player_season_stats()

    def fetch_players(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Fetch and normalize La Liga player season stats from FBref with Understat support."""
        endpoint = "/players"
        sd_module = self._require_soccerdata(endpoint=endpoint)
        season_code = format_soccerdata_season(season)

        params: dict[str, Any] = {"league": league_id, "season": season}
        if search and search.strip():
            params["search"] = search.strip()
        if player_id is not None:
            params["id"] = player_id

        if league_id != self.default_league_id:
            empty_payload: dict[str, Any] = {
                "get": "players",
                "parameters": params,
                "errors": [],
                "results": 0,
                "paging": {"current": 1, "total": 1},
                "response": [],
            }
            return ProviderResponse(
                payload=empty_payload,
                source="soccerdata",
                fetched_at=utc_now_iso(),
                endpoint=endpoint,
                params=params,
            )

        understat_enabled = self.enable_understat and hasattr(sd_module, "Understat")
        fbref_stints: dict[tuple[int, int], dict[str, Any]] = {}
        understat_stints: dict[tuple[int, int], dict[str, Any]] = {}

        try:
            fbref_tables = self._fetch_fbref_tables(
                sd_module,
                season_code=season_code,
                endpoint=endpoint,
            )
            fbref_stints = extract_fbref_stints(fbref_tables)
        except Exception as fbref_exc:
            if not understat_enabled:
                raise _translate_scraper_error(fbref_exc, endpoint=endpoint) from fbref_exc
            logger.warning(
                "FBref fetch failed for season %s (%s); falling back to Understat.",
                season_code,
                type(fbref_exc).__name__,
            )
            try:
                understat_df = self._fetch_understat_table(
                    sd_module,
                    season_code=season_code,
                    endpoint=endpoint,
                )
                understat_stints = extract_understat_stints(understat_df)
            except Exception as understat_exc:
                raise _translate_scraper_error(fbref_exc, endpoint=endpoint) from understat_exc
        else:
            if understat_enabled:
                try:
                    understat_df = self._fetch_understat_table(
                        sd_module,
                        season_code=season_code,
                        endpoint=endpoint,
                    )
                    understat_stints = extract_understat_stints(understat_df)
                except Exception as exc:
                    logger.warning(
                        "Understat supplement skipped for season %s (%s); serving FBref records.",
                        season_code,
                        type(exc).__name__,
                    )

        merged_stints = merge_fbref_and_understat_stints(fbref_stints, understat_stints)
        payload = build_players_envelope(
            merged_stints,
            league_id=league_id,
            league_name=self.default_league_name,
            league_country=_infer_country_name(self.league),
            season=season,
            params=params,
            search=search,
            player_id=player_id,
        )
        return ProviderResponse(
            payload=payload,
            source="soccerdata",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
        )
