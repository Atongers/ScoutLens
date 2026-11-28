"""Offline unit and fixture tests for ScoutLens clean-room per-90 and percentile analytics."""

from __future__ import annotations

import math

import pytest

from app.analytics.metrics import MetricDefinition, get_metrics_for_position
from app.analytics.per90 import compute_comparable_value, compute_per_90
from app.analytics.percentiles import (
    analyze_player_against_cohort,
    compute_midrank_percentile,
    compute_peer_median,
)
from app.ingestion.local_fixture import LocalFixtureProvider
from app.schemas.player import NormalizedPlayerSeason
from app.validation.pipeline import validate_and_normalize_response


def _make_player(
    *,
    player_id: int = 1,
    team_id: int = 541,
    league_id: int = 140,
    season: int = 2026,
    name: str = "Sample Player",
    position_group: str = "Attacker",
    minutes: int | None = 900,
    goals_total: int | None = 5,
    assists: int | None = 2,
    shots_total: int | None = 20,
    shots_on: int | None = 10,
    passes_key: int | None = 15,
    passes_total: int | None = 300,
    passes_accuracy: float | None = 85.0,
    dribbles_success: int | None = 12,
    dribbles_past: int | None = None,
    tackles_total: int | None = 10,
    tackles_interceptions: int | None = 5,
    tackles_blocks: int | None = 2,
    duels_won: int | None = 30,
    fouls_drawn: int | None = 10,
    fouls_committed: int | None = 8,
    cards_yellow: int | None = 2,
    rating: float | None = 7.4,
    saves: int | None = None,
    goals_conceded: int | None = 0,
    penalty_saved: int | None = None,
) -> NormalizedPlayerSeason:
    return NormalizedPlayerSeason(
        player_id=player_id,
        team_id=team_id,
        league_id=league_id,
        season=season,
        player_name=name,
        team_name="Sample FC",
        league_name="La Liga",
        position_raw=position_group,
        position_group=position_group,  # type: ignore[arg-type]
        appearances=10 if (minutes or 0) > 0 else 0,
        lineups=10 if (minutes or 0) > 0 else 0,
        minutes=minutes,
        rating=rating,
        shots_total=shots_total,
        shots_on=shots_on,
        goals_total=goals_total,
        goals_conceded=goals_conceded,
        assists=assists,
        saves=saves,
        passes_total=passes_total,
        passes_key=passes_key,
        passes_accuracy=passes_accuracy,
        tackles_total=tackles_total,
        tackles_blocks=tackles_blocks,
        tackles_interceptions=tackles_interceptions,
        duels_won=duels_won,
        dribbles_success=dribbles_success,
        dribbles_past=dribbles_past,
        fouls_drawn=fouls_drawn,
        fouls_committed=fouls_committed,
        cards_yellow=cards_yellow,
        penalty_saved=penalty_saved,
        source="local-fixture",
        fetched_at="2026-11-27T15:00:00Z",
        completeness_ratio=0.95,
        missing_fields=[],
        validation_warnings=[],
        sample_tier="zero_minutes" if (minutes is None or minutes <= 0) else "sufficient",
    )


def test_per90_math_and_strict_zero_vs_none() -> None:
    # Observed 0 with positive minutes produces 0.0 (never None)
    assert compute_per_90(0, 900) == 0.0
    assert compute_per_90(0.0, 450) == 0.0
    assert compute_per_90(5, 450) == 1.0
    assert compute_per_90(3, 270) == 1.0

    # Missing stat or non-positive minutes produces None (never ZeroDivisionError / NaN / Inf)
    assert compute_per_90(None, 900) is None
    assert compute_per_90(5, 0) is None
    assert compute_per_90(0, 0) is None
    assert compute_per_90(5, None) is None
    assert compute_per_90(5, -90) is None

    # Reject booleans and non-finite floats
    assert compute_per_90(True, 900) is None  # type: ignore[arg-type]
    assert compute_per_90(5, True) is None  # type: ignore[arg-type]
    assert compute_per_90(float("nan"), 900) is None
    assert compute_per_90(float("inf"), 900) is None


def test_rate_metrics_not_divided_by_minutes() -> None:
    passes_acc = next(m for m in get_metrics_for_position("Midfielder") if m.key == "passes_accuracy")
    rating_def = next(m for m in get_metrics_for_position("Midfielder") if m.key == "rating")

    active = _make_player(
        player_id=1,
        position_group="Midfielder",
        minutes=450,
        passes_accuracy=91.0,
        rating=7.79,
    )
    peer = _make_player(
        player_id=2,
        position_group="Midfielder",
        minutes=900,
        passes_accuracy=85.0,
        rating=7.20,
    )
    zero_min = _make_player(
        player_id=3,
        position_group="Midfielder",
        minutes=0,
        passes_accuracy=None,
        rating=None,
    )

    assert compute_comparable_value(active, passes_acc) == 91.0
    assert compute_comparable_value(active, rating_def) == 7.79
    assert compute_comparable_value(zero_min, passes_acc) is None

    result = analyze_player_against_cohort(active, [active, peer, zero_min])
    by_key = {m.breakdown.key: m for m in result.metrics}

    assert result.peer_group_size == 2  # zero_min excluded from active cohort
    assert by_key["passes_accuracy"].breakdown.raw_value == 91.0
    assert by_key["passes_accuracy"].breakdown.per_90 is None
    assert by_key["passes_accuracy"].breakdown.peer_median_per_90 is None
    assert by_key["passes_accuracy"].breakdown.percentile == 75.0
    assert by_key["passes_accuracy"].comparable_value == 91.0

    assert by_key["rating"].breakdown.raw_value == 7.79
    assert by_key["rating"].breakdown.per_90 is None
    assert by_key["rating"].breakdown.percentile == 75.0


def test_midrank_percentile_ties_single_peer_and_empty() -> None:
    dist = [1.0, 2.0, 2.0, 4.0]
    assert compute_midrank_percentile(1.0, dist) == 12.5
    assert compute_midrank_percentile(2.0, dist) == 50.0
    assert compute_midrank_percentile(4.0, dist) == 87.5

    # Single peer -> deterministic 50.0
    assert compute_midrank_percentile(3.5, [3.5]) == 50.0
    assert compute_midrank_percentile(3.5, [3.5], lower_is_better=True) == 50.0

    # Empty or None -> None
    assert compute_midrank_percentile(None, dist) is None
    assert compute_midrank_percentile(1.0, []) is None
    assert compute_midrank_percentile(1.0, [None, None]) is None

    # Bounds [0.0, 100.0]
    pct_high = compute_midrank_percentile(100.0, dist)
    pct_low = compute_midrank_percentile(-10.0, dist)
    assert pct_high == 100.0
    assert pct_low == 0.0


def test_lower_is_better_inversion_and_all_zero_cohort() -> None:
    fouls_dist = [0.5, 1.0, 1.0, 2.5]
    # Lowest fouls gets highest percentile: 100 - (0.5/4)*100 = 87.5
    assert compute_midrank_percentile(0.5, fouls_dist, lower_is_better=True) == 87.5
    # Highest fouls gets lowest percentile: 100 - (3.5/4)*100 = 12.5
    assert compute_midrank_percentile(2.5, fouls_dist, lower_is_better=True) == 12.5

    # Zero-variance all-zero cohort yields 50.0
    assert compute_midrank_percentile(0.0, [0.0, 0.0, 0.0], lower_is_better=True) == 50.0
    assert compute_peer_median([0.0, None, 0.0]) == 0.0


def test_none_excluded_from_peer_denominator() -> None:
    # 3 active attackers, 1 missing passes_accuracy (None) -> denominator is 2, not 3
    p1 = _make_player(player_id=1, minutes=900, passes_accuracy=None)
    p2 = _make_player(player_id=2, minutes=900, passes_accuracy=80.0)
    p3 = _make_player(player_id=3, minutes=900, passes_accuracy=90.0)
    cohort = [p1, p2, p3]

    res_missing = analyze_player_against_cohort(p1, cohort)
    acc_missing = next(m for m in res_missing.metrics if m.breakdown.key == "passes_accuracy")
    assert res_missing.peer_group_size == 3
    assert acc_missing.breakdown.raw_value is None
    assert acc_missing.breakdown.percentile is None

    res_p3 = analyze_player_against_cohort(p3, cohort)
    acc_p3 = next(m for m in res_p3.metrics if m.breakdown.key == "passes_accuracy")
    # Out of 2 valid peers [80, 90], 90.0 -> (1 + 0.5*1)/2 * 100 = 75.0 (would be 83.33 if n=3)
    assert acc_p3.breakdown.percentile == 75.0
    assert acc_p3.breakdown.raw_value == 90.0


def test_cohort_partitioning_ignores_other_leagues_seasons_or_positions() -> None:
    target = _make_player(player_id=1, league_id=140, season=2026, position_group="Attacker", goals_total=9)
    same = _make_player(player_id=2, league_id=140, season=2026, position_group="Attacker", goals_total=3)
    wrong_season = _make_player(player_id=3, league_id=140, season=2025, position_group="Attacker", goals_total=30)
    wrong_pos = _make_player(player_id=4, league_id=140, season=2026, position_group="Defender", goals_total=30)
    wrong_league = _make_player(player_id=5, league_id=39, season=2026, position_group="Attacker", goals_total=30)

    res = analyze_player_against_cohort(target, [target, same, wrong_season, wrong_pos, wrong_league])
    assert res.peer_group_size == 2
    goals = next(m for m in res.metrics if m.breakdown.key == "goals_total")
    assert goals.breakdown.percentile == 75.0


def test_fixture_cohorts_roles_zero_minutes_and_sparse_nulls() -> None:
    provider = LocalFixtureProvider()
    records_by_season: dict[int, list[NormalizedPlayerSeason]] = {}
    for season in (2025, 2026):
        resp = provider.fetch_players(league_id=140, season=season)
        val = validate_and_normalize_response(
            resp.payload,
            source=resp.source,
            fetched_at=resp.fetched_at,
        )
        assert val.rejected_count == 0
        records_by_season[season] = val.records

    # 2026 Gavi (296667): 0 minutes, 0 raw stats preserved, per_90 & percentile are None
    mid_2026 = [r for r in records_by_season[2026] if r.position_group == "Midfielder"]
    gavi = next(r for r in mid_2026 if r.player_id == 296667)
    gavi_res = analyze_player_against_cohort(gavi, mid_2026)
    assert gavi_res.peer_group_size == 7  # 8 rows minus Gavi (0 min) = 7 active rows
    for item in gavi_res.metrics:
        assert item.breakdown.per_90 is None
        assert item.breakdown.percentile is None
        if item.breakdown.raw_value is not None:
            assert not math.isnan(float(item.breakdown.raw_value))
    gavi_goals = next(m for m in gavi_res.metrics if m.breakdown.key == "goals_total")
    assert gavi_goals.breakdown.raw_value == 0

    # 2025 Jesús Fortea (395111): minutes=None -> all per_90 & percentile None
    def_2025 = [r for r in records_by_season[2025] if r.position_group == "Defender"]
    fortea = next(r for r in def_2025 if r.player_id == 395111)
    fortea_res = analyze_player_against_cohort(fortea, def_2025)
    assert fortea_res.peer_group_size == 6
    assert all(m.breakdown.per_90 is None and m.breakdown.percentile is None for m in fortea_res.metrics)

    # 2026 Endrick (284400): passes_accuracy is None -> percentile is None, other metrics populated
    att_2026 = [r for r in records_by_season[2026] if r.position_group == "Attacker"]
    endrick = next(r for r in att_2026 if r.player_id == 284400)
    endrick_res = analyze_player_against_cohort(endrick, att_2026)
    assert endrick_res.peer_group_size == 8
    endrick_acc = next(m for m in endrick_res.metrics if m.breakdown.key == "passes_accuracy")
    assert endrick_acc.breakdown.raw_value is None
    assert endrick_acc.breakdown.percentile is None
    endrick_goals = next(m for m in endrick_res.metrics if m.breakdown.key == "goals_total")
    assert endrick_goals.breakdown.per_90 is not None
    assert endrick_goals.breakdown.percentile is not None

    # 2026 Goalkeepers (Courtois 730, Oblak 54)
    gk_2026 = [r for r in records_by_season[2026] if r.position_group == "Goalkeeper"]
    courtois = next(r for r in gk_2026 if r.player_id == 730)
    courtois_res = analyze_player_against_cohort(courtois, gk_2026)
    assert courtois_res.peer_group_size == 2
    saves_m = next(m for m in courtois_res.metrics if m.breakdown.key == "saves")
    assert saves_m.breakdown.per_90 is not None
    assert saves_m.breakdown.percentile in (25.0, 50.0, 75.0)
