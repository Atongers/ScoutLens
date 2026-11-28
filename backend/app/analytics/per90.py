"""Pure Python and Pandas per-90 normalization with strict 0 vs None semantics."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd

from app.analytics.metrics import MetricDefinition
from app.schemas.player import NormalizedPlayerSeason


def _is_valid_number(value: object) -> bool:
    """Return True if value is a finite real int/float (excluding bool, NaN, Inf)."""
    if value is None or isinstance(value, bool):
        return False
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return math.isfinite(numeric)


def compute_per_90(stat: int | float | None, minutes: int | None) -> float | None:
    """Compute per-90 rate = (stat / minutes) * 90.0.

    Returns None whenever stat is None/non-finite or minutes is None/<= 0.
    Preserves observed 0 / 0.0 values as 0.0 when minutes > 0.
    """
    if not _is_valid_number(stat) or not _is_valid_number(minutes):
        return None
    mins = float(minutes)  # type: ignore[arg-type]
    if mins <= 0.0:
        return None
    return round((float(stat) / mins) * 90.0, 4)  # type: ignore[arg-type]


def compute_comparable_value(
    record: NormalizedPlayerSeason,
    metric: MetricDefinition,
) -> float | None:
    """Return the cohort-comparable metric value (raw rate for is_rate, else per-90).

    For players with minutes is None or <= 0, returns None even on rate metrics so
    zero-minute records never enter active peer-group distributions.
    """
    if not _is_valid_number(record.minutes) or float(record.minutes) <= 0.0:  # type: ignore[arg-type]
        return None
    raw = getattr(record, metric.key, None)
    if not _is_valid_number(raw):
        return None
    if metric.is_rate:
        return round(float(raw), 4)
    return compute_per_90(raw, record.minutes)


def build_cohort_metric_frame(
    records: Sequence[NormalizedPlayerSeason],
    metrics: Sequence[MetricDefinition],
) -> pd.DataFrame:
    """Build a Pandas DataFrame of comparable values for active cohort records.

    Records with minutes is None or <= 0 are excluded. Missing stat values are stored
    as np.nan (never coerced to 0) so downstream ranking excludes unreported stats.
    """
    active = [
        rec
        for rec in records
        if _is_valid_number(rec.minutes) and float(rec.minutes) > 0.0  # type: ignore[arg-type]
    ]
    columns = [metric.key for metric in metrics]
    if not active:
        return pd.DataFrame(columns=columns, dtype="float64")

    rows: list[dict[str, float]] = []
    index: list[tuple[int, int]] = []
    for rec in active:
        row: dict[str, float] = {}
        for metric in metrics:
            val = compute_comparable_value(rec, metric)
            row[metric.key] = float(val) if val is not None else np.nan
        rows.append(row)
        index.append((rec.player_id, rec.team_id))

    return pd.DataFrame(
        rows,
        index=pd.MultiIndex.from_tuples(index, names=["player_id", "team_id"]),
        columns=columns,
        dtype="float64",
    )
