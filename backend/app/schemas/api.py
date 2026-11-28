"""FastAPI REST response contract schemas (shared across M2 and M3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.player import PositionGroup, ReliabilityMetadata, SampleTier
from app.schemas.provider import DataSourceLiteral

ChartType = Literal["pizza", "radar", "trend", "bars"]


class HealthResponse(BaseModel):
    """Health check response."""

    status: Literal["ok"] = "ok"
    mode: Literal["fixture", "live", "auto"]
    cache_ready: bool


class SeasonSummary(BaseModel):
    """Season availability and cache coverage summary."""

    year: int
    label: str
    is_current: bool
    cached_players: int = 0


class CompetitionInfo(BaseModel):
    """Supported competition metadata."""

    league_id: int
    league_name: str
    country: str
    logo: str | None = None
    seasons: list[SeasonSummary] = Field(default_factory=list)


class SeasonsResponse(BaseModel):
    """Seasons listing for a single competition."""

    league_id: int
    league_name: str
    seasons: list[SeasonSummary] = Field(default_factory=list)


class PlayerSearchItem(BaseModel):
    """Single player-team-season search result."""

    player_id: int
    name: str
    age: int | None = None
    nationality: str | None = None
    photo: str | None = None
    team_id: int
    team_name: str
    league_id: int
    season: int
    position_group: PositionGroup
    minutes: int | None = None
    appearances: int | None = None
    sample_tier: SampleTier
    source: DataSourceLiteral


class PlayerSearchResponse(BaseModel):
    """Search response payload."""

    query: str
    total: int
    source: DataSourceLiteral
    is_cached: bool
    results: list[PlayerSearchItem] = Field(default_factory=list)


class PlayerBio(BaseModel):
    """Biographical attributes for player profile header."""

    id: int
    name: str
    firstname: str | None = None
    lastname: str | None = None
    age: int | None = None
    nationality: str | None = None
    height_cm: int | None = None
    weight_kg: int | None = None
    photo: str | None = None
    injured: bool | None = None


class SeasonTeamOption(BaseModel):
    """Selectable (season, team) option for a player."""

    season: int
    team_id: int
    team_name: str
    league_id: int
    position_group: PositionGroup
    minutes: int | None = None


class MetricBreakdown(BaseModel):
    """Single metric row with raw, per-90, and peer-group percentile values."""

    key: str
    label: str
    category: str
    raw_value: float | int | None = None
    per_90: float | None = None
    percentile: float | None = None
    peer_median_per_90: float | None = None
    lower_is_better: bool = False
    unit: str = ""


class ChartDescriptor(BaseModel):
    """Metadata and URL for an available server-rendered chart."""

    chart_type: ChartType
    title: str
    description: str
    url: str


class PlayerProfileResponse(BaseModel):
    """Complete single-player profile payload."""

    player: PlayerBio
    selected_season: int
    selected_team_id: int
    selected_team_name: str
    league_id: int
    league_name: str
    available_seasons: list[SeasonTeamOption] = Field(default_factory=list)
    position_group: PositionGroup
    reliability: ReliabilityMetadata
    metrics: list[MetricBreakdown] = Field(default_factory=list)
    available_charts: list[ChartDescriptor] = Field(default_factory=list)
