"""Pure-Python field normalization and API-Football payload extraction."""

from __future__ import annotations

import math
import re
from typing import Any

from app.schemas.player import NormalizedPlayerSeason, PositionGroup
from app.schemas.provider import DataSourceLiteral
from app.validation.rules import (
    check_non_negativity_and_consistency,
    classify_sample_tier,
    compute_completeness,
    deduplicate_warnings,
)

_HEIGHT_RE = re.compile(r"(-?\d+(?:\.\d+)?)")
_WEIGHT_RE = re.compile(r"(-?\d+(?:\.\d+)?)")

_POSITION_MAP: dict[str, PositionGroup] = {
    "attacker": "Attacker",
    "attack": "Attacker",
    "forward": "Attacker",
    "striker": "Attacker",
    "winger": "Attacker",
    "f": "Attacker",
    "fw": "Attacker",
    "midfielder": "Midfielder",
    "midfield": "Midfielder",
    "m": "Midfielder",
    "mf": "Midfielder",
    "defender": "Defender",
    "defence": "Defender",
    "defense": "Defender",
    "d": "Defender",
    "df": "Defender",
    "goalkeeper": "Goalkeeper",
    "keeper": "Goalkeeper",
    "gk": "Goalkeeper",
    "g": "Goalkeeper",
}


def parse_optional_int(val: Any, field: str, warnings: list[str]) -> int | None:
    """Parse an optional integer strictly, preserving 0 vs None and rejecting bools."""
    if val is None:
        return None
    if isinstance(val, bool):
        warnings.append(f"invalid_type:{field}:bool")
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val) or not val.is_integer():
            warnings.append(f"invalid_int:{field}:{val!r}")
            return None
        return int(val)
    if isinstance(val, str):
        cleaned = val.strip()
        if not cleaned or cleaned.upper() in {"N/A", "NA", "NULL", "NONE", "-"}:
            return None
        try:
            return int(cleaned)
        except ValueError:
            try:
                as_float = float(cleaned)
            except ValueError:
                warnings.append(f"invalid_int:{field}:{val!r}")
                return None
            if math.isnan(as_float) or math.isinf(as_float) or not as_float.is_integer():
                warnings.append(f"invalid_int:{field}:{val!r}")
                return None
            return int(as_float)
    warnings.append(f"invalid_type:{field}:{type(val).__name__}")
    return None


def parse_optional_float(val: Any, field: str, warnings: list[str]) -> float | None:
    """Parse an optional float strictly, preserving 0.0 vs None and rejecting bools."""
    if val is None:
        return None
    if isinstance(val, bool):
        warnings.append(f"invalid_type:{field}:bool")
        return None
    if isinstance(val, (int, float)):
        parsed = float(val)
        if math.isnan(parsed) or math.isinf(parsed):
            warnings.append(f"invalid_float:{field}:{val!r}")
            return None
        return parsed
    if isinstance(val, str):
        cleaned = val.strip()
        if not cleaned or cleaned.upper() in {"N/A", "NA", "NULL", "NONE", "-"}:
            return None
        try:
            parsed = float(cleaned)
        except ValueError:
            warnings.append(f"invalid_float:{field}:{val!r}")
            return None
        if math.isnan(parsed) or math.isinf(parsed):
            warnings.append(f"invalid_float:{field}:{val!r}")
            return None
        return parsed
    warnings.append(f"invalid_type:{field}:{type(val).__name__}")
    return None


def parse_optional_percentage(val: Any, field: str, warnings: list[str]) -> float | None:
    """Parse percentage values like 84, '84', or '84%' into float or None."""
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned.endswith("%"):
            cleaned = cleaned[:-1].strip()
        return parse_optional_float(cleaned, field, warnings)
    return parse_optional_float(val, field, warnings)


def parse_optional_bool(val: Any, field: str, warnings: list[str]) -> bool | None:
    """Parse optional boolean without coercing None to False."""
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        if val in (0, 1):
            return bool(val)
        warnings.append(f"invalid_bool:{field}:{val!r}")
        return None
    if isinstance(val, str):
        cleaned = val.strip().lower()
        if not cleaned or cleaned in {"n/a", "na", "null", "none", "-"}:
            return None
        if cleaned in {"true", "1", "yes"}:
            return True
        if cleaned in {"false", "0", "no"}:
            return False
        warnings.append(f"invalid_bool:{field}:{val!r}")
        return None
    warnings.append(f"invalid_type:{field}:{type(val).__name__}")
    return None


def parse_height_cm(val: Any, warnings: list[str]) -> int | None:
    """Parse API-Football height strings like '178 cm' into integer centimeters."""
    if val is None:
        return None
    if isinstance(val, bool):
        warnings.append("invalid_type:height:bool")
        return None
    if isinstance(val, (int, float)):
        parsed = parse_optional_int(val, "height", warnings)
        if parsed is None:
            return None
        if parsed <= 0:
            warnings.append(f"invalid_height:{val!r}")
            return None
        return parsed
    if isinstance(val, str):
        cleaned = val.strip()
        if not cleaned or cleaned.upper() in {"N/A", "NA", "NULL", "NONE", "-"}:
            return None
        match = _HEIGHT_RE.search(cleaned)
        if not match:
            warnings.append(f"invalid_height:{val!r}")
            return None
        parsed = int(round(float(match.group(1))))
        if parsed <= 0:
            warnings.append(f"invalid_height:{val!r}")
            return None
        return parsed
    warnings.append(f"invalid_type:height:{type(val).__name__}")
    return None


def parse_weight_kg(val: Any, warnings: list[str]) -> int | None:
    """Parse API-Football weight strings like '72 kg' into integer kilograms."""
    if val is None:
        return None
    if isinstance(val, bool):
        warnings.append("invalid_type:weight:bool")
        return None
    if isinstance(val, (int, float)):
        parsed = parse_optional_int(val, "weight", warnings)
        if parsed is None:
            return None
        if parsed <= 0:
            warnings.append(f"invalid_weight:{val!r}")
            return None
        return parsed
    if isinstance(val, str):
        cleaned = val.strip()
        if not cleaned or cleaned.upper() in {"N/A", "NA", "NULL", "NONE", "-"}:
            return None
        match = _WEIGHT_RE.search(cleaned)
        if not match:
            warnings.append(f"invalid_weight:{val!r}")
            return None
        parsed = int(round(float(match.group(1))))
        if parsed <= 0:
            warnings.append(f"invalid_weight:{val!r}")
            return None
        return parsed
    warnings.append(f"invalid_type:weight:{type(val).__name__}")
    return None


def normalize_position(position_raw: str | None) -> tuple[PositionGroup, bool]:
    """Normalize raw position strings into canonical PositionGroup.

    Returns (position_group, is_unknown_warning_needed).
    """
    if position_raw is None or not position_raw.strip():
        return ("Unknown", True)
    mapped = _POSITION_MAP.get(position_raw.strip().lower())
    if mapped is None:
        return ("Unknown", True)
    return (mapped, False)


def _clean_optional_str(val: Any) -> str | None:
    if val is None:
        return None
    text = str(val).strip()
    return text or None


def _pick_first_present(mapping: dict[str, Any], primary: str, fallback: str) -> Any:
    """Preserve explicit 0 while falling back only when primary key is absent or None."""
    if primary in mapping and mapping[primary] is not None:
        return mapping[primary]
    return mapping.get(fallback)


def extract_player_season_records(
    payload: dict[str, Any],
    source: DataSourceLiteral,
    fetched_at: str,
    *,
    very_small_threshold: int = 450,
    small_threshold: int = 900,
) -> tuple[list[NormalizedPlayerSeason], int, list[str]]:
    """Extract and validate NormalizedPlayerSeason records from an API-Football /players envelope."""
    records: list[NormalizedPlayerSeason] = []
    rejected_count = 0
    batch_warnings: list[str] = []

    raw_response = payload.get("response")
    if not isinstance(raw_response, list):
        batch_warnings.append("invalid_payload:response_not_list")
        return ([], 0, batch_warnings)

    for item_idx, item in enumerate(raw_response):
        if not isinstance(item, dict):
            rejected_count += 1
            batch_warnings.append(f"rejected_item:{item_idx}:not_dict")
            continue

        player = item.get("player")
        statistics = item.get("statistics")
        if not isinstance(player, dict):
            rejected_count += 1
            batch_warnings.append(f"rejected_item:{item_idx}:missing_player")
            continue
        if not isinstance(statistics, list) or len(statistics) == 0:
            rejected_count += 1
            batch_warnings.append(f"rejected_item:{item_idx}:missing_statistics")
            continue

        player_bio_warnings: list[str] = []
        player_id = parse_optional_int(player.get("id"), "player.id", player_bio_warnings)
        player_name = _clean_optional_str(player.get("name"))
        if player_id is None or player_id <= 0 or player_name is None:
            rejected_count += 1
            batch_warnings.append(f"rejected_item:{item_idx}:invalid_player_identity")
            continue

        birth = player.get("birth") if isinstance(player.get("birth"), dict) else {}
        firstname = _clean_optional_str(player.get("firstname"))
        lastname = _clean_optional_str(player.get("lastname"))
        age = parse_optional_int(player.get("age"), "player.age", player_bio_warnings)
        birth_date = _clean_optional_str(birth.get("date"))
        birth_place = _clean_optional_str(birth.get("place"))
        birth_country = _clean_optional_str(birth.get("country"))
        nationality = _clean_optional_str(player.get("nationality"))
        height_cm = parse_height_cm(player.get("height"), player_bio_warnings)
        weight_kg = parse_weight_kg(player.get("weight"), player_bio_warnings)
        injured = parse_optional_bool(player.get("injured"), "player.injured", player_bio_warnings)
        photo = _clean_optional_str(player.get("photo"))

        for stat_idx, stat_block in enumerate(statistics):
            if not isinstance(stat_block, dict):
                rejected_count += 1
                batch_warnings.append(f"rejected_stat:{item_idx}:{stat_idx}:not_dict")
                continue

            warnings = list(player_bio_warnings)
            team = stat_block.get("team") if isinstance(stat_block.get("team"), dict) else {}
            league = stat_block.get("league") if isinstance(stat_block.get("league"), dict) else {}

            team_id = parse_optional_int(team.get("id"), "team.id", warnings)
            league_id = parse_optional_int(league.get("id"), "league.id", warnings)
            season = parse_optional_int(league.get("season"), "league.season", warnings)
            team_name = _clean_optional_str(team.get("name"))
            league_name = _clean_optional_str(league.get("name"))

            if (
                team_id is None
                or team_id <= 0
                or league_id is None
                or league_id <= 0
                or season is None
                or season < 1900
                or team_name is None
                or league_name is None
            ):
                rejected_count += 1
                batch_warnings.append(f"rejected_stat:{item_idx}:{stat_idx}:invalid_grain")
                continue

            games = stat_block.get("games") if isinstance(stat_block.get("games"), dict) else {}
            substitutes = (
                stat_block.get("substitutes")
                if isinstance(stat_block.get("substitutes"), dict)
                else {}
            )
            shots = stat_block.get("shots") if isinstance(stat_block.get("shots"), dict) else {}
            goals = stat_block.get("goals") if isinstance(stat_block.get("goals"), dict) else {}
            passes = stat_block.get("passes") if isinstance(stat_block.get("passes"), dict) else {}
            tackles = stat_block.get("tackles") if isinstance(stat_block.get("tackles"), dict) else {}
            duels = stat_block.get("duels") if isinstance(stat_block.get("duels"), dict) else {}
            dribbles = (
                stat_block.get("dribbles") if isinstance(stat_block.get("dribbles"), dict) else {}
            )
            fouls = stat_block.get("fouls") if isinstance(stat_block.get("fouls"), dict) else {}
            cards = stat_block.get("cards") if isinstance(stat_block.get("cards"), dict) else {}
            penalty = stat_block.get("penalty") if isinstance(stat_block.get("penalty"), dict) else {}
            expected = (
                stat_block.get("expected") if isinstance(stat_block.get("expected"), dict) else {}
            )

            position_raw = _clean_optional_str(games.get("position"))
            position_group, unknown_pos = normalize_position(position_raw)
            if unknown_pos:
                warnings.append(f"unknown_position:{position_raw or 'missing'}")

            raw_appearances = _pick_first_present(games, "appearences", "appearances")
            raw_penalty_committed = _pick_first_present(penalty, "commited", "committed")

            parsed_stats: dict[str, Any] = {
                "appearances": parse_optional_int(raw_appearances, "appearances", warnings),
                "lineups": parse_optional_int(games.get("lineups"), "lineups", warnings),
                "minutes": parse_optional_int(games.get("minutes"), "minutes", warnings),
                "rating": parse_optional_float(games.get("rating"), "rating", warnings),
                "sub_in": parse_optional_int(substitutes.get("in"), "sub_in", warnings),
                "sub_out": parse_optional_int(substitutes.get("out"), "sub_out", warnings),
                "sub_bench": parse_optional_int(substitutes.get("bench"), "sub_bench", warnings),
                "shots_total": parse_optional_int(shots.get("total"), "shots_total", warnings),
                "shots_on": parse_optional_int(shots.get("on"), "shots_on", warnings),
                "goals_total": parse_optional_int(goals.get("total"), "goals_total", warnings),
                "goals_conceded": parse_optional_int(
                    goals.get("conceded"), "goals_conceded", warnings
                ),
                "assists": parse_optional_int(goals.get("assists"), "assists", warnings),
                "saves": parse_optional_int(goals.get("saves"), "saves", warnings),
                "passes_total": parse_optional_int(passes.get("total"), "passes_total", warnings),
                "passes_key": parse_optional_int(passes.get("key"), "passes_key", warnings),
                "passes_accuracy": parse_optional_percentage(
                    passes.get("accuracy"), "passes_accuracy", warnings
                ),
                "tackles_total": parse_optional_int(tackles.get("total"), "tackles_total", warnings),
                "tackles_blocks": parse_optional_int(
                    tackles.get("blocks"), "tackles_blocks", warnings
                ),
                "tackles_interceptions": parse_optional_int(
                    tackles.get("interceptions"), "tackles_interceptions", warnings
                ),
                "duels_total": parse_optional_int(duels.get("total"), "duels_total", warnings),
                "duels_won": parse_optional_int(duels.get("won"), "duels_won", warnings),
                "dribbles_attempts": parse_optional_int(
                    dribbles.get("attempts"), "dribbles_attempts", warnings
                ),
                "dribbles_success": parse_optional_int(
                    dribbles.get("success"), "dribbles_success", warnings
                ),
                "dribbles_past": parse_optional_int(
                    dribbles.get("past"), "dribbles_past", warnings
                ),
                "fouls_drawn": parse_optional_int(fouls.get("drawn"), "fouls_drawn", warnings),
                "fouls_committed": parse_optional_int(
                    fouls.get("committed"), "fouls_committed", warnings
                ),
                "cards_yellow": parse_optional_int(cards.get("yellow"), "cards_yellow", warnings),
                "cards_yellowred": parse_optional_int(
                    cards.get("yellowred"), "cards_yellowred", warnings
                ),
                "cards_red": parse_optional_int(cards.get("red"), "cards_red", warnings),
                "penalty_won": parse_optional_int(penalty.get("won"), "penalty_won", warnings),
                "penalty_committed": parse_optional_int(
                    raw_penalty_committed, "penalty_committed", warnings
                ),
                "penalty_scored": parse_optional_int(
                    penalty.get("scored"), "penalty_scored", warnings
                ),
                "penalty_missed": parse_optional_int(
                    penalty.get("missed"), "penalty_missed", warnings
                ),
                "penalty_saved": parse_optional_int(
                    penalty.get("saved"), "penalty_saved", warnings
                ),
                "xg": parse_optional_float(expected.get("xg"), "xg", warnings),
                "npxg": parse_optional_float(expected.get("npxg"), "npxg", warnings),
                "xa": parse_optional_float(expected.get("xa"), "xa", warnings),
            }

            consistency_warnings = check_non_negativity_and_consistency(parsed_stats)
            warnings.extend(consistency_warnings)

            completeness_ratio, missing_fields = compute_completeness(parsed_stats)
            sample_tier, _ = classify_sample_tier(
                parsed_stats["minutes"],
                very_small_threshold=very_small_threshold,
                small_threshold=small_threshold,
            )

            jersey_number = parse_optional_int(games.get("number"), "jersey_number", warnings)
            captain = parse_optional_bool(games.get("captain"), "captain", warnings)

            deduped_warnings = deduplicate_warnings(warnings)
            batch_warnings.extend(deduped_warnings)

            record = NormalizedPlayerSeason(
                player_id=player_id,
                team_id=team_id,
                league_id=league_id,
                season=season,
                player_name=player_name,
                firstname=firstname,
                lastname=lastname,
                age=age,
                birth_date=birth_date,
                birth_place=birth_place,
                birth_country=birth_country,
                nationality=nationality,
                height_cm=height_cm,
                weight_kg=weight_kg,
                injured=injured,
                photo=photo,
                team_name=team_name,
                team_logo=_clean_optional_str(team.get("logo")),
                league_name=league_name,
                league_country=_clean_optional_str(league.get("country")),
                league_logo=_clean_optional_str(league.get("logo")),
                position_raw=position_raw,
                position_group=position_group,
                jersey_number=jersey_number,
                captain=captain,
                **parsed_stats,
                source=source,
                fetched_at=fetched_at,
                completeness_ratio=completeness_ratio,
                missing_fields=missing_fields,
                validation_warnings=deduped_warnings,
                sample_tier=sample_tier,
            )
            records.append(record)

    return (records, rejected_count, deduplicate_warnings(batch_warnings))
