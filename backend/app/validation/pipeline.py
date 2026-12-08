"""Validation pipeline orchestrating normalization, deduplication, and reliability metadata."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.schemas.player import NormalizedPlayerSeason, ReliabilityMetadata
from app.schemas.provider import DataSourceLiteral
from app.validation.normalizer import extract_player_season_records
from app.validation.rules import (
    classify_sample_tier,
    deduplicate_player_seasons,
    deduplicate_warnings,
)


class ValidationResult(BaseModel):
    """Output of validating and normalizing a provider response payload."""

    records: list[NormalizedPlayerSeason] = Field(default_factory=list)
    rejected_count: int = 0
    warnings: list[str] = Field(default_factory=list)


def validate_and_normalize_response(
    payload: dict[str, Any],
    source: DataSourceLiteral,
    fetched_at: str,
    *,
    very_small_threshold: int = 450,
    small_threshold: int = 900,
) -> ValidationResult:
    """Validate, normalize, and deduplicate a provider /players JSON payload."""
    extracted, rejected_count, extract_warnings = extract_player_season_records(
        payload,
        source=source,
        fetched_at=fetched_at,
        very_small_threshold=very_small_threshold,
        small_threshold=small_threshold,
    )
    deduped, dedup_warnings = deduplicate_player_seasons(extracted)
    all_warnings = deduplicate_warnings([*extract_warnings, *dedup_warnings])
    return ValidationResult(
        records=deduped,
        rejected_count=rejected_count,
        warnings=all_warnings,
    )


def build_reliability_metadata(
    record: NormalizedPlayerSeason,
    *,
    is_cached: bool,
    is_stale: bool = False,
    peer_group_size: int = 0,
    source_override: DataSourceLiteral | None = None,
    extra_warnings: list[str] | None = None,
    very_small_threshold: int = 450,
    small_threshold: int = 900,
) -> ReliabilityMetadata:
    """Construct ReliabilityMetadata for a normalized player-season record."""
    sample_tier, small_sample_warning = classify_sample_tier(
        record.minutes,
        very_small_threshold=very_small_threshold,
        small_threshold=small_threshold,
    )

    warnings = list(record.validation_warnings)
    if peer_group_size == 1:
        warnings.append("peer_group_single_player")
    elif 1 < peer_group_size < 5:
        warnings.append("small_peer_group")
    if extra_warnings:
        warnings.extend(extra_warnings)

    return ReliabilityMetadata(
        fetched_at=record.fetched_at,
        source=source_override or record.source,
        is_cached=is_cached,
        is_stale=is_stale,
        completeness_ratio=record.completeness_ratio,
        missing_fields=list(record.missing_fields),
        validation_warnings=deduplicate_warnings(warnings),
        minutes_played=record.minutes,
        sample_tier=sample_tier,
        small_sample_warning=small_sample_warning,
        peer_group_size=peer_group_size,
    )
