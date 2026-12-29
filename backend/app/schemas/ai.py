"""Pydantic v2 schemas for Phase 6 AI scouting reports and provenance."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.player import PositionGroup, ReliabilityMetadata

AiGenerationMode = Literal["llm", "template", "unavailable"]
AiVerificationStatus = Literal["verified", "fallback_template", "skipped_zero_minutes"]
AiCitationSourceSection = Literal[
    "metrics",
    "hidden_gem",
    "similarity",
    "cluster",
    "reliability",
    "bio",
]


def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    return cleaned


class AiCitation(BaseModel):
    """Verified backend metric or fact entry referenced by AI claim citation keys."""

    key: str
    label: str
    category: str
    source_section: AiCitationSourceSection
    raw_value: float | int | str | None = None
    per_90: float | None = None
    percentile: float | None = None
    unit: str = ""

    @field_validator("key", "label")
    @classmethod
    def _validate_required_text(cls, value: str, info: object) -> str:
        field_name = getattr(info, "field_name", "field")
        return _require_non_blank(value, field_name)


class AiClaim(BaseModel):
    """Single grounded statement referencing top-level verified citation keys."""

    text: str
    citations: list[str] = Field(default_factory=list)

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        return _require_non_blank(value, "text")

    @field_validator("citations")
    @classmethod
    def _validate_citations(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            cleaned.append(_require_non_blank(item, "citations item"))
        return cleaned


class AiScoutingSections(BaseModel):
    """Structured scouting report sections generated from verified player data."""

    executive_summary: list[AiClaim] = Field(default_factory=list)
    strengths: list[AiClaim] = Field(default_factory=list)
    risks: list[AiClaim] = Field(default_factory=list)
    role_fit: list[AiClaim] = Field(default_factory=list)


class AiProvenance(BaseModel):
    """Audit and cache provenance metadata for an AI scouting report."""

    provider: str
    model: str
    prompt_version: str
    context_hash: str
    generation_mode: AiGenerationMode
    verification_status: AiVerificationStatus
    fallback_reason: str | None = None
    is_cached: bool = False
    generated_at: str


class AiSummaryRequest(BaseModel):
    """Request body for POST /api/players/{player_id}/ai-summary."""

    model_config = ConfigDict(extra="forbid")

    force_refresh: bool = False


class AiScoutingReportResponse(BaseModel):
    """Complete on-demand AI scouting report response with citations and reliability."""

    player_id: int
    player_name: str
    selected_season: int
    selected_team_id: int
    selected_team_name: str
    league_id: int
    league_name: str
    position_group: PositionGroup
    available: bool
    unavailable_reason: str | None = None
    sections: AiScoutingSections | None = None
    citations: dict[str, AiCitation] = Field(default_factory=dict)
    provenance: AiProvenance
    reliability: ReliabilityMetadata
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str
