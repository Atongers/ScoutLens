"""FastAPI REST response contract schemas (shared across M2 and M3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.config import DataMode
from app.schemas.player import PositionGroup, ReliabilityMetadata, SampleTier
from app.schemas.provider import DataSourceLiteral

ChartType = Literal["pizza", "radar", "trend", "bars"]
HiddenGemSignalTier = Literal["strong_signal", "watch_list", "neutral", "unavailable"]
HiddenGemConfidence = Literal["high", "medium", "low", "unavailable"]
ScalerKind = Literal["standard", "robust"]


class HealthObservability(BaseModel):
    """Non-sensitive operational observability metadata reported by /api/health."""

    storage_backend: str
    cache_hits: int = 0
    cache_misses: int = 0
    stale_hits: int = 0
    latest_ingestion_at: str | None = None
    seasons_freshness: dict[str, str | None] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Health check response."""

    status: Literal["ok"] = "ok"
    mode: DataMode
    cache_ready: bool
    version: str
    observability: HealthObservability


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


class HiddenGemComponent(BaseModel):
    """Single transparent component contributing to Hidden Gem Score v0.1."""

    key: Literal["performance", "efficiency", "development"]
    label: str
    score: float | None = None
    base_weight: float
    effective_weight: float
    available: bool
    summary: str


class HiddenGemSensitivityScenario(BaseModel):
    """Score output under one +/- weight perturbation scenario."""

    name: str
    weights: dict[str, float] = Field(default_factory=dict)
    score: float
    delta_from_baseline: float
    signal_tier: HiddenGemSignalTier


class HiddenGemSensitivity(BaseModel):
    """Weight sensitivity check summary for Hidden Gem Score v0.1."""

    perturbation_delta: float = 0.05
    baseline_score: float | None = None
    min_score: float | None = None
    max_score: float | None = None
    max_abs_delta: float | None = None
    tier_stable: bool = True
    scenarios: list[HiddenGemSensitivityScenario] = Field(default_factory=list)


class HiddenGemAssessment(BaseModel):
    """Rule-based, explainable Hidden Gem Score v0.1 breakdown."""

    version: str
    score: float | None = None
    signal_tier: HiddenGemSignalTier
    signal_label: str
    confidence: HiddenGemConfidence
    market_value_included: bool = False
    position_group: PositionGroup
    data_coverage: float
    sample_tier: SampleTier
    components: list[HiddenGemComponent] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str


class HiddenGemDetailResponse(BaseModel):
    """Dedicated endpoint response combining assessment and weight sensitivity analysis."""

    player_id: int
    player_name: str
    selected_season: int
    selected_team_id: int
    selected_team_name: str
    league_id: int
    league_name: str
    reliability: ReliabilityMetadata
    assessment: HiddenGemAssessment
    sensitivity: HiddenGemSensitivity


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
    hidden_gem: HiddenGemAssessment
    metrics: list[MetricBreakdown] = Field(default_factory=list)
    available_charts: list[ChartDescriptor] = Field(default_factory=list)


class SimilarPlayerItem(BaseModel):
    """Single peer returned by Cosine/KNN player similarity."""

    player_id: int
    player_name: str
    team_id: int
    team_name: str
    age: int | None = None
    season: int
    position_group: PositionGroup
    minutes: int | None = None
    sample_tier: SampleTier
    similarity_score: float
    cosine_similarity: float
    shared_traits: list[str] = Field(default_factory=list)
    key_differences: list[str] = Field(default_factory=list)


class SimilarPlayersResponse(BaseModel):
    """Response contract for GET /api/players/{player_id}/similar."""

    player_id: int
    player_name: str
    selected_season: int
    selected_team_id: int
    selected_team_name: str
    league_id: int
    league_name: str
    position_group: PositionGroup
    available: bool
    method: Literal["cosine_knn"] = "cosine_knn"
    scaler: ScalerKind = "standard"
    cohort_size: int
    feature_count: int
    feature_coverage: float
    matches: list[SimilarPlayerItem] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    unavailable_reason: str | None = None


class ClusterArchetype(BaseModel):
    """Summary of one K-Means playing-style cluster."""

    cluster_id: int
    label: str
    size: int
    top_traits: list[str] = Field(default_factory=list)
    member_player_ids: list[int] = Field(default_factory=list)


class ClusterValidationSummary(BaseModel):
    """Internal cluster quality metrics across candidate k values."""

    selected_k: int
    silhouette_score: float | None = None
    davies_bouldin_score: float | None = None
    candidate_scores: dict[int, float] = Field(default_factory=dict)


class PlayerClusterResponse(BaseModel):
    """Response contract for GET /api/players/{player_id}/cluster."""

    player_id: int
    player_name: str
    selected_season: int
    selected_team_id: int
    selected_team_name: str
    league_id: int
    league_name: str
    position_group: PositionGroup
    available: bool
    method: Literal["kmeans"] = "kmeans"
    scaler: ScalerKind = "standard"
    cohort_size: int
    player_cluster_id: int | None = None
    player_archetype: str | None = None
    player_pca_coords: tuple[float, float] | None = None
    validation: ClusterValidationSummary | None = None
    clusters: list[ClusterArchetype] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    unavailable_reason: str | None = None
