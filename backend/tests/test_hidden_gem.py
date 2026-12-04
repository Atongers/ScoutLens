"""Offline unit tests for clean-room Hidden Gem Score v0.1 and sensitivity guardrails."""

from __future__ import annotations

import pytest

from app.analytics.hidden_gem import (
    BASE_COMPONENT_WEIGHTS,
    HIDDEN_GEM_VERSION,
    analyze_cohort_rank_stability,
    classify_signal_tier,
    compute_age_upside_score,
    evaluate_hidden_gem,
    run_sensitivity_analysis,
)
from app.analytics.percentiles import analyze_player_against_cohort
from app.ingestion.local_fixture import LocalFixtureProvider
from app.schemas.player import NormalizedPlayerSeason
from app.validation.pipeline import build_reliability_metadata, validate_and_normalize_response


def _make_player(
    *,
    player_id: int = 1,
    team_id: int = 541,
    league_id: int = 140,
    season: int = 2026,
    name: str = "Sample Player",
    age: int | None = 21,
    position_group: str = "Attacker",
    minutes: int | None = 1200,
    goals_total: int | None = 8,
    assists: int | None = 4,
    shots_total: int | None = 30,
    shots_on: int | None = 18,
    passes_key: int | None = 22,
    passes_total: int | None = 360,
    passes_accuracy: float | None = 84.0,
    dribbles_attempts: int | None = 40,
    dribbles_success: int | None = 26,
    dribbles_past: int | None = 4,
    tackles_total: int | None = 12,
    tackles_interceptions: int | None = 6,
    tackles_blocks: int | None = 3,
    duels_total: int | None = 80,
    duels_won: int | None = 48,
    fouls_committed: int | None = 10,
    rating: float | None = 7.45,
    saves: int | None = None,
    goals_conceded: int | None = None,
    penalty_saved: int | None = None,
    completeness_ratio: float = 0.92,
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
        league_id=league_id,
        season=season,
        player_name=name,
        age=age,
        team_name="Sample FC",
        league_name="La Liga",
        position_raw=position_group,
        position_group=position_group,  # type: ignore[arg-type]
        appearances=15 if (minutes or 0) > 0 else 0,
        lineups=14 if (minutes or 0) > 0 else 0,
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
        duels_total=duels_total,
        duels_won=duels_won,
        dribbles_attempts=dribbles_attempts,
        dribbles_success=dribbles_success,
        dribbles_past=dribbles_past,
        fouls_committed=fouls_committed,
        penalty_saved=penalty_saved,
        source="local-fixture",
        fetched_at="2026-12-04T12:00:00Z",
        completeness_ratio=completeness_ratio,
        missing_fields=[],
        validation_warnings=[],
        sample_tier=sample_tier,  # type: ignore[arg-type]
    )


def _eval_player(
    target: NormalizedPlayerSeason,
    cohort: list[NormalizedPlayerSeason],
    *,
    prior_perf: float | None = None,
):
    analytics = analyze_player_against_cohort(target, cohort)
    reliability = build_reliability_metadata(
        target,
        is_cached=True,
        peer_group_size=analytics.peer_group_size,
    )
    return evaluate_hidden_gem(
        target,
        analytics,
        cohort,
        reliability,
        prior_performance_score=prior_perf,
    )


def test_role_weights_sum_to_one_and_signal_bands() -> None:
    for pos, weights in BASE_COMPONENT_WEIGHTS.items():
        assert sum(weights.values()) == pytest.approx(1.0, abs=1e-6), f"Bad sum for {pos}"

    assert classify_signal_tier(None) == "unavailable"
    assert classify_signal_tier(85.0) == "strong_signal"
    assert classify_signal_tier(80.0) == "strong_signal"
    assert classify_signal_tier(72.5) == "watch_list"
    assert classify_signal_tier(65.0) == "watch_list"
    assert classify_signal_tier(64.9) == "neutral"


def test_zero_minutes_returns_unavailable_without_error() -> None:
    zero = _make_player(player_id=1, minutes=0, goals_total=0, shots_total=0)
    peer = _make_player(player_id=2, minutes=1000)
    res = _eval_player(zero, [zero, peer])

    assert res.version == HIDDEN_GEM_VERSION
    assert res.score is None
    assert res.signal_tier == "unavailable"
    assert res.confidence == "unavailable"
    assert res.market_value_included is False
    assert all(comp.score is None and comp.effective_weight == 0.0 for comp in res.components)

    sens = run_sensitivity_analysis(res, delta=0.05)
    assert sens.baseline_score is None
    assert sens.scenarios == ()


def test_strict_zero_vs_none_in_efficiency_and_component_renormalization() -> None:
    # Player A has 0 goals on 20 shots (valid 0.0% conversion, NOT None)
    zero_goals = _make_player(
        player_id=1,
        age=22,
        goals_total=0,
        shots_total=20,
        shots_on=8,
        dribbles_attempts=10,
        dribbles_success=5,
        passes_accuracy=82.0,
        rating=7.0,
    )
    # Player B has 5 goals on 20 shots
    scorer = _make_player(
        player_id=2,
        age=22,
        goals_total=5,
        shots_total=20,
        shots_on=10,
        dribbles_attempts=10,
        dribbles_success=6,
        passes_accuracy=85.0,
        rating=7.6,
    )
    # Player C has missing age AND missing all efficiency inputs -> only 1 component -> None
    sparse = _make_player(
        player_id=3,
        age=None,
        shots_total=0,
        shots_on=0,
        dribbles_attempts=0,
        duels_total=0,
        passes_accuracy=None,
        rating=None,
    )

    cohort = [zero_goals, scorer, sparse]
    res_zero = _eval_player(zero_goals, cohort)
    assert res_zero.score is not None
    eff_zero = next(c for c in res_zero.components if c.key == "efficiency")
    assert eff_zero.available is True and eff_zero.score is not None

    # Player with age=None but Performance + Efficiency available re-normalizes to sum == 1.0
    no_age = _make_player(player_id=4, age=None, goals_total=6, shots_total=20)
    res_no_age = _eval_player(no_age, [no_age, scorer])
    assert res_no_age.score is not None
    dev_no_age = next(c for c in res_no_age.components if c.key == "development")
    assert dev_no_age.available is False and dev_no_age.effective_weight == 0.0
    assert sum(c.effective_weight for c in res_no_age.components) == pytest.approx(1.0, abs=1e-4)

    res_sparse = _eval_player(sparse, cohort)
    assert res_sparse.score is None
    assert res_sparse.signal_tier == "unavailable"


def test_age_curve_goalkeeper_shift_and_cross_season_trend() -> None:
    outfield_22 = compute_age_upside_score(22, "Midfielder")
    gk_24 = compute_age_upside_score(24, "Goalkeeper")
    assert outfield_22 == gk_24 == 88.0
    assert compute_age_upside_score(None, "Attacker") is None
    assert compute_age_upside_score(33, "Defender") < compute_age_upside_score(21, "Defender")  # type: ignore[operator]

    improving = _make_player(player_id=10, age=22, position_group="Midfielder")
    peer = _make_player(player_id=11, age=26, position_group="Midfielder", goals_total=1, assists=1)
    res_single = _eval_player(improving, [improving, peer], prior_perf=None)
    res_improved = _eval_player(improving, [improving, peer], prior_perf=40.0)
    res_declined = _eval_player(improving, [improving, peer], prior_perf=95.0)

    dev_improved = next(c for c in res_improved.components if c.key == "development").score
    dev_declined = next(c for c in res_declined.components if c.key == "development").score
    assert dev_improved is not None and dev_declined is not None
    assert dev_improved > dev_declined
    assert any("age profile only" in w.lower() for w in res_single.warnings)


def test_small_sample_confidence_and_warnings() -> None:
    very_small = _make_player(player_id=1, minutes=200)
    peers = [_make_player(player_id=i, minutes=1200) for i in range(2, 8)]
    res = _eval_player(very_small, [very_small, *peers])

    assert res.score is not None
    assert res.confidence == "low"
    assert any("very small sample" in w.lower() for w in res.warnings)


def test_sensitivity_analysis_and_fixture_cohort_stability() -> None:
    provider = LocalFixtureProvider()
    by_season: dict[int, list[NormalizedPlayerSeason]] = {}
    for season in (2025, 2026):
        resp = provider.fetch_players(league_id=140, season=season)
        batch = validate_and_normalize_response(resp.payload, source=resp.source, fetched_at=resp.fetched_at)
        by_season[season] = batch.records

    for pos in ("Attacker", "Midfielder", "Defender"):
        cohort_2026 = [r for r in by_season[2026] if r.position_group == pos]
        report = analyze_cohort_rank_stability(cohort_2026, delta=0.05)
        assert report.scored_players >= 4
        assert report.min_spearman_rho is not None and report.min_spearman_rho >= 0.85
        assert report.max_rank_shift <= 2

        sample_target = next(r for r in cohort_2026 if (r.minutes or 0) >= 900)
        res = _eval_player(sample_target, cohort_2026)
        sens = run_sensitivity_analysis(res, delta=0.05)
        assert sens.baseline_score == res.score
        assert sens.min_score is not None and sens.max_score is not None
        assert sens.min_score <= sens.baseline_score <= sens.max_score  # type: ignore[operator]
        assert len(sens.scenarios) == 6
