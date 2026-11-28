"""Clean-room NumPy peer-group mid-rank percentile and cohort summary engine."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.analytics.metrics import MetricDefinition, get_metrics_for_position
from app.analytics.per90 import (
    _is_valid_number,
    build_cohort_metric_frame,
    compute_comparable_value,
)
from app.schemas.api import MetricBreakdown
from app.schemas.player import NormalizedPlayerSeason


@dataclass(frozen=True)
class AnalyzedMetric:
    """Full metric evaluation combining API breakdown with Radar/cohort bounds."""

    breakdown: MetricBreakdown
    comparable_value: float | None
    peer_median_comparable: float | None
    cohort_min: float | None
    cohort_max: float | None
    short_label: str
    in_wheel: bool
    is_rate: bool


@dataclass(frozen=True)
class PlayerAnalyticsResult:
    """Complete analytics bundle for one player-team-season record against its cohort."""

    record: NormalizedPlayerSeason
    peer_group_size: int
    metrics: tuple[AnalyzedMetric, ...]

    def to_breakdowns(self) -> list[MetricBreakdown]:
        """Return API-ready MetricBreakdown models preserving metric order."""
        return [item.breakdown for item in self.metrics]


def _filter_finite_array(values: Sequence[float | None] | np.ndarray) -> np.ndarray:
    """Convert a sequence of optional floats into a 1D float64 NumPy array without NaN/Inf."""
    if isinstance(values, np.ndarray):
        arr = values.astype(np.float64, copy=False).ravel()
    else:
        cleaned: list[float] = []
        for item in values:
            if _is_valid_number(item):
                cleaned.append(float(item))  # type: ignore[arg-type]
        arr = np.asarray(cleaned, dtype=np.float64)
    if arr.size == 0:
        return arr
    return arr[np.isfinite(arr)]


def compute_midrank_percentile(
    value: float | None,
    peer_values: Sequence[float | None] | np.ndarray,
    *,
    lower_is_better: bool = False,
) -> float | None:
    """Compute deterministic mid-rank percentile in [0.0, 100.0].

    Formula:
        base = ((count_less + 0.5 * count_equal) / n) * 100.0
    Inverted via `100.0 - base` when `lower_is_better=True`.
    Returns 50.0 when `n == 1` (and value is valid), and None when `value` is None
    or `n == 0`.
    """
    if not _is_valid_number(value):
        return None
    target = float(value)  # type: ignore[arg-type]

    valid = _filter_finite_array(peer_values)
    n = int(valid.size)
    if n == 0:
        return None

    count_less = int(np.sum(valid < target))
    count_equal = int(np.sum(valid == target))
    pct = ((count_less + 0.5 * count_equal) / float(n)) * 100.0
    if lower_is_better:
        pct = 100.0 - pct

    clamped = float(np.clip(pct, 0.0, 100.0))
    return round(clamped, 2)


def compute_peer_median(
    peer_values: Sequence[float | None] | np.ndarray,
) -> float | None:
    """Compute peer cohort median excluding None/NaN/Inf values."""
    valid = _filter_finite_array(peer_values)
    if valid.size == 0:
        return None
    return round(float(np.median(valid)), 4)


def analyze_player_against_cohort(
    target: NormalizedPlayerSeason,
    cohort: Sequence[NormalizedPlayerSeason],
    metrics: Sequence[MetricDefinition] | None = None,
) -> PlayerAnalyticsResult:
    """Evaluate a target player-season record against its (league, season, position) cohort.

    Partitions `cohort` strictly to matching `(league_id, season, position_group)` active
    records (`minutes > 0`) so cross-cohort records or zero-minute players never distort
    peer denominators or medians.
    """
    metric_defs = tuple(metrics) if metrics is not None else get_metrics_for_position(target.position_group)

    partitioned_active = [
        rec
        for rec in cohort
        if rec.league_id == target.league_id
        and rec.season == target.season
        and rec.position_group == target.position_group
        and _is_valid_number(rec.minutes)
        and float(rec.minutes) > 0.0  # type: ignore[arg-type]
    ]
    peer_group_size = len(partitioned_active)
    df = build_cohort_metric_frame(partitioned_active, metric_defs)

    target_has_minutes = _is_valid_number(target.minutes) and float(target.minutes) > 0.0  # type: ignore[arg-type]

    analyzed: list[AnalyzedMetric] = []
    for metric in metric_defs:
        raw_value = getattr(target, metric.key, None)
        if raw_value is not None and not _is_valid_number(raw_value):
            raw_value = None

        comparable = compute_comparable_value(target, metric) if target_has_minutes else None
        per_90 = None if metric.is_rate else comparable

        if df.empty or metric.key not in df.columns:
            col_values = np.asarray([], dtype=np.float64)
        else:
            col_values = _filter_finite_array(df[metric.key].to_numpy(dtype=np.float64))

        percentile = (
            compute_midrank_percentile(
                comparable,
                col_values,
                lower_is_better=metric.lower_is_better,
            )
            if target_has_minutes
            else None
        )
        peer_median_comp = compute_peer_median(col_values)
        peer_median_per_90 = None if metric.is_rate else peer_median_comp

        cohort_min = round(float(np.min(col_values)), 4) if col_values.size > 0 else None
        cohort_max = round(float(np.max(col_values)), 4) if col_values.size > 0 else None

        if percentile is not None and not math.isfinite(percentile):
            percentile = None

        breakdown = MetricBreakdown(
            key=metric.key,
            label=metric.label,
            category=metric.category,
            raw_value=raw_value,
            per_90=per_90,
            percentile=percentile,
            peer_median_per_90=peer_median_per_90,
            lower_is_better=metric.lower_is_better,
            unit=metric.unit,
        )
        analyzed.append(
            AnalyzedMetric(
                breakdown=breakdown,
                comparable_value=comparable,
                peer_median_comparable=peer_median_comp,
                cohort_min=cohort_min,
                cohort_max=cohort_max,
                short_label=metric.short_label,
                in_wheel=metric.in_wheel,
                is_rate=metric.is_rate,
            )
        )

    return PlayerAnalyticsResult(
        record=target,
        peer_group_size=peer_group_size,
        metrics=tuple(analyzed),
    )
