"""Offline unit and concurrency tests for headless mplsoccer chart generation."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from app.analytics.percentiles import analyze_player_against_cohort
from app.ingestion.local_fixture import LocalFixtureProvider
from app.schemas.api import ChartType
from app.schemas.player import NormalizedPlayerSeason
from app.validation.pipeline import (
    build_reliability_metadata,
    validate_and_normalize_response,
)
from app.viz import PlayerAnalyticsBundle, SeasonTrendPoint
from app.viz.charts import render_player_chart


def _load_fixture_records() -> dict[int, list[NormalizedPlayerSeason]]:
    provider = LocalFixtureProvider()
    by_season: dict[int, list[NormalizedPlayerSeason]] = {}
    for season in (2025, 2026):
        resp = provider.fetch_players(league_id=140, season=season)
        val = validate_and_normalize_response(
            resp.payload,
            source=resp.source,
            fetched_at=resp.fetched_at,
        )
        by_season[season] = val.records
    return by_season


def _assert_valid_png(data: bytes) -> None:
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(data)) as img:
        width, height = img.size
        assert width > 100
        assert height > 100


def _build_bundle(
    target: NormalizedPlayerSeason,
    cohort: list[NormalizedPlayerSeason],
) -> PlayerAnalyticsBundle:
    analytics = analyze_player_against_cohort(target, cohort)
    reliability = build_reliability_metadata(
        target,
        is_cached=True,
        peer_group_size=analytics.peer_group_size,
        source_override="sqlite-cache",
    )
    return PlayerAnalyticsBundle(analytics=analytics, reliability=reliability)


def test_all_four_charts_render_valid_png_and_multi_season_trend() -> None:
    by_season = _load_fixture_records()
    cohort_2025 = [r for r in by_season[2025] if r.position_group == "Midfielder"]
    cohort_2026 = [r for r in by_season[2026] if r.position_group == "Midfielder"]

    pedri_2025 = next(r for r in cohort_2025 if r.player_id == 133609)
    pedri_2026 = next(r for r in cohort_2026 if r.player_id == 133609)

    bundle_2026 = _build_bundle(pedri_2026, cohort_2026)
    a_2025 = analyze_player_against_cohort(pedri_2025, cohort_2025)
    histories = [
        SeasonTrendPoint(
            season=2025,
            team_name=pedri_2025.team_name,
            minutes=pedri_2025.minutes,
            sample_tier=pedri_2025.sample_tier,
            analytics=a_2025,
        ),
        SeasonTrendPoint(
            season=2026,
            team_name=pedri_2026.team_name,
            minutes=pedri_2026.minutes,
            sample_tier=pedri_2026.sample_tier,
            analytics=bundle_2026.analytics,
        ),
    ]

    for chart_type in ("pizza", "radar", "trend", "bars"):
        png = render_player_chart(
            chart_type,  # type: ignore[arg-type]
            bundle_2026,
            season_histories=histories if chart_type == "trend" else (),
        )
        _assert_valid_png(png)


def test_zero_minute_and_single_season_fallbacks() -> None:
    by_season = _load_fixture_records()
    mid_2026 = [r for r in by_season[2026] if r.position_group == "Midfielder"]
    gavi = next(r for r in mid_2026 if r.player_id == 296667)
    gavi_bundle = _build_bundle(gavi, mid_2026)

    for chart_type in ("pizza", "radar", "trend", "bars"):
        png = render_player_chart(chart_type, gavi_bundle)  # type: ignore[arg-type]
        _assert_valid_png(png)

    # Single-season player (Franco Mastantuono 411000)
    att_2026 = [r for r in by_season[2026] if r.position_group == "Attacker"]
    mastantuono = next(r for r in att_2026 if r.player_id == 411000)
    m_bundle = _build_bundle(mastantuono, att_2026)
    single_trend = SeasonTrendPoint(
        season=2026,
        team_name=mastantuono.team_name,
        minutes=mastantuono.minutes,
        sample_tier=mastantuono.sample_tier,
        analytics=m_bundle.analytics,
    )
    trend_png = render_player_chart("trend", m_bundle, season_histories=[single_trend])
    _assert_valid_png(trend_png)


def test_radar_handles_zero_variance_cohort_without_crashing() -> None:
    def _flat_player(player_id: int) -> NormalizedPlayerSeason:
        return NormalizedPlayerSeason(
            player_id=player_id,
            team_id=541,
            league_id=140,
            season=2026,
            player_name=f"Flat {player_id}",
            team_name="Sample FC",
            league_name="La Liga",
            position_raw="Attacker",
            position_group="Attacker",
            appearances=10,
            lineups=10,
            minutes=900,
            rating=7.0,
            shots_total=10,
            shots_on=5,
            goals_total=2,
            assists=1,
            passes_key=5,
            passes_accuracy=80.0,
            dribbles_success=5,
            fouls_committed=0,
            fouls_drawn=4,
            duels_won=10,
            cards_yellow=0,
            source="local-fixture",
            fetched_at="2026-11-27T15:00:00Z",
            completeness_ratio=1.0,
            missing_fields=[],
            validation_warnings=[],
            sample_tier="sufficient",
        )

    cohort = [_flat_player(1), _flat_player(2), _flat_player(3)]
    bundle = _build_bundle(cohort[0], cohort)
    png = render_player_chart("radar", bundle)
    _assert_valid_png(png)


def test_concurrent_chart_rendering_thread_safe() -> None:
    by_season = _load_fixture_records()
    cohort_2025 = [r for r in by_season[2025] if r.position_group == "Midfielder"]
    cohort_2026 = [r for r in by_season[2026] if r.position_group == "Midfielder"]
    pedri_2025 = next(r for r in cohort_2025 if r.player_id == 133609)
    pedri_2026 = next(r for r in cohort_2026 if r.player_id == 133609)

    bundle = _build_bundle(pedri_2026, cohort_2026)
    histories = [
        SeasonTrendPoint(
            season=2025,
            team_name=pedri_2025.team_name,
            minutes=pedri_2025.minutes,
            sample_tier=pedri_2025.sample_tier,
            analytics=analyze_player_against_cohort(pedri_2025, cohort_2025),
        ),
        SeasonTrendPoint(
            season=2026,
            team_name=pedri_2026.team_name,
            minutes=pedri_2026.minutes,
            sample_tier=pedri_2026.sample_tier,
            analytics=bundle.analytics,
        ),
    ]

    chart_types: list[ChartType] = ["pizza", "radar", "trend", "bars"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(
                render_player_chart,
                ct,
                bundle,
                season_histories=histories if ct == "trend" else (),
            )
            for ct in chart_types
        ]
        results = [fut.result(timeout=30) for fut in futures]

    assert len(results) == 4
    for png in results:
        _assert_valid_png(png)
