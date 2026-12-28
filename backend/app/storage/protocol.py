"""Storage repository protocol defining backend-agnostic cache persistence contracts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.schemas.player import NormalizedPlayerSeason
from app.schemas.provider import RawSnapshot


@runtime_checkable
class CacheRepositoryProtocol(Protocol):
    """Persistence contract implemented by SQLite and PostgreSQL cache repositories."""

    @property
    def backend_name(self) -> str:
        """Return canonical backend identifier ('sqlite' or 'postgresql')."""
        ...

    def initialize(self) -> None:
        """Create required schema tables and indexes idempotently."""
        ...

    def init_db(self) -> None:
        """Alias for initialize()."""
        ...

    def close(self) -> None:
        """Release any open database connections or pools."""
        ...

    def is_ready(self) -> bool:
        """Return True when all required cache tables exist."""
        ...

    def get_raw_snapshot(
        self,
        endpoint: str,
        params_hash: str,
        source: str | None = None,
    ) -> RawSnapshot | None:
        """Fetch a cached raw API snapshot by (endpoint, params_hash) and optional source."""
        ...

    def save_raw_snapshot(
        self,
        endpoint: str,
        params_hash: str,
        payload: dict[str, Any],
        source: str,
        fetched_at: str,
        params: dict[str, Any] | None = None,
    ) -> None:
        """Insert or update a raw JSON snapshot keyed by (endpoint, params_hash, source)."""
        ...

    def upsert_player_season_stats(self, records: list[NormalizedPlayerSeason]) -> int:
        """Upsert normalized player-season records at (player_id, team_id, league_id, season, source) grain."""
        ...

    def replace_season_source_stats(
        self,
        league_id: int,
        season: int,
        source: str,
        records: list[NormalizedPlayerSeason],
    ) -> int:
        """Atomically replace all rows for (league_id, season, source) to prune stale entries."""
        ...

    def query_players(
        self,
        league_id: int,
        season: int | None = None,
        search: str | None = None,
        position_group: str | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Query cached player-season records with optional season, search, position, and source filters."""
        ...

    def get_player_records(
        self,
        player_id: int,
        league_id: int = 140,
        season: int | None = None,
        team_id: int | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Fetch all cached records for a specific player across seasons/teams and optional source."""
        ...

    def get_peer_group(
        self,
        league_id: int,
        season: int,
        position_group: str,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Return all cached records in a (league_id, season, position_group) cohort."""
        ...

    def get_season_player_counts(
        self,
        league_id: int = 140,
        source: str | None = None,
    ) -> dict[int, int]:
        """Return distinct player counts per season for a league and optional source."""
        ...

    def has_cached_season(
        self,
        league_id: int,
        season: int,
        source: str | None = None,
    ) -> bool:
        """Return True if at least one player record exists for (league_id, season) and optional source."""
        ...

    def record_ingestion_run(
        self,
        *,
        run_id: str,
        league_id: int,
        season: int,
        source: str,
        status: str,
        records_fetched: int = 0,
        records_upserted: int = 0,
        warnings_count: int = 0,
        error_message: str | None = None,
        started_at: str,
        finished_at: str | None = None,
    ) -> None:
        """Insert or update an ingestion run audit log entry."""
        ...

    def get_latest_ingestion_run(
        self,
        league_id: int,
        season: int,
    ) -> dict[str, Any] | None:
        """Return the most recent ingestion_runs row for (league_id, season)."""
        ...
