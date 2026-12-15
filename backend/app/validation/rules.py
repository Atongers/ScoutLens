"""Pure-Python validation, consistency, sample-tier, and deduplication rules."""

from __future__ import annotations

from typing import Any

from app.schemas.player import NormalizedPlayerSeason, SampleTier

TRACKED_STAT_FIELDS: tuple[str, ...] = (
    "appearances",
    "lineups",
    "minutes",
    "rating",
    "sub_in",
    "sub_out",
    "sub_bench",
    "shots_total",
    "shots_on",
    "goals_total",
    "goals_conceded",
    "assists",
    "saves",
    "passes_total",
    "passes_key",
    "passes_accuracy",
    "tackles_total",
    "tackles_blocks",
    "tackles_interceptions",
    "duels_total",
    "duels_won",
    "dribbles_attempts",
    "dribbles_success",
    "dribbles_past",
    "fouls_drawn",
    "fouls_committed",
    "cards_yellow",
    "cards_yellowred",
    "cards_red",
    "penalty_won",
    "penalty_committed",
    "penalty_scored",
    "penalty_missed",
    "penalty_saved",
)

OPTIONAL_EXPECTED_STAT_FIELDS: tuple[str, ...] = ("xg", "npxg", "xa")


def deduplicate_warnings(warnings: list[str]) -> list[str]:
    """Deduplicate warning strings while preserving first-seen order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for warning in warnings:
        if warning not in seen:
            seen.add(warning)
            ordered.append(warning)
    return ordered


def compute_completeness(stats: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute completeness ratio and missing field names.

    Only `None` counts as missing; observed `0` / `0.0` values are present.
    """
    missing_fields = [field for field in TRACKED_STAT_FIELDS if stats.get(field) is None]
    total = len(TRACKED_STAT_FIELDS)
    ratio = round((total - len(missing_fields)) / total, 4) if total > 0 else 1.0
    return ratio, missing_fields


def check_non_negativity_and_consistency(stats: dict[str, Any]) -> list[str]:
    """Run non-negativity, range, and relational consistency checks on mutable stat dict."""
    warnings: list[str] = []

    for field in (*TRACKED_STAT_FIELDS, *OPTIONAL_EXPECTED_STAT_FIELDS):
        val = stats.get(field)
        if val is not None and val < 0:
            warnings.append(f"negative_value:{field}")
            # Nullify invalid negative counts so downstream per-90 never emits negative rates.
            stats[field] = None

    passes_accuracy = stats.get("passes_accuracy")
    if passes_accuracy is not None and not (0.0 <= passes_accuracy <= 100.0):
        warnings.append("out_of_range:passes_accuracy")
        stats["passes_accuracy"] = None

    rating = stats.get("rating")
    if rating is not None and not (0.0 <= rating <= 10.0):
        warnings.append("out_of_range:rating")
        stats["rating"] = None

    shots_on = stats.get("shots_on")
    shots_total = stats.get("shots_total")
    if shots_on is not None and shots_total is not None and shots_on > shots_total:
        warnings.append("inconsistent_shots:shots_on>shots_total")

    duels_won = stats.get("duels_won")
    duels_total = stats.get("duels_total")
    if duels_won is not None and duels_total is not None and duels_won > duels_total:
        warnings.append("inconsistent_duels:duels_won>duels_total")

    dribbles_success = stats.get("dribbles_success")
    dribbles_attempts = stats.get("dribbles_attempts")
    if (
        dribbles_success is not None
        and dribbles_attempts is not None
        and dribbles_success > dribbles_attempts
    ):
        warnings.append("inconsistent_dribbles:dribbles_success>dribbles_attempts")

    penalty_scored = stats.get("penalty_scored")
    goals_total = stats.get("goals_total")
    if penalty_scored is not None and goals_total is not None and penalty_scored > goals_total:
        warnings.append("inconsistent_goals:penalty_scored>goals_total")

    lineups = stats.get("lineups")
    appearances = stats.get("appearances")
    if lineups is not None and appearances is not None and lineups > appearances:
        warnings.append("inconsistent_games:lineups>appearances")

    xg = stats.get("xg")
    npxg = stats.get("npxg")
    if npxg is not None and xg is not None and npxg > xg + 1e-6:
        warnings.append("inconsistent_expected:npxg>xg")

    minutes = stats.get("minutes")
    if (minutes is None or minutes == 0) and appearances is not None and appearances > 0:
        warnings.append("zero_minutes_with_appearances")

    assists = stats.get("assists")
    if (minutes is None or minutes == 0) and any(
        val is not None and val > 0 for val in (goals_total, assists, shots_total)
    ):
        warnings.append("activity_with_zero_minutes")

    return warnings


def classify_sample_tier(
    minutes: int | None,
    very_small_threshold: int = 450,
    small_threshold: int = 900,
) -> tuple[SampleTier, str | None]:
    """Classify sample size tier and generate small-sample warning message."""
    if minutes is None or minutes <= 0:
        return (
            "zero_minutes",
            "Player has 0 recorded minutes; per-90 and percentile metrics are unavailable.",
        )
    if minutes < very_small_threshold:
        return (
            "very_small_sample",
            f"Very small sample size ({minutes} mins < {very_small_threshold}); per-90 metrics may be volatile.",
        )
    if minutes < small_threshold:
        return (
            "small_sample",
            f"Small sample size ({minutes} mins < {small_threshold}); interpret percentiles with caution.",
        )
    return ("sufficient", None)


def deduplicate_player_seasons(
    records: list[NormalizedPlayerSeason],
) -> tuple[list[NormalizedPlayerSeason], list[str]]:
    """Deduplicate records at the (player_id, team_id, league_id, season) grain.

    When duplicate grain keys occur, retains the candidate with the highest
    (completeness_ratio, minutes or -1, fetched_at, index) rank and emits an
    explicit duplicate_grain warning.
    """
    best_by_grain: dict[tuple[int, int, int, int], tuple[tuple[float, int, str, int], NormalizedPlayerSeason]] = {}
    duplicate_grains: list[tuple[int, int, int, int]] = []
    seen_duplicates: set[tuple[int, int, int, int]] = set()

    for idx, record in enumerate(records):
        grain = (record.player_id, record.team_id, record.league_id, record.season)
        rank = (
            record.completeness_ratio,
            record.minutes if record.minutes is not None else -1,
            record.fetched_at,
            idx,
        )
        existing = best_by_grain.get(grain)
        if existing is None:
            best_by_grain[grain] = (rank, record)
        else:
            if grain not in seen_duplicates:
                seen_duplicates.add(grain)
                duplicate_grains.append(grain)
            if rank > existing[0]:
                best_by_grain[grain] = (rank, record)

    batch_warnings: list[str] = []
    deduped_records: list[NormalizedPlayerSeason] = []
    for grain, (_, winner) in best_by_grain.items():
        if grain in seen_duplicates:
            warn = f"duplicate_grain:({grain[0]},{grain[1]},{grain[2]},{grain[3]})"
            batch_warnings.append(warn)
            updated_warnings = deduplicate_warnings([*winner.validation_warnings, warn])
            winner = winner.model_copy(update={"validation_warnings": updated_warnings})
        deduped_records.append(winner)

    return deduped_records, batch_warnings
