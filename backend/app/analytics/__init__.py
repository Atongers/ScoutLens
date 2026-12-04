"""Clean-room per-90 and peer-group percentile analytics for ScoutLens."""

from app.analytics.hidden_gem import (
    BASE_COMPONENT_WEIGHTS,
    EFFICIENCY_METRIC_WEIGHTS,
    HIDDEN_GEM_VERSION,
    PERFORMANCE_METRIC_WEIGHTS,
    CohortStabilityReport,
    ComponentResult,
    HiddenGemResult,
    SensitivityResult,
    SensitivityScenarioResult,
    analyze_cohort_rank_stability,
    classify_signal_tier,
    compute_age_upside_score,
    compute_performance_component_score,
    evaluate_hidden_gem,
    run_sensitivity_analysis,
)
from app.analytics.metrics import (
    ROLE_METRICS,
    MetricDefinition,
    get_metrics_for_position,
)
from app.analytics.per90 import (
    build_cohort_metric_frame,
    compute_comparable_value,
    compute_per_90,
)
from app.analytics.percentiles import (
    AnalyzedMetric,
    PlayerAnalyticsResult,
    analyze_player_against_cohort,
    compute_midrank_percentile,
    compute_peer_median,
)

__all__ = [
    "AnalyzedMetric",
    "BASE_COMPONENT_WEIGHTS",
    "CohortStabilityReport",
    "ComponentResult",
    "EFFICIENCY_METRIC_WEIGHTS",
    "HIDDEN_GEM_VERSION",
    "HiddenGemResult",
    "MetricDefinition",
    "PERFORMANCE_METRIC_WEIGHTS",
    "PlayerAnalyticsResult",
    "ROLE_METRICS",
    "SensitivityResult",
    "SensitivityScenarioResult",
    "analyze_cohort_rank_stability",
    "analyze_player_against_cohort",
    "build_cohort_metric_frame",
    "classify_signal_tier",
    "compute_age_upside_score",
    "compute_comparable_value",
    "compute_midrank_percentile",
    "compute_peer_median",
    "compute_per_90",
    "compute_performance_component_score",
    "evaluate_hidden_gem",
    "get_metrics_for_position",
    "run_sensitivity_analysis",
]
