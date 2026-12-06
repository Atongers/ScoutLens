"""K-Means role archetype clustering and validation metrics using scikit-learn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import davies_bouldin_score, silhouette_score

from app.ml.features import ScalerKind, build_cohort_feature_matrix
from app.schemas.player import NormalizedPlayerSeason, PositionGroup


@dataclass(frozen=True)
class ClusterArchetypeSummary:
    """Summary of one K-Means role cluster in the active position cohort."""

    cluster_id: int
    label: str
    size: int
    top_traits: tuple[str, ...]
    member_player_ids: tuple[int, ...]


@dataclass(frozen=True)
class ClusterValidationMetrics:
    """Unsupervised cluster quality metrics across candidate k values."""

    selected_k: int
    silhouette_score: float | None
    davies_bouldin_score: float | None
    candidate_scores: dict[int, float]


@dataclass(frozen=True)
class PlayerClusterResult:
    """Complete role clustering result for a player within their cohort."""

    available: bool
    method: Literal["kmeans"]
    scaler: ScalerKind
    random_state: int
    cohort_size: int
    player_cluster_id: int | None
    player_archetype: str | None
    player_pca_coords: tuple[float, float] | None
    validation: ClusterValidationMetrics | None
    clusters: tuple[ClusterArchetypeSummary, ...]
    caveats: tuple[str, ...]
    unavailable_reason: str | None = None


_DEFAULT_ARCHETYPE_BY_POSITION: dict[PositionGroup, str] = {
    "Attacker": "Balanced Forward",
    "Midfielder": "All-Round Midfielder",
    "Defender": "Balanced Defender",
    "Goalkeeper": "Balanced Goalkeeper",
    "Unknown": "General Outfield Profile",
}


def _derive_archetype_label(
    position_group: PositionGroup,
    top_positive_keys: Sequence[str],
) -> str:
    """Map dominant positive centroid features to an interpretable football archetype."""
    keys = set(top_positive_keys)

    if position_group == "Attacker":
        if {"goals_total", "shots_total", "shots_on"} & keys and not ({"passes_key", "assists"} & keys):
            return "Direct Goal Finisher"
        if {"passes_key", "assists", "dribbles_success"} & keys and not ({"shots_total"} & keys):
            return "Creative Wide / Link Forward"
        if {"goals_total", "passes_key", "dribbles_success"} <= keys or (
            {"goals_total", "shots_on"} & keys and {"passes_key", "assists"} & keys
        ):
            return "High-Output Complete Forward"
        if {"duels_won", "fouls_drawn", "fouls_committed"} & keys:
            return "Physical / Pressing Forward"
        return _DEFAULT_ARCHETYPE_BY_POSITION["Attacker"]

    if position_group == "Midfielder":
        if {"tackles_total", "tackles_interceptions", "duels_won"} & keys and not (
            {"goals_total", "assists", "passes_key"} & keys
        ):
            return "Ball-Winning Holding Midfielder"
        if {"passes_key", "assists", "dribbles_success"} & keys:
            return "Creative Playmaker"
        if {"passes_total", "passes_accuracy"} & keys:
            return "Tempo / Possession Controller"
        if {"goals_total", "shots_total"} & keys:
            return "Box-to-Box Attacking Midfielder"
        return _DEFAULT_ARCHETYPE_BY_POSITION["Midfielder"]

    if position_group == "Defender":
        if {"passes_total", "passes_accuracy", "passes_key", "assists"} & keys:
            return "Ball-Playing Defender"
        if {"tackles_total", "tackles_interceptions", "tackles_blocks", "duels_won"} & keys:
            return "Front-Foot Stopper"
        if {"fouls_committed", "cards_yellow", "dribbles_past"} & keys:
            return "Aggressive / High-Engagement Defender"
        return _DEFAULT_ARCHETYPE_BY_POSITION["Defender"]

    if position_group == "Goalkeeper":
        if {"saves", "penalty_saved"} & keys:
            return "Shot-Stopping Goalkeeper"
        if {"passes_total", "passes_accuracy"} & keys:
            return "Distribution-Focused Goalkeeper"
        return _DEFAULT_ARCHETYPE_BY_POSITION["Goalkeeper"]

    return _DEFAULT_ARCHETYPE_BY_POSITION["Unknown"]


def cluster_player_cohort(
    target: NormalizedPlayerSeason,
    cohort: Sequence[NormalizedPlayerSeason],
    *,
    scaler: ScalerKind = "standard",
    random_state: int = 42,
    max_k: int = 4,
) -> PlayerClusterResult:
    """Cluster a position cohort with K-Means and return the player's role archetype."""
    if target.minutes is None or target.minutes <= 0:
        return PlayerClusterResult(
            available=False,
            method="kmeans",
            scaler=scaler,
            random_state=random_state,
            cohort_size=0,
            player_cluster_id=None,
            player_archetype=None,
            player_pca_coords=None,
            validation=None,
            clusters=(),
            caveats=(),
            unavailable_reason="Player has 0 recorded minutes; role clustering is unavailable.",
        )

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
    n = len(matrix.records)
    d = len(matrix.feature_keys)
    unique_rows = int(np.unique(np.round(matrix.scaled_matrix, 6), axis=0).shape[0]) if n > 0 and d > 0 else 0

    if target_idx is None or n < 4 or d < 2 or unique_rows < 3:
        return PlayerClusterResult(
            available=False,
            method="kmeans",
            scaler=scaler,
            random_state=random_state,
            cohort_size=n,
            player_cluster_id=None,
            player_archetype=None,
            player_pca_coords=None,
            validation=None,
            clusters=(),
            caveats=(),
            unavailable_reason=(
                f"Role clustering requires at least 4 active {target.position_group}s "
                f"with distinct feature profiles (cohort has {n})."
            ),
        )

    k_upper = min(max_k, n - 1, unique_rows - 1)
    if k_upper < 2:
        return PlayerClusterResult(
            available=False,
            method="kmeans",
            scaler=scaler,
            random_state=random_state,
            cohort_size=n,
            player_cluster_id=None,
            player_archetype=None,
            player_pca_coords=None,
            validation=None,
            clusters=(),
            caveats=(),
            unavailable_reason="Insufficient distinct profiles to partition cohort into >=2 clusters.",
        )

    best_k = 2
    best_sil = -2.0
    best_db: float | None = None
    best_labels: np.ndarray | None = None
    best_centers: np.ndarray | None = None
    candidate_scores: dict[int, float] = {}

    for k in range(2, k_upper + 1):
        model = KMeans(n_clusters=k, random_state=random_state, n_init=10)
        labels = model.fit_predict(matrix.scaled_matrix)
        unique_label_count = len(set(int(lbl) for lbl in labels))
        if unique_label_count < 2 or unique_label_count >= n:
            continue
        sil = float(silhouette_score(matrix.scaled_matrix, labels))
        db = float(davies_bouldin_score(matrix.scaled_matrix, labels))
        candidate_scores[k] = round(sil, 4)
        if sil > best_sil + 1e-6:
            best_sil = sil
            best_db = db
            best_k = k
            best_labels = labels
            best_centers = model.cluster_centers_

    if best_labels is None or best_centers is None:
        return PlayerClusterResult(
            available=False,
            method="kmeans",
            scaler=scaler,
            random_state=random_state,
            cohort_size=n,
            player_cluster_id=None,
            player_archetype=None,
            player_pca_coords=None,
            validation=None,
            clusters=(),
            caveats=(),
            unavailable_reason="Unable to form valid non-degenerate clusters for this cohort.",
        )

    # Canonicalize cluster ordering deterministically by (-size, min_player_id)
    grouped_indices: dict[int, list[int]] = {}
    for row_idx, raw_lbl in enumerate(best_labels):
        grouped_indices.setdefault(int(raw_lbl), []).append(row_idx)

    sorted_raw_clusters = sorted(
        grouped_indices.items(),
        key=lambda item: (
            -len(item[1]),
            min(matrix.records[i].player_id for i in item[1]),
        ),
    )

    label_remap: dict[int, int] = {}
    summaries: list[ClusterArchetypeSummary] = []
    used_labels: dict[str, int] = {}

    for new_id, (raw_id, member_indices) in enumerate(sorted_raw_clusters):
        label_remap[raw_id] = new_id
        centroid = best_centers[raw_id]
        top_pos_indices = [
            int(col_idx)
            for col_idx in np.argsort(-centroid, kind="mergesort")
            if centroid[int(col_idx)] > 0.15
        ]
        if not top_pos_indices:
            top_pos_indices = [int(np.argmax(np.abs(centroid)))]

        top_keys = [matrix.feature_keys[col_idx] for col_idx in top_pos_indices[:3]]
        top_traits = tuple(
            f"{'High' if centroid[col_idx] >= 0 else 'Low'} {matrix.feature_labels[matrix.feature_keys[col_idx]]}"
            for col_idx in top_pos_indices[:3]
        )

        base_label = _derive_archetype_label(target.position_group, top_keys)
        count = used_labels.get(base_label, 0) + 1
        used_labels[base_label] = count
        final_label = base_label if count == 1 else f"{base_label} ({count})"

        member_ids = tuple(sorted(matrix.records[i].player_id for i in member_indices))
        summaries.append(
            ClusterArchetypeSummary(
                cluster_id=new_id,
                label=final_label,
                size=len(member_indices),
                top_traits=top_traits,
                member_player_ids=member_ids,
            )
        )

    player_cluster_id = label_remap[int(best_labels[target_idx])]
    player_archetype = summaries[player_cluster_id].label

    pca_coords: tuple[float, float] | None = None
    if n >= 2 and d >= 2:
        pca = PCA(n_components=2, random_state=random_state)
        projected = pca.fit_transform(matrix.scaled_matrix)
        px, py = projected[target_idx]
        if np.isfinite(px) and np.isfinite(py):
            pca_coords = (round(float(px), 4), round(float(py), 4))

    caveats: list[str] = [
        "Role archetypes are unsupervised statistical groupings within the active league/position cohort, not fixed tactical labels."
    ]
    if n < 15:
        caveats.append(
            f"Small cohort ({n} active {target.position_group}s); cluster boundaries can shift as more players are ingested."
        )

    return PlayerClusterResult(
        available=True,
        method="kmeans",
        scaler=scaler,
        random_state=random_state,
        cohort_size=n,
        player_cluster_id=player_cluster_id,
        player_archetype=player_archetype,
        player_pca_coords=pca_coords,
        validation=ClusterValidationMetrics(
            selected_k=best_k,
            silhouette_score=round(best_sil, 4),
            davies_bouldin_score=round(best_db, 4) if best_db is not None else None,
            candidate_scores=candidate_scores,
        ),
        clusters=tuple(summaries),
        caveats=tuple(caveats),
        unavailable_reason=None,
    )
