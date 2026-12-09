"""Cosine Similarity & KNN player comparison engine using scikit-learn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from sklearn.neighbors import NearestNeighbors

from app.ml.features import CohortFeatureMatrix, ScalerKind, build_cohort_feature_matrix
from app.schemas.player import NormalizedPlayerSeason, PositionGroup, SampleTier


@dataclass(frozen=True)
class SimilarPlayerMatch:
    """Single similar peer returned by Cosine/KNN lookup."""

    player_id: int
    player_name: str
    team_id: int
    team_name: str
    age: int | None
    season: int
    position_group: PositionGroup
    minutes: int | None
    sample_tier: SampleTier
    similarity_score: float
    cosine_similarity: float
    shared_traits: tuple[str, ...]
    key_differences: tuple[str, ...]


@dataclass(frozen=True)
class SimilarityAnalysisResult:
    """Complete similarity lookup output with coverage and methodological caveats."""

    available: bool
    method: Literal["cosine_knn"]
    scaler: ScalerKind
    cohort_size: int
    feature_count: int
    feature_coverage: float
    matches: tuple[SimilarPlayerMatch, ...]
    caveats: tuple[str, ...]
    unavailable_reason: str | None = None


def _describe_pair_comparison(
    matrix: CohortFeatureMatrix,
    target_idx: int,
    peer_idx: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Summarize shared statistical traits and largest standardized differences."""
    z_target = matrix.scaled_matrix[target_idx]
    z_peer = matrix.scaled_matrix[peer_idx]
    diffs = z_peer - z_target
    abs_diffs = np.abs(diffs)

    # Shared traits: smallest |z_peer - z_target| among features with meaningful signal or close alignment
    aligned_order = np.argsort(abs_diffs, kind="mergesort")
    shared_labels: list[str] = []
    for col_idx in aligned_order:
        key = matrix.feature_keys[int(col_idx)]
        label = matrix.feature_labels[key]
        if len(shared_labels) < 3:
            shared_labels.append(f"Similar {label}")

    # Key differences: largest |z_peer - z_target| where |diff| >= 0.35
    diff_order = np.argsort(-abs_diffs, kind="mergesort")
    differences: list[str] = []
    for col_idx in diff_order:
        if abs_diffs[int(col_idx)] < 0.35:
            continue
        key = matrix.feature_keys[int(col_idx)]
        label = matrix.feature_labels[key]
        direction = "Higher" if diffs[int(col_idx)] > 0.0 else "Lower"
        differences.append(f"{direction} {label}")
        if len(differences) >= 2:
            break

    return tuple(shared_labels), tuple(differences)


def find_similar_players(
    target: NormalizedPlayerSeason,
    cohort: Sequence[NormalizedPlayerSeason],
    *,
    top_k: int = 5,
    scaler: ScalerKind = "standard",
) -> SimilarityAnalysisResult:
    """Find top-K stylistically similar peers using scikit-learn Cosine NearestNeighbors."""
    if target.minutes is None or target.minutes <= 0:
        return SimilarityAnalysisResult(
            available=False,
            method="cosine_knn",
            scaler=scaler,
            cohort_size=0,
            feature_count=0,
            feature_coverage=0.0,
            matches=(),
            caveats=(),
            unavailable_reason="Player has 0 recorded minutes; statistical profile similarity is unavailable.",
        )

    # Ensure target is included in cohort passed to builder
    combined_cohort = list(cohort)
    if not any(
        rec.player_id == target.player_id
        and rec.team_id == target.team_id
        and rec.league_id == target.league_id
        and rec.season == target.season
        for rec in combined_cohort
    ):
        combined_cohort.append(target)

    matrix = build_cohort_feature_matrix(
        combined_cohort,
        position_group=target.position_group,
        league_id=target.league_id,
        season=target.season,
        scaler=scaler,
    )
    target_idx = matrix.index_for(target.player_id, target.team_id)
    cohort_size = len(matrix.records)
    feature_count = len(matrix.feature_keys)
    target_coverage = matrix.feature_coverage_by_row[target_idx] if target_idx is not None else 0.0

    if target_idx is None or cohort_size < 2 or feature_count < 2:
        return SimilarityAnalysisResult(
            available=False,
            method="cosine_knn",
            scaler=scaler,
            cohort_size=cohort_size,
            feature_count=feature_count,
            feature_coverage=target_coverage,
            matches=(),
            caveats=(),
            unavailable_reason=(
                f"At least 2 active {target.position_group}s with >=2 valid metrics "
                "are required for similarity comparison."
            ),
        )

    # Guard zero-norm vectors so scikit-learn cosine distance never returns NaN.
    norms = np.linalg.norm(matrix.scaled_matrix, axis=1)
    target_vec = matrix.scaled_matrix[target_idx : target_idx + 1]
    target_norm = float(norms[target_idx])

    k_query = min(cohort_size, max(2, top_k + 1))
    nn = NearestNeighbors(n_neighbors=k_query, metric="cosine", algorithm="brute")
    nn.fit(matrix.scaled_matrix)
    distances, indices = nn.kneighbors(target_vec, n_neighbors=k_query)

    candidates: list[tuple[float, int]] = []
    for dist, raw_idx in zip(distances[0], indices[0], strict=True):
        idx = int(raw_idx)
        if idx == target_idx:
            continue
        peer_norm = float(norms[idx])
        if target_norm < 1e-12 and peer_norm < 1e-12:
            cos_sim = 1.0
        elif target_norm < 1e-12 or peer_norm < 1e-12 or not np.isfinite(dist):
            cos_sim = 0.0
        else:
            cos_sim = float(np.clip(1.0 - float(dist), -1.0, 1.0))
        candidates.append((cos_sim, idx))

    # Deterministic tie-breaking by (-cosine_similarity, player_id, team_id)
    candidates.sort(
        key=lambda item: (
            -round(item[0], 6),
            matrix.records[item[1]].player_id,
            matrix.records[item[1]].team_id,
        )
    )
    selected = candidates[:top_k]

    matches: list[SimilarPlayerMatch] = []
    any_small_sample = target.sample_tier != "sufficient"
    for cos_sim, idx in selected:
        peer = matrix.records[idx]
        if peer.sample_tier != "sufficient":
            any_small_sample = True
        sim_score = round(((cos_sim + 1.0) / 2.0) * 100.0, 1)
        shared, diffs = _describe_pair_comparison(matrix, target_idx, idx)
        matches.append(
            SimilarPlayerMatch(
                player_id=peer.player_id,
                player_name=peer.player_name,
                team_id=peer.team_id,
                team_name=peer.team_name,
                age=peer.age,
                season=peer.season,
                position_group=peer.position_group,
                minutes=peer.minutes,
                sample_tier=peer.sample_tier,
                similarity_score=sim_score,
                cosine_similarity=round(cos_sim, 4),
                shared_traits=shared,
                key_differences=diffs,
            )
        )

    caveats: list[str] = [
        "Profile similarity reflects playing-style direction across scaled metrics, not equal overall quality or market value."
    ]
    if any_small_sample:
        caveats.append(
            "One or more compared players have fewer than 900 minutes; per-90 rates may be volatile."
        )
    if cohort_size < 10:
        caveats.append(
            f"Small comparison group ({cohort_size} active {target.position_group}s); similarity rankings reflect limited cohort breadth."
        )
    if target_coverage < 0.75 or any(cov < 0.75 for cov in matrix.feature_coverage_by_row):
        caveats.append(
            "Missing stats were cohort-median imputed only for similarity vector computation; raw tables preserve missing values as '—'."
        )

    return SimilarityAnalysisResult(
        available=True,
        method="cosine_knn",
        scaler=scaler,
        cohort_size=cohort_size,
        feature_count=feature_count,
        feature_coverage=target_coverage,
        matches=tuple(matches),
        caveats=tuple(caveats),
        unavailable_reason=None,
    )
