"""Phase 4 ML exploration modules: feature scaling, Cosine/KNN similarity, and K-Means clustering."""

from app.ml.clustering import (
    ClusterArchetypeSummary,
    ClusterValidationMetrics,
    PlayerClusterResult,
    cluster_player_cohort,
)
from app.ml.features import (
    CohortFeatureMatrix,
    ScalerKind,
    build_cohort_feature_matrix,
)
from app.ml.similarity import (
    SimilarityAnalysisResult,
    SimilarPlayerMatch,
    find_similar_players,
)

__all__ = [
    "ClusterArchetypeSummary",
    "ClusterValidationMetrics",
    "CohortFeatureMatrix",
    "PlayerClusterResult",
    "ScalerKind",
    "SimilarPlayerMatch",
    "SimilarityAnalysisResult",
    "build_cohort_feature_matrix",
    "cluster_player_cohort",
    "find_similar_players",
]
