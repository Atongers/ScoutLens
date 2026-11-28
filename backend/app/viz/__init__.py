"""Visualization bundle contracts and headless mplsoccer chart rendering."""

from __future__ import annotations

from dataclasses import dataclass

from app.analytics.percentiles import PlayerAnalyticsResult
from app.schemas.player import ReliabilityMetadata, SampleTier


@dataclass(frozen=True)
class SeasonTrendPoint:
    """Single season snapshot used to build multi-season percentile trajectories."""

    season: int
    team_name: str
    minutes: int | None
    sample_tier: SampleTier
    analytics: PlayerAnalyticsResult


@dataclass(frozen=True)
class PlayerAnalyticsBundle:
    """Self-contained player analytics and reliability payload for chart rendering."""

    analytics: PlayerAnalyticsResult
    reliability: ReliabilityMetadata


def __getattr__(name: str):
    if name == "render_player_chart":
        from app.viz.charts import render_player_chart

        return render_player_chart
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "PlayerAnalyticsBundle",
    "SeasonTrendPoint",
    "render_player_chart",
]
