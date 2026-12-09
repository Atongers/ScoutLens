"""Clean-room rule-based Hidden Gem Score v0.1 engine and sensitivity guardrails."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from app.analytics.per90 import _is_valid_number
from app.analytics.percentiles import (
    AnalyzedMetric,
    PlayerAnalyticsResult,
    compute_midrank_percentile,
)
from app.schemas.player import NormalizedPlayerSeason, PositionGroup, ReliabilityMetadata

HIDDEN_GEM_VERSION = "v0.1-no-market"
DEFAULT_DISCLAIMER = (
    "Analytical scouting signal only — market value is excluded in v0.1-no-market; "
    "not a transfer guarantee or financial valuation."
)

HiddenGemSignalTier = Literal["strong_signal", "watch_list", "neutral", "unavailable"]
HiddenGemConfidence = Literal["high", "medium", "low", "unavailable"]
ComponentKey = Literal["performance", "efficiency", "development"]

_COMPONENT_ORDER: tuple[ComponentKey, ...] = ("performance", "efficiency", "development")
_COMPONENT_LABELS: dict[ComponentKey, str] = {
    "performance": "Performance",
    "efficiency": "Efficiency",
    "development": "Development",
}

BASE_COMPONENT_WEIGHTS: dict[PositionGroup, dict[ComponentKey, float]] = {
    "Attacker": {"performance": 0.55, "efficiency": 0.25, "development": 0.20},
    "Midfielder": {"performance": 0.55, "efficiency": 0.25, "development": 0.20},
    "Defender": {"performance": 0.55, "efficiency": 0.25, "development": 0.20},
    "Unknown": {"performance": 0.55, "efficiency": 0.25, "development": 0.20},
    "Goalkeeper": {"performance": 0.60, "efficiency": 0.25, "development": 0.15},
}

PERFORMANCE_METRIC_WEIGHTS: dict[PositionGroup, dict[str, float]] = {
    "Attacker": {
        "goals_total": 0.24,
        "assists": 0.16,
        "shots_on": 0.15,
        "shots_total": 0.10,
        "passes_key": 0.15,
        "dribbles_success": 0.12,
        "fouls_committed": 0.08,
    },
    "Midfielder": {
        "passes_key": 0.20,
        "passes_total": 0.14,
        "assists": 0.16,
        "goals_total": 0.12,
        "dribbles_success": 0.12,
        "tackles_total": 0.13,
        "tackles_interceptions": 0.13,
    },
    "Defender": {
        "tackles_total": 0.20,
        "tackles_interceptions": 0.20,
        "tackles_blocks": 0.14,
        "duels_won": 0.16,
        "dribbles_past": 0.14,
        "passes_total": 0.10,
        "fouls_committed": 0.06,
    },
    "Goalkeeper": {
        "saves": 0.35,
        "goals_conceded": 0.35,
        "penalty_saved": 0.15,
        "passes_total": 0.15,
    },
    "Unknown": {
        "goals_total": 0.18,
        "assists": 0.16,
        "shots_total": 0.14,
        "passes_total": 0.16,
        "tackles_total": 0.18,
        "duels_won": 0.18,
    },
}

EFFICIENCY_METRIC_WEIGHTS: dict[PositionGroup, dict[str, float]] = {
    "Attacker": {
        "goal_conversion": 0.25,
        "shot_accuracy": 0.25,
        "dribble_success_rate": 0.20,
        "passes_accuracy": 0.15,
        "rating": 0.15,
    },
    "Midfielder": {
        "passes_accuracy": 0.30,
        "duel_win_rate": 0.25,
        "dribble_success_rate": 0.20,
        "rating": 0.25,
    },
    "Defender": {
        "duel_win_rate": 0.35,
        "passes_accuracy": 0.35,
        "rating": 0.30,
    },
    "Goalkeeper": {
        "passes_accuracy": 0.40,
        "duel_win_rate": 0.15,
        "rating": 0.45,
    },
    "Unknown": {
        "passes_accuracy": 0.35,
        "duel_win_rate": 0.35,
        "rating": 0.30,
    },
}

_SIGNAL_LABELS: dict[HiddenGemSignalTier, str] = {
    "strong_signal": "Strong Scouting Signal",
    "watch_list": "Worth Monitoring",
    "neutral": "Baseline / Developing",
    "unavailable": "Unavailable",
}


@dataclass(frozen=True)
class ComponentResult:
    """Internal result for one Hidden Gem scoring component."""

    key: ComponentKey
    label: str
    score: float | None
    base_weight: float
    effective_weight: float
    available: bool
    summary: str


@dataclass(frozen=True)
class HiddenGemResult:
    """Complete clean-room Hidden Gem Score v0.1 assessment."""

    version: str
    score: float | None
    signal_tier: HiddenGemSignalTier
    signal_label: str
    confidence: HiddenGemConfidence
    market_value_included: bool
    position_group: PositionGroup
    data_coverage: float
    sample_tier: str
    components: tuple[ComponentResult, ...]
    highlights: tuple[str, ...]
    warnings: tuple[str, ...]
    disclaimer: str


@dataclass(frozen=True)
class SensitivityScenarioResult:
    """Single weight-perturbation scenario output."""

    name: str
    weights: dict[str, float]
    score: float
    delta_from_baseline: float
    signal_tier: HiddenGemSignalTier


@dataclass(frozen=True)
class SensitivityResult:
    """Summary of weight sensitivity across +/- delta perturbations."""

    perturbation_delta: float
    baseline_score: float | None
    min_score: float | None
    max_score: float | None
    max_abs_delta: float | None
    tier_stable: bool
    scenarios: tuple[SensitivityScenarioResult, ...]


@dataclass(frozen=True)
class CohortStabilityReport:
    """Cohort-level rank stability metrics across weight perturbations."""

    cohort_size: int
    scored_players: int
    max_rank_shift: int
    min_spearman_rho: float | None
    tier_flip_rate: float


def classify_signal_tier(score: float | None) -> HiddenGemSignalTier:
    """Map numeric Hidden Gem score [0, 100] to discrete scouting signal tier."""
    if score is None or not _is_valid_number(score):
        return "unavailable"
    if score >= 80.0:
        return "strong_signal"
    if score >= 65.0:
        return "watch_list"
    return "neutral"


def _compute_ratio_pct(numerator: int | float | None, denominator: int | float | None) -> float | None:
    """Compute bounded percentage (numerator / denominator) * 100 without zero coercion.

    Preserves observed 0 numerator as 0.0 when denominator > 0; returns None whenever
    either value is missing/non-finite or denominator <= 0.
    """
    if not _is_valid_number(numerator) or not _is_valid_number(denominator):
        return None
    den = float(denominator)  # type: ignore[arg-type]
    if den <= 0.0:
        return None
    pct = (float(numerator) / den) * 100.0  # type: ignore[arg-type]
    return round(float(np.clip(pct, 0.0, 100.0)), 4)


def _extract_efficiency_value(record: NormalizedPlayerSeason, metric_key: str) -> float | None:
    """Extract a derived efficiency ratio or rate metric from a player-season record."""
    if metric_key == "goal_conversion":
        return _compute_ratio_pct(record.goals_total, record.shots_total)
    if metric_key == "shot_accuracy":
        return _compute_ratio_pct(record.shots_on, record.shots_total)
    if metric_key == "dribble_success_rate":
        return _compute_ratio_pct(record.dribbles_success, record.dribbles_attempts)
    if metric_key == "duel_win_rate":
        return _compute_ratio_pct(record.duels_won, record.duels_total)
    if metric_key == "passes_accuracy":
        return float(record.passes_accuracy) if _is_valid_number(record.passes_accuracy) else None
    if metric_key == "rating":
        return float(record.rating) if _is_valid_number(record.rating) else None
    return None


def compute_age_upside_score(age: int | None, position_group: PositionGroup) -> float | None:
    """Compute age-based development upside score [15, 95] with +2y shift for goalkeepers."""
    if not _is_valid_number(age):
        return None
    age_val = float(age)  # type: ignore[arg-type]
    if age_val <= 0.0:
        return None

    effective_age = age_val - 2.0 if position_group == "Goalkeeper" else age_val
    if effective_age <= 20.0:
        return 95.0
    if effective_age <= 22.0:
        return 88.0
    if effective_age <= 24.0:
        return 78.0
    if effective_age <= 26.0:
        return 64.0
    if effective_age <= 28.0:
        return 48.0
    if effective_age <= 30.0:
        return 34.0
    return round(max(15.0, 30.0 - (effective_age - 30.0) * 3.0), 2)


def compute_performance_component_score(
    analytics: PlayerAnalyticsResult,
) -> tuple[float | None, list[tuple[str, str, float, float]], str]:
    """Compute weighted peer-percentile performance component and top metric drivers."""
    position = analytics.record.position_group
    weights_map = PERFORMANCE_METRIC_WEIGHTS.get(position, PERFORMANCE_METRIC_WEIGHTS["Unknown"])
    by_key: dict[str, AnalyzedMetric] = {m.breakdown.key: m for m in analytics.metrics}

    available_items: list[tuple[str, str, float, float]] = []
    for key, weight in weights_map.items():
        metric = by_key.get(key)
        if metric is None or not _is_valid_number(metric.breakdown.percentile):
            continue
        pct = float(metric.breakdown.percentile)  # type: ignore[arg-type]
        available_items.append((key, metric.breakdown.label, pct, weight))

    if len(available_items) < 2:
        return None, available_items, "Fewer than 2 role performance percentiles available."

    total_weight = sum(item[3] for item in available_items)
    if total_weight <= 0.0:
        return None, available_items, "No positive metric weights available."

    weighted_sum = sum(item[2] * (item[3] / total_weight) for item in available_items)
    score = round(float(np.clip(weighted_sum, 0.0, 100.0)), 1)

    top_sorted = sorted(available_items, key=lambda item: item[2], reverse=True)
    top_text = ", ".join(f"{item[1]} ({item[2]:.0f}th)" for item in top_sorted[:2])
    summary = (
        f"Weighted across {len(available_items)} {position} percentiles; led by {top_text}."
    )
    return score, available_items, summary


def _compute_efficiency_component(
    target: NormalizedPlayerSeason,
    cohort: Sequence[NormalizedPlayerSeason],
) -> tuple[float | None, list[tuple[str, float]], str]:
    """Compute efficiency component by ranking conversion/accuracy/rating vs active peers."""
    position = target.position_group
    weights_map = EFFICIENCY_METRIC_WEIGHTS.get(position, EFFICIENCY_METRIC_WEIGHTS["Unknown"])

    active_cohort = [
        rec
        for rec in cohort
        if rec.league_id == target.league_id
        and rec.season == target.season
        and rec.position_group == position
        and _is_valid_number(rec.minutes)
        and float(rec.minutes) > 0.0  # type: ignore[arg-type]
    ]

    metric_labels = {
        "goal_conversion": "Goal Conversion",
        "shot_accuracy": "Shot Accuracy",
        "dribble_success_rate": "Dribble Success",
        "duel_win_rate": "Duel Win Rate",
        "passes_accuracy": "Pass Accuracy",
        "rating": "Match Rating",
    }

    available_items: list[tuple[str, str, float, float]] = []
    for key, weight in weights_map.items():
        target_val = _extract_efficiency_value(target, key)
        if target_val is None:
            continue
        cohort_vals = [_extract_efficiency_value(peer, key) for peer in active_cohort]
        pct = compute_midrank_percentile(target_val, cohort_vals, lower_is_better=False)
        if pct is None:
            continue
        available_items.append((key, metric_labels.get(key, key), pct, weight))

    if not available_items:
        return None, [], "No efficiency ratios or match rating reported for this stint."

    total_weight = sum(item[3] for item in available_items)
    weighted_sum = sum(item[2] * (item[3] / total_weight) for item in available_items)
    score = round(float(np.clip(weighted_sum, 0.0, 100.0)), 1)

    best = max(available_items, key=lambda item: item[2])
    summary = (
        f"Based on {len(available_items)} efficiency indicator"
        f"{'' if len(available_items) == 1 else 's'} (best: {best[1]} at {best[2]:.0f}th)."
    )
    return score, [(item[0], item[2]) for item in available_items], summary


def _compute_development_component(
    target: NormalizedPlayerSeason,
    *,
    current_perf_score: float | None,
    prior_perf_score: float | None,
) -> tuple[float | None, bool, str]:
    """Compute age upside and optional cross-season performance progression score."""
    age_score = compute_age_upside_score(target.age, target.position_group)
    trend_score: float | None = None
    delta_perf: float | None = None
    if current_perf_score is not None and prior_perf_score is not None:
        delta_perf = current_perf_score - prior_perf_score
        trend_score = round(float(np.clip(50.0 + delta_perf * 1.5, 0.0, 100.0)), 1)

    if age_score is not None and trend_score is not None:
        combined = round(float(np.clip(0.60 * age_score + 0.40 * trend_score, 0.0, 100.0)), 1)
        direction = "+" if (delta_perf or 0.0) >= 0.0 else ""
        return (
            combined,
            False,
            f"Age {target.age} upside ({age_score:.0f}) + season progression ({direction}{delta_perf:.1f} perf pts).",
        )
    if age_score is not None:
        return (
            round(age_score, 1),
            True,
            f"Age {target.age} profile ({age_score:.0f}); single-season age-only estimate.",
        )
    if trend_score is not None:
        direction = "+" if (delta_perf or 0.0) >= 0.0 else ""
        return (
            trend_score,
            False,
            f"Season progression only ({direction}{delta_perf:.1f} perf pts; age unavailable).",
        )
    return None, False, "Player age and prior-season trend are both unavailable."


def _normalize_active_weights(
    base_weights: dict[ComponentKey, float],
    active_keys: Sequence[ComponentKey],
) -> dict[ComponentKey, float]:
    """Re-normalize base component weights across active keys so sum == 1.0."""
    raw_total = sum(base_weights[k] for k in active_keys)
    if raw_total <= 0.0 or not active_keys:
        return {}
    normalized: dict[ComponentKey, float] = {}
    running = 0.0
    for idx, key in enumerate(active_keys):
        if idx == len(active_keys) - 1:
            normalized[key] = round(max(0.0, 1.0 - running), 4)
        else:
            val = round(base_weights[key] / raw_total, 4)
            normalized[key] = val
            running += val
    return normalized


def evaluate_hidden_gem(
    target: NormalizedPlayerSeason,
    analytics: PlayerAnalyticsResult,
    cohort: Sequence[NormalizedPlayerSeason],
    reliability: ReliabilityMetadata,
    *,
    prior_performance_score: float | None = None,
) -> HiddenGemResult:
    """Evaluate transparent rule-based Hidden Gem Score v0.1 for one player stint."""
    position = target.position_group
    base_weights = BASE_COMPONENT_WEIGHTS.get(position, BASE_COMPONENT_WEIGHTS["Unknown"])
    warnings: list[str] = []
    highlights: list[str] = []

    if reliability.sample_tier == "zero_minutes" or target.minutes is None or target.minutes <= 0:
        zero_components = tuple(
            ComponentResult(
                key=key,
                label=_COMPONENT_LABELS[key],
                score=None,
                base_weight=base_weights[key],
                effective_weight=0.0,
                available=False,
                summary="Unavailable for 0-minute appearances.",
            )
            for key in _COMPONENT_ORDER
        )
        warnings.append("Hidden Gem Score is unavailable because 0 minutes are recorded.")
        return HiddenGemResult(
            version=HIDDEN_GEM_VERSION,
            score=None,
            signal_tier="unavailable",
            signal_label=_SIGNAL_LABELS["unavailable"],
            confidence="unavailable",
            market_value_included=False,
            position_group=position,
            data_coverage=reliability.completeness_ratio,
            sample_tier=reliability.sample_tier,
            components=zero_components,
            highlights=(),
            warnings=tuple(warnings),
            disclaimer=DEFAULT_DISCLAIMER,
        )

    perf_score, perf_drivers, perf_summary = compute_performance_component_score(analytics)
    eff_score, eff_drivers, eff_summary = _compute_efficiency_component(target, cohort)
    dev_score, age_only_dev, dev_summary = _compute_development_component(
        target,
        current_perf_score=perf_score,
        prior_perf_score=prior_performance_score,
    )

    raw_scores: dict[ComponentKey, float | None] = {
        "performance": perf_score,
        "efficiency": eff_score,
        "development": dev_score,
    }
    summaries: dict[ComponentKey, str] = {
        "performance": perf_summary,
        "efficiency": eff_summary,
        "development": dev_summary,
    }

    active_keys = [key for key in _COMPONENT_ORDER if raw_scores[key] is not None]
    if len(active_keys) < 2:
        unavailable_components = tuple(
            ComponentResult(
                key=key,
                label=_COMPONENT_LABELS[key],
                score=raw_scores[key],
                base_weight=base_weights[key],
                effective_weight=0.0,
                available=raw_scores[key] is not None,
                summary=summaries[key],
            )
            for key in _COMPONENT_ORDER
        )
        warnings.append(
            "Insufficient non-missing components (at least 2 required) to compute Hidden Gem Score."
        )
        return HiddenGemResult(
            version=HIDDEN_GEM_VERSION,
            score=None,
            signal_tier="unavailable",
            signal_label=_SIGNAL_LABELS["unavailable"],
            confidence="unavailable",
            market_value_included=False,
            position_group=position,
            data_coverage=reliability.completeness_ratio,
            sample_tier=reliability.sample_tier,
            components=unavailable_components,
            highlights=(),
            warnings=tuple(warnings),
            disclaimer=DEFAULT_DISCLAIMER,
        )

    effective_weights = _normalize_active_weights(base_weights, active_keys)
    composite_raw = sum(
        float(raw_scores[key]) * effective_weights[key]  # type: ignore[arg-type]
        for key in active_keys
    )
    score = round(float(np.clip(composite_raw, 0.0, 100.0)), 1)
    if not math.isfinite(score):
        score = None

    signal_tier = classify_signal_tier(score)

    if score is None:
        confidence: HiddenGemConfidence = "unavailable"
    elif (
        reliability.sample_tier == "very_small_sample"
        or reliability.peer_group_size < 5
        or reliability.completeness_ratio < 0.55
    ):
        confidence = "low"
    elif (
        reliability.sample_tier == "small_sample"
        or reliability.completeness_ratio < 0.75
        or len(active_keys) < 3
    ):
        confidence = "medium"
    else:
        confidence = "high"

    if reliability.sample_tier == "very_small_sample":
        warnings.append(
            f"Very small sample ({target.minutes} mins): per-90 rates and Hidden Gem Score can fluctuate sharply."
        )
    elif reliability.sample_tier == "small_sample":
        warnings.append(
            f"Small sample ({target.minutes} mins < 900): treat high or low signals cautiously."
        )
    if reliability.peer_group_size < 5:
        warnings.append(
            f"Small peer group ({reliability.peer_group_size} active {position}s): percentile resolution is coarse."
        )
    if reliability.completeness_ratio < 0.75:
        warnings.append(
            f"Partial stat coverage ({round(reliability.completeness_ratio * 100)}%): missing metrics excluded without zero-fill."
        )
    if age_only_dev:
        warnings.append("Development uses age profile only because no prior active season is cached.")
    if len(active_keys) < 3:
        missing_comp = [k for k in _COMPONENT_ORDER if k not in active_keys]
        warnings.append(
            f"Missing component(s) ({', '.join(missing_comp)}); remaining weights re-normalized to 100%."
        )

    if perf_drivers:
        top_driver = max(perf_drivers, key=lambda item: item[2])
        highlights.append(
            f"Standout {position.lower()} output in {top_driver[1]} ({top_driver[2]:.0f}th percentile)."
        )
    if eff_score is not None and eff_drivers:
        highlights.append(f"Efficiency score {eff_score:.1f}/100 across {len(eff_drivers)} ratio metrics.")
    if dev_score is not None and target.age is not None and target.age <= 24:
        highlights.append(f"Age {target.age} provides strong multi-year development upside.")

    components = tuple(
        ComponentResult(
            key=key,
            label=_COMPONENT_LABELS[key],
            score=raw_scores[key],
            base_weight=base_weights[key],
            effective_weight=effective_weights.get(key, 0.0),
            available=key in effective_weights,
            summary=summaries[key],
        )
        for key in _COMPONENT_ORDER
    )

    return HiddenGemResult(
        version=HIDDEN_GEM_VERSION,
        score=score,
        signal_tier=signal_tier,
        signal_label=_SIGNAL_LABELS[signal_tier],
        confidence=confidence,
        market_value_included=False,
        position_group=position,
        data_coverage=reliability.completeness_ratio,
        sample_tier=reliability.sample_tier,
        components=components,
        highlights=tuple(highlights),
        warnings=tuple(warnings),
        disclaimer=DEFAULT_DISCLAIMER,
    )


def run_sensitivity_analysis(
    assessment: HiddenGemResult,
    *,
    delta: float = 0.05,
) -> SensitivityResult:
    """Perturb each active component weight by +/- delta and measure score & tier stability."""
    active = [comp for comp in assessment.components if comp.available and comp.score is not None]
    if assessment.score is None or len(active) < 2:
        return SensitivityResult(
            perturbation_delta=delta,
            baseline_score=None,
            min_score=None,
            max_score=None,
            max_abs_delta=None,
            tier_stable=True,
            scenarios=(),
        )

    baseline_score = float(assessment.score)
    baseline_tier = assessment.signal_tier
    base_active_weights = {comp.key: comp.effective_weight for comp in active}
    scores_by_key = {comp.key: float(comp.score) for comp in active}  # type: ignore[arg-type]

    scenarios: list[SensitivityScenarioResult] = []
    for target_comp in active:
        for sign, tag in ((1.0, "plus"), (-1.0, "minus")):
            target_key = target_comp.key
            perturbed_target = float(
                np.clip(base_active_weights[target_key] + sign * delta, 0.05, 0.90)
            )
            remaining_mass = 1.0 - perturbed_target
            other_keys = [comp.key for comp in active if comp.key != target_key]
            other_base_sum = sum(base_active_weights[k] for k in other_keys)

            scenario_weights: dict[str, float] = {}
            for k in other_keys:
                if other_base_sum > 0.0:
                    scenario_weights[k] = round(
                        (base_active_weights[k] / other_base_sum) * remaining_mass, 4
                    )
                else:
                    scenario_weights[k] = round(remaining_mass / len(other_keys), 4)
            scenario_weights[target_key] = round(1.0 - sum(scenario_weights.values()), 4)

            scen_score = round(
                float(
                    np.clip(
                        sum(scores_by_key[k] * w for k, w in scenario_weights.items()),  # type: ignore[index]
                        0.0,
                        100.0,
                    )
                ),
                1,
            )
            scenarios.append(
                SensitivityScenarioResult(
                    name=f"{target_key}_{tag}_{int(round(delta * 100))}pct",
                    weights=scenario_weights,
                    score=scen_score,
                    delta_from_baseline=round(scen_score - baseline_score, 1),
                    signal_tier=classify_signal_tier(scen_score),
                )
            )

    all_scores = [baseline_score, *[s.score for s in scenarios]]
    min_score = min(all_scores)
    max_score = max(all_scores)
    max_abs_delta = round(max(abs(s.delta_from_baseline) for s in scenarios), 1)
    tier_stable = all(s.signal_tier == baseline_tier for s in scenarios)

    return SensitivityResult(
        perturbation_delta=delta,
        baseline_score=baseline_score,
        min_score=min_score,
        max_score=max_score,
        max_abs_delta=max_abs_delta,
        tier_stable=tier_stable,
        scenarios=tuple(scenarios),
    )


def _spearman_rank_corr(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Compute Spearman rank correlation using pure NumPy average-rank transformation."""
    if len(xs) < 2 or len(xs) != len(ys):
        return None

    def _avg_ranks(vals: Sequence[float]) -> np.ndarray:
        arr = np.asarray(vals, dtype=np.float64)
        order = np.argsort(arr, kind="mergesort")
        ranks = np.empty_like(arr, dtype=np.float64)
        n = len(arr)
        i = 0
        while i < n:
            j = i + 1
            while j < n and arr[order[j]] == arr[order[i]]:
                j += 1
            avg_rank = 0.5 * (i + j - 1) + 1.0
            for k in range(i, j):
                ranks[order[k]] = avg_rank
            i = j
        return ranks

    rx = _avg_ranks(xs)
    ry = _avg_ranks(ys)
    rx_centered = rx - np.mean(rx)
    ry_centered = ry - np.mean(ry)
    denom = float(np.sqrt(np.sum(rx_centered**2) * np.sum(ry_centered**2)))
    if denom <= 1e-12:
        return 1.0
    return round(float(np.clip(np.sum(rx_centered * ry_centered) / denom, -1.0, 1.0)), 4)


def analyze_cohort_rank_stability(
    records: Sequence[NormalizedPlayerSeason],
    *,
    delta: float = 0.05,
    prior_scores_by_player: dict[int, float] | None = None,
) -> CohortStabilityReport:
    """Evaluate Hidden Gem ranking stability across a same-cohort batch of players."""
    from app.analytics.percentiles import analyze_player_against_cohort
    from app.validation.pipeline import build_reliability_metadata

    baseline_scores: list[float] = []
    baseline_tiers: list[HiddenGemSignalTier] = []
    scenario_scores_map: dict[str, list[float]] = {}
    scenario_tiers_map: dict[str, list[HiddenGemSignalTier]] = {}

    for rec in records:
        analytics = analyze_player_against_cohort(rec, records)
        reliability = build_reliability_metadata(
            rec,
            is_cached=True,
            peer_group_size=analytics.peer_group_size,
        )
        prior_perf = (
            prior_scores_by_player.get(rec.player_id)
            if prior_scores_by_player is not None
            else None
        )
        assessment = evaluate_hidden_gem(
            rec,
            analytics,
            records,
            reliability,
            prior_performance_score=prior_perf,
        )
        if assessment.score is None:
            continue
        sens = run_sensitivity_analysis(assessment, delta=delta)
        baseline_scores.append(assessment.score)
        baseline_tiers.append(assessment.signal_tier)
        for scen in sens.scenarios:
            scenario_scores_map.setdefault(scen.name, []).append(scen.score)
            scenario_tiers_map.setdefault(scen.name, []).append(scen.signal_tier)

    scored_n = len(baseline_scores)
    if scored_n < 2:
        return CohortStabilityReport(
            cohort_size=len(records),
            scored_players=scored_n,
            max_rank_shift=0,
            min_spearman_rho=None,
            tier_flip_rate=0.0,
        )

    base_order = np.argsort(-np.asarray(baseline_scores, dtype=np.float64), kind="mergesort")
    base_ranks = np.empty(scored_n, dtype=int)
    for pos, idx in enumerate(base_order):
        base_ranks[idx] = pos

    max_shift = 0
    rhos: list[float] = []
    flips = 0
    total_checks = 0

    for scen_name, scen_scores in scenario_scores_map.items():
        if len(scen_scores) != scored_n:
            continue
        rho = _spearman_rank_corr(baseline_scores, scen_scores)
        if rho is not None:
            rhos.append(rho)
        scen_order = np.argsort(-np.asarray(scen_scores, dtype=np.float64), kind="mergesort")
        scen_ranks = np.empty(scored_n, dtype=int)
        for pos, idx in enumerate(scen_order):
            scen_ranks[idx] = pos
        max_shift = max(max_shift, int(np.max(np.abs(base_ranks - scen_ranks))))

        scen_tiers = scenario_tiers_map[scen_name]
        flips += sum(1 for b, s in zip(baseline_tiers, scen_tiers, strict=True) if b != s)
        total_checks += scored_n

    return CohortStabilityReport(
        cohort_size=len(records),
        scored_players=scored_n,
        max_rank_shift=max_shift,
        min_spearman_rho=min(rhos) if rhos else None,
        tier_flip_rate=round(flips / total_checks, 4) if total_checks > 0 else 0.0,
    )
