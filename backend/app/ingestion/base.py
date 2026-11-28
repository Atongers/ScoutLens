"""Base protocol and shared utilities for ScoutLens data providers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from app.schemas.provider import ProviderResponse


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601 with trailing 'Z'."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@runtime_checkable
class FootballDataProvider(Protocol):
    """Protocol implemented by both live API-Football and offline fixture providers."""

    def fetch_leagues(
        self,
        league_id: int = 140,
        season: int | None = None,
    ) -> ProviderResponse: ...

    def fetch_players(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> ProviderResponse: ...

    def fetch_player_seasons(
        self,
        player_id: int | None = None,
    ) -> ProviderResponse: ...


__all__ = ["FootballDataProvider", "ProviderResponse", "utc_now_iso"]
