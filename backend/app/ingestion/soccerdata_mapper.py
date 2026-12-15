"""Pure-Python/Pandas mapper from soccerdata DataFrames to API-Football-compatible envelopes."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

FBREF_STAT_TYPES: tuple[str, ...] = (
    "standard",
    "shooting",
    "passing",
    "defense",
    "possession",
    "misc",
    "keepers",
)

_PLAYER_ID_BASE = 1_000_000_000
_PLAYER_ID_SPAN = 900_000_000
_TEAM_ID_BASE = 2_000_000_000
_TEAM_ID_SPAN = 99_000_000

_MISSING_STRINGS = frozenset({"", "-", "na", "n/a", "none", "null", "nan"})

_LA_LIGA_TEAM_ALIASES: dict[str, str] = {
    "fc barcelona": "barcelona",
    "barcelona": "barcelona",
    "atletico de madrid": "atletico madrid",
    "atletico madrid": "atletico madrid",
    "club atletico de madrid": "atletico madrid",
    "athletic club": "athletic bilbao",
    "athletic bilbao": "athletic bilbao",
    "rc celta": "celta vigo",
    "rc celta de vigo": "celta vigo",
    "celta vigo": "celta vigo",
    "celta de vigo": "celta vigo",
    "real betis balompie": "real betis",
    "real betis": "real betis",
    "deportivo alaves": "alaves",
    "alaves": "alaves",
    "rcd espanyol": "espanyol",
    "espanyol": "espanyol",
    "rcd mallorca": "mallorca",
    "mallorca": "mallorca",
    "ud las palmas": "las palmas",
    "las palmas": "las palmas",
    "cd leganes": "leganes",
    "leganes": "leganes",
    "sevilla fc": "sevilla",
    "sevilla": "sevilla",
    "valencia cf": "valencia",
    "valencia": "valencia",
    "villarreal cf": "villarreal",
    "villarreal": "villarreal",
    "getafe cf": "getafe",
    "getafe": "getafe",
    "girona fc": "girona",
    "girona": "girona",
    "ca osasuna": "osasuna",
    "osasuna": "osasuna",
    "rayo vallecano": "rayo vallecano",
    "real valladolid": "real valladolid",
    "real valladolid cf": "real valladolid",
    "real sociedad": "real sociedad",
    "real madrid": "real madrid",
    "real madrid cf": "real madrid",
    "sd eibar": "eibar",
    "cadiz cf": "cadiz",
    "elche cf": "elche",
    "real oviedo": "real oviedo",
    "levante ud": "levante",
}

_TRAILING_CLUB_TOKENS = frozenset({"fc", "cf", "sad"})

_POSITION_TOKEN_MAP: dict[str, str] = {
    "fw": "Attacker",
    "f": "Attacker",
    "forward": "Attacker",
    "attacker": "Attacker",
    "striker": "Attacker",
    "winger": "Attacker",
    "mf": "Midfielder",
    "m": "Midfielder",
    "midfielder": "Midfielder",
    "midfield": "Midfielder",
    "df": "Defender",
    "d": "Defender",
    "defender": "Defender",
    "defense": "Defender",
    "defence": "Defender",
    "gk": "Goalkeeper",
    "g": "Goalkeeper",
    "goalkeeper": "Goalkeeper",
    "keeper": "Goalkeeper",
}

_STAT_FIELDS: tuple[str, ...] = (
    "player_name",
    "team_name",
    "nationality",
    "age",
    "position_raw",
    "appearances",
    "lineups",
    "minutes",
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
    "xg",
    "npxg",
    "xa",
)


def fold_canonical_name(value: str) -> str:
    """Fold Unicode accents, punctuation, and case into a canonical search/hash key."""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    alnum_spaced = re.sub(r"[^a-z0-9]+", " ", ascii_only.lower())
    return " ".join(alnum_spaced.split())


def canonical_team_key(team_name: str) -> str:
    """Normalize club names across FBref and Understat naming variants."""
    folded = fold_canonical_name(team_name)
    if folded in _LA_LIGA_TEAM_ALIASES:
        return _LA_LIGA_TEAM_ALIASES[folded]
    tokens = folded.split()
    while len(tokens) > 1 and tokens[-1] in _TRAILING_CLUB_TOKENS:
        tokens.pop()
    stripped = " ".join(tokens)
    return _LA_LIGA_TEAM_ALIASES.get(stripped, stripped)


def deterministic_player_id(player_name: str) -> int:
    """Derive a stable 32-bit-safe player ID disjoint from API-Football IDs."""
    key = fold_canonical_name(player_name)
    digest = hashlib.sha256(f"scoutlens:player:{key}".encode()).digest()
    return _PLAYER_ID_BASE + (int.from_bytes(digest[:8], "big") % _PLAYER_ID_SPAN)


def deterministic_team_id(team_name: str) -> int:
    """Derive a stable 32-bit-safe team ID across FBref and Understat club aliases."""
    key = canonical_team_key(team_name)
    digest = hashlib.sha256(f"scoutlens:team:{key}".encode()).digest()
    return _TEAM_ID_BASE + (int.from_bytes(digest[:8], "big") % _TEAM_ID_SPAN)


def _is_missing(val: Any) -> bool:
    """Return True for None, NaN/NA scalars, and blank/NA string sentinels (0 is never missing)."""
    if val is None:
        return True
    if isinstance(val, (dict, list, tuple, set)):
        return False
    if isinstance(val, str):
        return val.strip().lower() in _MISSING_STRINGS
    try:
        na_check = pd.isna(val)
    except (TypeError, ValueError):
        return False
    return isinstance(na_check, (bool, np.bool_)) and bool(na_check)


def _to_optional_int(val: Any) -> int | None:
    """Parse integer values strictly, preserving 0 and rejecting bools/NaN/decimals."""
    if _is_missing(val):
        return None
    if isinstance(val, (bool, np.bool_)):
        return None
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        as_float = float(val)
        if math.isnan(as_float) or math.isinf(as_float) or not as_float.is_integer():
            return None
        return int(as_float)
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "")
        if cleaned.lower() in _MISSING_STRINGS:
            return None
        try:
            return int(cleaned)
        except ValueError:
            try:
                as_float = float(cleaned)
            except ValueError:
                return None
            if math.isnan(as_float) or math.isinf(as_float) or not as_float.is_integer():
                return None
            return int(as_float)
    return None


def _to_optional_float(val: Any) -> float | None:
    """Parse float/percentage values strictly, preserving 0.0 and converting missing to None."""
    if _is_missing(val):
        return None
    if isinstance(val, (bool, np.bool_)):
        return None
    if isinstance(val, (int, float, np.integer, np.floating)):
        parsed = float(val)
        if math.isnan(parsed) or math.isinf(parsed):
            return None
        return parsed
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "")
        if cleaned.endswith("%"):
            cleaned = cleaned[:-1].strip()
        if cleaned.lower() in _MISSING_STRINGS:
            return None
        try:
            parsed = float(cleaned)
        except ValueError:
            return None
        if math.isnan(parsed) or math.isinf(parsed):
            return None
        return parsed
    return None


def _parse_fbref_age(val: Any) -> int | None:
    """Parse FBref age values such as '17-123', 18, or 18.0 into integer years."""
    if _is_missing(val):
        return None
    if isinstance(val, str):
        cleaned = val.strip()
        if "-" in cleaned:
            years_part = cleaned.split("-", 1)[0].strip()
            return _to_optional_int(years_part)
    return _to_optional_int(val)


def _parse_fbref_nationality(val: Any) -> str | None:
    """Parse FBref nation strings like 'es ESP' into 'ESP'."""
    if _is_missing(val):
        return None
    tokens = str(val).strip().split()
    if not tokens:
        return None
    return tokens[-1].upper() if len(tokens) > 1 and tokens[-1].isalpha() else " ".join(tokens)


def map_soccerdata_position(raw_pos: Any) -> str | None:
    """Map FBref ('FW,MF') or Understat ('F M S') position strings to ScoutLens roles."""
    if _is_missing(raw_pos):
        return None
    cleaned = str(raw_pos).strip()
    if not cleaned:
        return None

    # Handle FBref slash/comma composite positions by prioritizing primary role.
    if "," in cleaned or "/" in cleaned:
        tokens = [tok.strip().lower() for tok in re.split(r"[,/]+", cleaned) if tok.strip()]
    else:
        tokens = [
            tok.strip().lower()
            for tok in cleaned.split()
            if tok.strip() and tok.strip().lower() not in {"s", "sub"}
        ]

    for token in tokens:
        mapped = _POSITION_TOKEN_MAP.get(token)
        if mapped is not None:
            return mapped
    return None


def _extract_team_player_rows(df: pd.DataFrame | None) -> list[tuple[str, str, pd.Series]]:
    """Extract (team_name, player_name, row_series) tuples from MultiIndex or flat DataFrames."""
    if df is None or df.empty:
        return []

    rows: list[tuple[str, str, pd.Series]] = []

    if isinstance(df.index, pd.MultiIndex):
        level_names = [
            str(name).strip().lower() if name is not None else "" for name in df.index.names
        ]
        team_pos: int | None = level_names.index("team") if "team" in level_names else None
        player_pos: int | None = level_names.index("player") if "player" in level_names else None

        if team_pos is None or player_pos is None:
            if df.index.nlevels >= 2:
                team_pos = df.index.nlevels - 2
                player_pos = df.index.nlevels - 1

        if team_pos is not None and player_pos is not None:
            for idx_key, row in df.iterrows():
                if not isinstance(idx_key, tuple) or len(idx_key) <= max(team_pos, player_pos):
                    continue
                raw_team = idx_key[team_pos]
                raw_player = idx_key[player_pos]
                if _is_missing(raw_team) or _is_missing(raw_player):
                    continue
                rows.append((str(raw_team).strip(), str(raw_player).strip(), row))
            return rows

    col_lookup: dict[str, Any] = {}
    for col in df.columns:
        if isinstance(col, tuple):
            leaf = str(col[-1]).strip().lower()
            col_lookup.setdefault(leaf, col)
        else:
            col_lookup.setdefault(str(col).strip().lower(), col)

    team_col = col_lookup.get("team") or col_lookup.get("squad")
    player_col = col_lookup.get("player")
    if team_col is None or player_col is None:
        return []

    for _, row in df.iterrows():
        raw_team = row[team_col]
        raw_player = row[player_col]
        if _is_missing(raw_team) or _is_missing(raw_player):
            continue
        rows.append((str(raw_team).strip(), str(raw_player).strip(), row))
    return rows


def _unwrap_scalar(val: Any) -> Any:
    if isinstance(val, pd.Series):
        for item in val.tolist():
            if not _is_missing(item):
                return item
        return None
    return val


def _lookup_value(
    row: pd.Series,
    candidates: Sequence[tuple[str, str] | str],
) -> Any:
    """Look up first non-missing column value supporting 2-level MultiIndex and flat columns."""
    index = row.index
    is_multi = isinstance(index, pd.MultiIndex) and index.nlevels >= 2

    if is_multi:
        pair_map: dict[tuple[str, str], Any] = {}
        leaf_map: dict[str, list[Any]] = {}
        for key in index:
            if not isinstance(key, tuple) or len(key) < 2:
                continue
            lvl0 = str(key[0]).strip().lower() if key[0] is not None else ""
            lvl1 = str(key[1]).strip().lower() if key[1] is not None else ""
            pair_map.setdefault((lvl0, lvl1), key)
            leaf_map.setdefault(lvl1, []).append(key)
            if lvl0 and not lvl0.startswith("unnamed:"):
                leaf_map.setdefault(f"{lvl0}_{lvl1}", []).append(key)

        for candidate in candidates:
            if isinstance(candidate, tuple):
                c0, c1 = candidate[0].strip().lower(), candidate[1].strip().lower()
                matched_key = pair_map.get((c0, c1))
                if matched_key is not None:
                    val = _unwrap_scalar(row[matched_key])
                    if not _is_missing(val):
                        return val
            else:
                cname = candidate.strip().lower()
                # Check top-level empty/unnamed headers first, then flat leaf matches.
                for blank_key in pair_map:
                    if blank_key[1] == cname and (
                        blank_key[0] == "" or blank_key[0].startswith("unnamed:")
                    ):
                        val = _unwrap_scalar(row[pair_map[blank_key]])
                        if not _is_missing(val):
                            return val
                for matched_key in leaf_map.get(cname, ()):
                    val = _unwrap_scalar(row[matched_key])
                    if not _is_missing(val):
                        return val
        return None

    flat_map: dict[str, Any] = {}
    for key in index:
        flat_map.setdefault(str(key).strip().lower(), key)

    for candidate in candidates:
        names = (
            [f"{candidate[0]}_{candidate[1]}", candidate[1]]
            if isinstance(candidate, tuple)
            else [candidate]
        )
        for name in names:
            matched_key = flat_map.get(name.strip().lower())
            if matched_key is not None:
                val = _unwrap_scalar(row[matched_key])
                if not _is_missing(val):
                    return val
    return None


def _empty_stint(player_name: str, team_name: str) -> dict[str, Any]:
    record: dict[str, Any] = {field: None for field in _STAT_FIELDS}
    record["player_name"] = player_name
    record["team_name"] = team_name
    record["_pk_att"] = None
    return record


def _set_if_none(stint: dict[str, Any], field: str, value: Any) -> None:
    if value is not None and stint.get(field) is None:
        stint[field] = value


def extract_fbref_stints(
    tables: Mapping[str, pd.DataFrame | None],
) -> dict[tuple[int, int], dict[str, Any]]:
    """Normalize FBref per-table DataFrames into grain-keyed stint dictionaries."""
    stints: dict[tuple[int, int], dict[str, Any]] = {}

    def _get_stint(team_name: str, player_name: str) -> dict[str, Any]:
        key = (deterministic_player_id(player_name), deterministic_team_id(team_name))
        if key not in stints:
            stints[key] = _empty_stint(player_name, team_name)
        return stints[key]

    for team_name, player_name, row in _extract_team_player_rows(tables.get("standard")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "position_raw",
            map_soccerdata_position(_lookup_value(row, ["pos", "position"])),
        )
        _set_if_none(
            stint,
            "nationality",
            _parse_fbref_nationality(_lookup_value(row, ["nation", "nationality"])),
        )
        _set_if_none(stint, "age", _parse_fbref_age(_lookup_value(row, ["age"])))
        _set_if_none(
            stint,
            "appearances",
            _to_optional_int(
                _lookup_value(row, [("Playing Time", "MP"), "mp", "appearances"])
            ),
        )
        _set_if_none(
            stint,
            "lineups",
            _to_optional_int(
                _lookup_value(row, [("Playing Time", "Starts"), "starts", "lineups"])
            ),
        )
        _set_if_none(
            stint,
            "minutes",
            _to_optional_int(
                _lookup_value(row, [("Playing Time", "Min"), "min", "minutes"])
            ),
        )
        _set_if_none(
            stint,
            "goals_total",
            _to_optional_int(
                _lookup_value(row, [("Performance", "Gls"), "gls", "goals"])
            ),
        )
        _set_if_none(
            stint,
            "assists",
            _to_optional_int(
                _lookup_value(row, [("Performance", "Ast"), "ast", "assists"])
            ),
        )
        _set_if_none(
            stint,
            "penalty_scored",
            _to_optional_int(_lookup_value(row, [("Performance", "PK"), "pk"])),
        )
        _set_if_none(
            stint,
            "_pk_att",
            _to_optional_int(_lookup_value(row, [("Performance", "PKatt"), "pkatt"])),
        )
        _set_if_none(
            stint,
            "cards_yellow",
            _to_optional_int(_lookup_value(row, [("Performance", "CrdY"), "crdy"])),
        )
        _set_if_none(
            stint,
            "cards_red",
            _to_optional_int(_lookup_value(row, [("Performance", "CrdR"), "crdr"])),
        )
        _set_if_none(
            stint,
            "xg",
            _to_optional_float(_lookup_value(row, [("Expected", "xG"), "expected_xg", "xg"])),
        )
        _set_if_none(
            stint,
            "npxg",
            _to_optional_float(
                _lookup_value(row, [("Expected", "npxG"), "expected_npxg", "npxg"])
            ),
        )
        _set_if_none(
            stint,
            "xa",
            _to_optional_float(
                _lookup_value(
                    row,
                    [("Expected", "xAG"), ("Expected", "xA"), "expected_xag", "expected_xa", "xag", "xa"],
                )
            ),
        )

    for team_name, player_name, row in _extract_team_player_rows(tables.get("shooting")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "shots_total",
            _to_optional_int(_lookup_value(row, [("Standard", "Sh"), "sh"])),
        )
        _set_if_none(
            stint,
            "shots_on",
            _to_optional_int(_lookup_value(row, [("Standard", "SoT"), "sot"])),
        )
        _set_if_none(
            stint,
            "goals_total",
            _to_optional_int(_lookup_value(row, [("Standard", "Gls"), "gls"])),
        )
        _set_if_none(
            stint,
            "penalty_scored",
            _to_optional_int(_lookup_value(row, [("Standard", "PK"), "pk"])),
        )
        _set_if_none(
            stint,
            "_pk_att",
            _to_optional_int(_lookup_value(row, [("Standard", "PKatt"), "pkatt"])),
        )
        _set_if_none(
            stint,
            "xg",
            _to_optional_float(_lookup_value(row, [("Expected", "xG"), "expected_xg", "xg"])),
        )
        _set_if_none(
            stint,
            "npxg",
            _to_optional_float(
                _lookup_value(row, [("Expected", "npxG"), "expected_npxg", "npxg"])
            ),
        )

    for team_name, player_name, row in _extract_team_player_rows(tables.get("passing")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "passes_total",
            _to_optional_int(_lookup_value(row, [("Total", "Att"), "total_att", "passes_total"])),
        )
        _set_if_none(
            stint,
            "passes_accuracy",
            _to_optional_float(
                _lookup_value(row, [("Total", "Cmp%"), "total_cmp%", "passes_accuracy"])
            ),
        )
        _set_if_none(
            stint,
            "passes_key",
            _to_optional_int(_lookup_value(row, ["kp", "passes_key"])),
        )
        _set_if_none(
            stint,
            "xa",
            _to_optional_float(
                _lookup_value(
                    row,
                    [("Expected", "xAG"), ("Expected", "xA"), "expected_xag", "expected_xa", "xag", "xa"],
                )
            ),
        )

    for team_name, player_name, row in _extract_team_player_rows(tables.get("defense")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "tackles_total",
            _to_optional_int(_lookup_value(row, [("Tackles", "Tkl"), "tackles_tkl", "tkl"])),
        )
        _set_if_none(
            stint,
            "tackles_blocks",
            _to_optional_int(
                _lookup_value(row, [("Blocks", "Blocks"), "blocks_blocks", "blocks"])
            ),
        )
        _set_if_none(
            stint,
            "tackles_interceptions",
            _to_optional_int(_lookup_value(row, ["int", "interceptions"])),
        )
        _set_if_none(
            stint,
            "dribbles_past",
            _to_optional_int(
                _lookup_value(row, [("Challenges", "Lost"), "challenges_lost", "dribbles_past"])
            ),
        )

    for team_name, player_name, row in _extract_team_player_rows(tables.get("possession")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "dribbles_attempts",
            _to_optional_int(
                _lookup_value(row, [("Take-Ons", "Att"), "take-ons_att", "dribbles_attempts"])
            ),
        )
        _set_if_none(
            stint,
            "dribbles_success",
            _to_optional_int(
                _lookup_value(row, [("Take-Ons", "Succ"), "take-ons_succ", "dribbles_success"])
            ),
        )

    for team_name, player_name, row in _extract_team_player_rows(tables.get("misc")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "cards_yellowred",
            _to_optional_int(
                _lookup_value(row, [("Performance", "2CrdY"), "2crdy", "cards_yellowred"])
            ),
        )
        _set_if_none(
            stint,
            "fouls_committed",
            _to_optional_int(
                _lookup_value(row, [("Performance", "Fls"), "fls", "fouls_committed"])
            ),
        )
        _set_if_none(
            stint,
            "fouls_drawn",
            _to_optional_int(_lookup_value(row, [("Performance", "Fld"), "fld", "fouls_drawn"])),
        )
        _set_if_none(
            stint,
            "penalty_won",
            _to_optional_int(
                _lookup_value(row, [("Performance", "PKwon"), "pkwon", "penalty_won"])
            ),
        )
        _set_if_none(
            stint,
            "penalty_committed",
            _to_optional_int(
                _lookup_value(row, [("Performance", "PKcon"), "pkcon", "penalty_committed"])
            ),
        )
        aerial_won = _to_optional_int(
            _lookup_value(row, [("Aerial Duels", "Won"), "aerial duels_won", "won"])
        )
        aerial_lost = _to_optional_int(
            _lookup_value(row, [("Aerial Duels", "Lost"), "aerial duels_lost", "lost"])
        )
        if aerial_won is not None and aerial_lost is not None:
            _set_if_none(stint, "duels_won", aerial_won)
            _set_if_none(stint, "duels_total", aerial_won + aerial_lost)

    for team_name, player_name, row in _extract_team_player_rows(tables.get("keepers")):
        stint = _get_stint(team_name, player_name)
        _set_if_none(
            stint,
            "goals_conceded",
            _to_optional_int(_lookup_value(row, [("Performance", "GA"), "ga", "goals_conceded"])),
        )
        _set_if_none(
            stint,
            "saves",
            _to_optional_int(_lookup_value(row, [("Performance", "Saves"), "saves"])),
        )
        _set_if_none(
            stint,
            "penalty_saved",
            _to_optional_int(
                _lookup_value(row, [("Penalty Kicks", "PKsv"), "pksv", "penalty_saved"])
            ),
        )

    for stint in stints.values():
        pk_att = stint.get("_pk_att")
        pk_scored = stint.get("penalty_scored")
        if pk_att is not None and pk_scored is not None and pk_att >= pk_scored:
            _set_if_none(stint, "penalty_missed", pk_att - pk_scored)

    return stints


def extract_understat_stints(
    df: pd.DataFrame | None,
) -> dict[tuple[int, int], dict[str, Any]]:
    """Normalize Understat player season DataFrame into grain-keyed stint dictionaries."""
    stints: dict[tuple[int, int], dict[str, Any]] = {}
    for team_name, player_name, row in _extract_team_player_rows(df):
        key = (deterministic_player_id(player_name), deterministic_team_id(team_name))
        stint = stints.setdefault(key, _empty_stint(player_name, team_name))
        _set_if_none(
            stint,
            "position_raw",
            map_soccerdata_position(_lookup_value(row, ["position", "pos"])),
        )
        _set_if_none(
            stint,
            "appearances",
            _to_optional_int(_lookup_value(row, ["games", "appearances"])),
        )
        _set_if_none(
            stint,
            "minutes",
            _to_optional_int(_lookup_value(row, ["time", "minutes", "min"])),
        )
        _set_if_none(
            stint,
            "goals_total",
            _to_optional_int(_lookup_value(row, ["goals", "gls"])),
        )
        _set_if_none(
            stint,
            "assists",
            _to_optional_int(_lookup_value(row, ["assists", "ast"])),
        )
        _set_if_none(
            stint,
            "shots_total",
            _to_optional_int(_lookup_value(row, ["shots", "sh"])),
        )
        _set_if_none(
            stint,
            "passes_key",
            _to_optional_int(_lookup_value(row, ["key_passes", "kp"])),
        )
        _set_if_none(
            stint,
            "cards_yellow",
            _to_optional_int(_lookup_value(row, ["yellow_cards", "crdy"])),
        )
        _set_if_none(
            stint,
            "cards_red",
            _to_optional_int(_lookup_value(row, ["red_cards", "crdr"])),
        )
        _set_if_none(
            stint,
            "xg",
            _to_optional_float(_lookup_value(row, ["xg", "expected_goals"])),
        )
        _set_if_none(
            stint,
            "npxg",
            _to_optional_float(_lookup_value(row, ["npxg", "non_penalty_xg"])),
        )
        _set_if_none(
            stint,
            "xa",
            _to_optional_float(_lookup_value(row, ["xa", "expected_assists"])),
        )
    return stints


def merge_fbref_and_understat_stints(
    fbref_stints: Mapping[tuple[int, int], dict[str, Any]],
    understat_stints: Mapping[tuple[int, int], dict[str, Any]],
) -> dict[tuple[int, int], dict[str, Any]]:
    """Fill only None fields in FBref stints from Understat, or fall back to Understat when empty."""
    if not fbref_stints:
        return {grain: dict(stint) for grain, stint in understat_stints.items()}

    merged: dict[tuple[int, int], dict[str, Any]] = {
        grain: dict(stint) for grain, stint in fbref_stints.items()
    }
    for grain, u_stint in understat_stints.items():
        if grain not in merged:
            continue
        target = merged[grain]
        for field in _STAT_FIELDS:
            if field in {"player_name", "team_name"}:
                continue
            _set_if_none(target, field, u_stint.get(field))
    return merged


def _stint_to_api_football_stat(
    stint: Mapping[str, Any],
    *,
    team_id: int,
    league_id: int,
    league_name: str,
    league_country: str,
    season: int,
) -> dict[str, Any]:
    """Convert one normalized stint dict to an API-Football statistics block."""
    appearances = stint.get("appearances")
    penalty_committed = stint.get("penalty_committed")
    return {
        "team": {
            "id": team_id,
            "name": stint["team_name"],
            "logo": None,
        },
        "league": {
            "id": league_id,
            "name": league_name,
            "country": league_country,
            "logo": None,
            "flag": None,
            "season": season,
        },
        "games": {
            "appearences": appearances,
            "lineups": stint.get("lineups"),
            "minutes": stint.get("minutes"),
            "number": None,
            "position": stint.get("position_raw"),
            "rating": None,
            "captain": None,
        },
        "substitutes": {
            "in": None,
            "out": None,
            "bench": None,
        },
        "shots": {
            "total": stint.get("shots_total"),
            "on": stint.get("shots_on"),
        },
        "goals": {
            "total": stint.get("goals_total"),
            "conceded": stint.get("goals_conceded"),
            "assists": stint.get("assists"),
            "saves": stint.get("saves"),
        },
        "passes": {
            "total": stint.get("passes_total"),
            "key": stint.get("passes_key"),
            "accuracy": stint.get("passes_accuracy"),
        },
        "tackles": {
            "total": stint.get("tackles_total"),
            "blocks": stint.get("tackles_blocks"),
            "interceptions": stint.get("tackles_interceptions"),
        },
        "duels": {
            "total": stint.get("duels_total"),
            "won": stint.get("duels_won"),
        },
        "dribbles": {
            "attempts": stint.get("dribbles_attempts"),
            "success": stint.get("dribbles_success"),
            "past": stint.get("dribbles_past"),
        },
        "fouls": {
            "drawn": stint.get("fouls_drawn"),
            "committed": stint.get("fouls_committed"),
        },
        "cards": {
            "yellow": stint.get("cards_yellow"),
            "yellowred": stint.get("cards_yellowred"),
            "red": stint.get("cards_red"),
        },
        "penalty": {
            "won": stint.get("penalty_won"),
            "commited": penalty_committed,
            "scored": stint.get("penalty_scored"),
            "missed": stint.get("penalty_missed"),
            "saved": stint.get("penalty_saved"),
        },
        "expected": {
            "xg": stint.get("xg"),
            "npxg": stint.get("npxg"),
            "xa": stint.get("xa"),
        },
    }


def build_players_envelope(
    stints: Mapping[tuple[int, int], Mapping[str, Any]],
    *,
    league_id: int,
    league_name: str,
    league_country: str,
    season: int,
    params: dict[str, Any],
    search: str | None = None,
    player_id: int | None = None,
) -> dict[str, Any]:
    """Build an API-Football-compatible /players response dict preserving 0 vs None and grain."""
    folded_query = fold_canonical_name(search) if search and search.strip() else None

    grouped: dict[int, list[tuple[int, Mapping[str, Any]]]] = {}
    for (pid, tid), stint in sorted(stints.items(), key=lambda entry: entry[0]):
        if player_id is not None and pid != player_id:
            continue
        if folded_query is not None and folded_query not in fold_canonical_name(stint["player_name"]):
            continue
        grouped.setdefault(pid, []).append((tid, stint))

    response_items: list[dict[str, Any]] = []
    for pid in sorted(grouped):
        player_stints = grouped[pid]
        _, lead = player_stints[0]
        age = next((s.get("age") for _, s in player_stints if s.get("age") is not None), None)
        nationality = next(
            (s.get("nationality") for _, s in player_stints if s.get("nationality") is not None),
            None,
        )
        player_block = {
            "id": pid,
            "name": lead["player_name"],
            "firstname": None,
            "lastname": None,
            "age": age,
            "birth": {"date": None, "place": None, "country": None},
            "nationality": nationality,
            "height": None,
            "weight": None,
            "injured": None,
            "photo": None,
        }
        statistics_blocks = [
            _stint_to_api_football_stat(
                stint,
                team_id=tid,
                league_id=league_id,
                league_name=league_name,
                league_country=league_country,
                season=season,
            )
            for tid, stint in player_stints
        ]
        response_items.append({"player": player_block, "statistics": statistics_blocks})

    return {
        "get": "players",
        "parameters": params,
        "errors": [],
        "results": len(response_items),
        "paging": {"current": 1, "total": 1},
        "response": response_items,
    }
