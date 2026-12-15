"""Normalized player-season and reliability metadata schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.provider import DataSourceLiteral

PositionGroup = Literal["Attacker", "Midfielder", "Defender", "Goalkeeper", "Unknown"]
SampleTier = Literal["zero_minutes", "very_small_sample", "small_sample", "sufficient"]


class NormalizedPlayerSeason(BaseModel):
    """Canonical normalized record at the (player_id, team_id, league_id, season) grain.

    Observed numeric zeros (0 / 0.0) are preserved distinctly from missing values (None).
    """

    # Grain
    player_id: int
    team_id: int
    league_id: int
    season: int

    # Bio
    player_name: str
    firstname: str | None = None
    lastname: str | None = None
    age: int | None = None
    birth_date: str | None = None
    birth_place: str | None = None
    birth_country: str | None = None
    nationality: str | None = None
    height_cm: int | None = None
    weight_kg: int | None = None
    injured: bool | None = None
    photo: str | None = None

    # Team & league
    team_name: str
    team_logo: str | None = None
    league_name: str
    league_country: str | None = None
    league_logo: str | None = None

    # Games & role
    position_raw: str | None = None
    position_group: PositionGroup = "Unknown"
    appearances: int | None = None
    lineups: int | None = None
    minutes: int | None = None
    jersey_number: int | None = None
    rating: float | None = None
    captain: bool | None = None

    # Substitutes
    sub_in: int | None = None
    sub_out: int | None = None
    sub_bench: int | None = None

    # Attacking & goals
    shots_total: int | None = None
    shots_on: int | None = None
    goals_total: int | None = None
    goals_conceded: int | None = None
    assists: int | None = None
    saves: int | None = None

    # Passing
    passes_total: int | None = None
    passes_key: int | None = None
    passes_accuracy: float | None = None

    # Defending & duels
    tackles_total: int | None = None
    tackles_blocks: int | None = None
    tackles_interceptions: int | None = None
    duels_total: int | None = None
    duels_won: int | None = None

    # Dribbling, discipline & penalties
    dribbles_attempts: int | None = None
    dribbles_success: int | None = None
    dribbles_past: int | None = None
    fouls_drawn: int | None = None
    fouls_committed: int | None = None
    cards_yellow: int | None = None
    cards_yellowred: int | None = None
    cards_red: int | None = None
    penalty_won: int | None = None
    penalty_committed: int | None = None
    penalty_scored: int | None = None
    penalty_missed: int | None = None
    penalty_saved: int | None = None

    # Expected metrics (optional, populated by soccerdata)
    xg: float | None = None
    npxg: float | None = None
    xa: float | None = None

    # Provenance & validation
    source: DataSourceLiteral
    fetched_at: str
    completeness_ratio: float
    missing_fields: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    sample_tier: SampleTier


class ReliabilityMetadata(BaseModel):
    """Data provenance, completeness, and sample-size reliability metadata."""

    fetched_at: str
    source: DataSourceLiteral
    is_cached: bool
    is_stale: bool = False
    completeness_ratio: float
    missing_fields: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    minutes_played: int | None
    sample_tier: SampleTier
    small_sample_warning: str | None = None
    peer_group_size: int = 0
