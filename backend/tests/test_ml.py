"""Offline unit tests for Phase 4 scikit-learn feature scaling, similarity, and K-Means clustering."""

from __future__ import annotations

import numpy as np
import pytest

from app.ingestion.local_fixture import LocalFixtureProvider
from app.ml.clustering import cluster_player_cohort
from app.ml.features import build_cohort_feature_matrix
from app.ml.similarity import find_similar_players
from app.schemas.player import NormalizedPlayerSeason
from app.validation.pipeline import validate_and_normalize_response


def _load_fixture_season(season: int) -> list[NormalizedPlayerSeason]:
    provider = LocalFixtureProvider()
    resp = provider.fetch_players(league_id=140, season=season)
    batch = validate_and_normalize_response(
        resp.payload,
        source=resp.source,
        fetched_at=resp.fetched_at,
    )
    return batch.records


def _make_player(
    *,
    player_id: int,
    team_id: int = 541,
    position_group: str = "Midfielder",
    minutes: int | None = 1200,
    goals_total: int | None = 3,
    assists: int | None = 4,
    passes_key: int | None = 20,
    passes_total: int | None = 600,
    passes_accuracy: float | None = 86.0,
    dribbles_success: int | None = 18,
    tackles_total: int | None = 22,
    tackles_interceptions: int | None = 14,
    duels_won: int | None = 45,
    fouls_committed: int | None = 10,
    cards_yellow: int | None = 2,
    rating: float | None = 7.3,
) -> NormalizedPlayerSeason:
    sample_tier = (
        "zero_minutes"
        if (minutes is None or minutes <= 0)
        else "very_small_sample"
        if minutes < 450
        else "small_sample"
        if minutes < 900
        else "sufficient"
    )
    return NormalizedPlayerSeason(
        player_id=player_id,
        team_id=team_id,
        league_id=140,
        season=2026,
        player_name=f"Player {player_id}",
        team_name="Sample FC",
        league_name="La Liga",
        position_raw=position_group,
        position_group=position_group,  # type: ignore[arg-type]
        appearances=15 if (minutes or 0) > 0 else 0,
        lineups=14 if (minutes or 0) > 0 else 0,
        minutes=minutes,
        rating=rating,
        goals_total=goals_total,
        assists=assists,
        passes_total=passes_total,
        passes_key=passes_key,
        passes_accuracy=passes_accuracy,
        dribbles_success=dribbles_success,
        tackles_total=tackles_total,
        tackles_interceptions=tackles_interceptions,
        duels_won=duels_won,
        fouls_committed=fouls_committed,
        cards_yellow=cards_yellow,
        source="local-fixture",
        fetched_at="2026-12-06T12:00:00Z",
        completeness_ratio=0.90,
        missing_fields=[],
        validation_warnings=[],
        sample_tier=sample_tier,  # type: ignore[arg-type]
    )


def test_feature_matrix_excludes_zero_minutes_preserves_nulls_and_scales() -> None:
    p1 = _make_player(player_id=1, goals_total=0, passes_accuracy=None)
    p2 = _make_player(player_id=2, goals_total=4, passes_accuracy=88.0)
    p_zero = _make_player(player_id=3, minutes=0, goals_total=0, passes_accuracy=None)

    for scaler in ("standard", "robust"):
        matrix = build_cohort_feature_matrix(
            [p1, p2, p_zero],
            position_group="Midfielder",
            league_id=140,
            season=2026,
            scaler=scaler,
        )
        assert [r.player_id for r in matrix.records] == [1, 2]
        assert np.all(np.isfinite(matrix.scaled_matrix))
        assert np.all(np.isfinite(matrix.imputed_matrix))

        # Raw matrix preserves np.nan for p1's missing passes_accuracy while preserving 0 goals
        idx_p1 = matrix.index_for(1, 541)
        assert idx_p1 is not None
        acc_col = matrix.feature_keys.index("passes_accuracy")
        goals_col = matrix.feature_keys.index("goals_total")
        assert np.isnan(matrix.raw_matrix[idx_p1, acc_col])
        assert matrix.raw_matrix[idx_p1, goals_col] == 0.0
        assert "passes_accuracy" in matrix.imputed_fields_by_row[idx_p1]
        assert matrix.feature_coverage_by_row[idx_p1] < 1.0
        # Original record stays untouched
        assert p1.passes_accuracy is None


def test_cosine_similarity_excludes_self_and_handles_edge_cases() -> None:
    records_2026 = _load_fixture_season(2026)
    mids = [r for r in records_2026 if r.position_group == "Midfielder"]
    pedri = next(r for r in mids if r.player_id == 133609)

    res = find_similar_players(pedri, mids, top_k=3, scaler="standard")
    assert res.available is True
    assert res.method == "cosine_knn"
    assert len(res.matches) == 3
    assert all(m.player_id != pedri.player_id for m in res.matches)
    assert all(0.0 <= m.similarity_score <= 100.0 for m in res.matches)
    assert all(-1.0 <= m.cosine_similarity <= 1.0 for m in res.matches)
    assert [m.similarity_score for m in res.matches] == sorted(
        [m.similarity_score for m in res.matches], reverse=True
    )
    assert res.caveats

    # 0-minute player and single-player cohort return available=False cleanly
    gavi = next(r for r in mids if r.player_id == 296667)
    res_zero = find_similar_players(gavi, mids)
    assert res_zero.available is False
    assert res_zero.matches == ()
    assert res_zero.unavailable_reason is not None

    res_single = find_similar_players(pedri, [pedri])
    assert res_single.available is False
    assert res_single.matches == ()


def test_kmeans_clustering_deterministic_and_handles_tiny_cohorts() -> None:
    records_2026 = _load_fixture_season(2026)

    for pos in ("Attacker", "Midfielder", "Defender"):
        cohort = [r for r in records_2026 if r.position_group == pos]
        target = next(r for r in cohort if (r.minutes or 0) >= 900)

        run1 = cluster_player_cohort(target, cohort, scaler="standard", random_state=42)
        run2 = cluster_player_cohort(target, cohort, scaler="standard", random_state=42)

        assert run1.available is True
        assert run1 == run2
        assert run1.player_cluster_id is not None
        assert run1.player_archetype is not None
        assert run1.validation is not None
        assert run1.validation.silhouette_score is not None
        assert -1.0 <= run1.validation.silhouette_score <= 1.0
        assert run1.validation.davies_bouldin_score is not None
        assert run1.validation.davies_bouldin_score >= 0.0
        assert sum(c.size for c in run1.clusters) == run1.cohort_size
        assert run1.player_pca_coords is not None
        assert all(np.isfinite(coord) for coord in run1.player_pca_coords)

    # Goalkeeper cohort has n=2 -> clustering unavailable cleanly without raising
    gks = [r for r in records_2026 if r.position_group == "Goalkeeper"]
    gk_res = cluster_player_cohort(gks[0], gks)
    assert gk_res.available is False
    assert gk_res.unavailable_reason is not None

    # 0-minute player -> clustering unavailable cleanly
    gavi = next(r for r in records_2026 if r.player_id == 296667)
    zero_res = cluster_player_cohort(gavi, records_2026)
    assert zero_res.available is False
    assert zero_res.unavailable_reason is not None
