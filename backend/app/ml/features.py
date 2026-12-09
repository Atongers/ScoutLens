"""Feature engineering and scaling pipeline for Phase 4 similarity and clustering."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import RobustScaler, StandardScaler

from app.analytics.metrics import MetricDefinition, get_metrics_for_position
from app.analytics.per90 import _is_valid_number, compute_comparable_value
from app.schemas.player import NormalizedPlayerSeason, PositionGroup

ScalerKind = Literal["standard", "robust"]


@dataclass(frozen=True)
class CohortFeatureMatrix:
    """Scaled feature matrix for active players in a single (league, season, position) cohort."""

    position_group: PositionGroup
    league_id: int
    season: int
    scaler_kind: ScalerKind
    records: tuple[NormalizedPlayerSeason, ...]
    feature_keys: tuple[str, ...]
    feature_labels: dict[str, str]
    lower_is_better_map: dict[str, bool]
    raw_matrix: np.ndarray
    imputed_matrix: np.ndarray
    scaled_matrix: np.ndarray
    feature_coverage_by_row: tuple[float, ...]
    imputed_fields_by_row: tuple[tuple[str, ...], ...]

    def index_for(self, player_id: int, team_id: int) -> int | None:
        """Return row index matching (player_id, team_id), or None if absent."""
        for idx, rec in enumerate(self.records):
            if rec.player_id == player_id and rec.team_id == team_id:
                return idx
        return None


def build_cohort_feature_matrix(
    cohort: Sequence[NormalizedPlayerSeason],
    *,
    position_group: PositionGroup,
    league_id: int,
    season: int,
    scaler: ScalerKind = "standard",
) -> CohortFeatureMatrix:
    """Build an active-cohort feature matrix with explicit null tracking and scaling.

    Excludes 0-minute / non-positive minute records. Preserves observed 0 / 0.0 as
    valid numeric zeros, records pre-imputation feature coverage per player, and
    applies cohort-median imputation + scaling strictly inside the derived ML matrix
    without mutating raw/normalized player records.
    """
    metric_defs: tuple[MetricDefinition, ...] = get_metrics_for_position(position_group)

    active_records = sorted(
        [
            rec
            for rec in cohort
            if rec.league_id == league_id
            and rec.season == season
            and rec.position_group == position_group
            and _is_valid_number(rec.minutes)
            and float(rec.minutes) > 0.0  # type: ignore[arg-type]
        ],
        key=lambda rec: (rec.player_id, rec.team_id),
    )

    if not active_records:
        empty = np.empty((0, 0), dtype=np.float64)
        return CohortFeatureMatrix(
            position_group=position_group,
            league_id=league_id,
            season=season,
            scaler_kind=scaler,
            records=(),
            feature_keys=(),
            feature_labels={},
            lower_is_better_map={},
            raw_matrix=empty,
            imputed_matrix=empty,
            scaled_matrix=empty,
            feature_coverage_by_row=(),
            imputed_fields_by_row=(),
        )

    # Extract raw comparable values (strict 0 vs np.nan)
    raw_rows: list[list[float]] = []
    for rec in active_records:
        row: list[float] = []
        for metric in metric_defs:
            val = compute_comparable_value(rec, metric)
            row.append(float(val) if val is not None else float("nan"))
        raw_rows.append(row)

    full_raw = np.asarray(raw_rows, dtype=np.float64)
    # Keep only feature columns that have at least one finite observation across the cohort
    valid_col_mask = np.any(np.isfinite(full_raw), axis=0)
    kept_metrics = tuple(m for m, keep in zip(metric_defs, valid_col_mask, strict=True) if keep)

    if not kept_metrics:
        empty = np.empty((len(active_records), 0), dtype=np.float64)
        return CohortFeatureMatrix(
            position_group=position_group,
            league_id=league_id,
            season=season,
            scaler_kind=scaler,
            records=tuple(active_records),
            feature_keys=(),
            feature_labels={},
            lower_is_better_map={},
            raw_matrix=empty,
            imputed_matrix=empty,
            scaled_matrix=empty,
            feature_coverage_by_row=tuple(0.0 for _ in active_records),
            imputed_fields_by_row=tuple(() for _ in active_records),
        )

    raw_matrix = full_raw[:, valid_col_mask]
    feature_keys = tuple(m.key for m in kept_metrics)
    feature_labels = {m.key: m.label for m in kept_metrics}
    lower_is_better_map = {m.key: m.lower_is_better for m in kept_metrics}

    num_features = len(feature_keys)
    coverages: list[float] = []
    imputed_fields: list[tuple[str, ...]] = []
    for row_idx in range(len(active_records)):
        missing_keys = tuple(
            feature_keys[col_idx]
            for col_idx in range(num_features)
            if not np.isfinite(raw_matrix[row_idx, col_idx])
        )
        imputed_fields.append(missing_keys)
        coverages.append(round((num_features - len(missing_keys)) / num_features, 4))

    imputer = SimpleImputer(strategy="median")
    imputed_matrix = np.asarray(imputer.fit_transform(raw_matrix), dtype=np.float64)

    scaler_obj = RobustScaler() if scaler == "robust" else StandardScaler()
    scaled_matrix = np.asarray(scaler_obj.fit_transform(imputed_matrix), dtype=np.float64)
    # Zero-variance columns (std/IQR == 0) must yield 0.0 instead of NaN/Inf.
    scaled_matrix = np.nan_to_num(scaled_matrix, nan=0.0, posinf=0.0, neginf=0.0)

    return CohortFeatureMatrix(
        position_group=position_group,
        league_id=league_id,
        season=season,
        scaler_kind=scaler,
        records=tuple(active_records),
        feature_keys=feature_keys,
        feature_labels=feature_labels,
        lower_is_better_map=lower_is_better_map,
        raw_matrix=raw_matrix,
        imputed_matrix=imputed_matrix,
        scaled_matrix=scaled_matrix,
        feature_coverage_by_row=tuple(coverages),
        imputed_fields_by_row=tuple(imputed_fields),
    )
