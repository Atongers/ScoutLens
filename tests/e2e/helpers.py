"""Opaque-box E2E validation helpers, cohort discovery, and CLI runners."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import socket
import struct
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
VALID_MODES = {"fixture", "live", "auto"}
VALID_SOURCES = {"local-fixture", "sqlite-cache", "api-football"}
VALID_SAMPLE_TIERS = {"zero_minutes", "very_small_sample", "small_sample", "sufficient"}
VALID_CHART_TYPES = ("pizza", "radar", "trend", "bars")
POST_PHASE2_FORBIDDEN_TERMS = (
    "hidden_gem_score",
    "hiddengemscore",
    "similarity",
    "market_value_prediction",
    "live_match",
    "betting",
)

# Regexes to detect accidentally exposed API keys (never reading .env itself)
SECRET_LEAK_PATTERNS = (
    re.compile(r"(?i)(?:api_key|api_football_key|x-apisports-key)\s*[:=]\s*['\"]?[a-f0-9]{24,}['\"]?"),
    re.compile(r"\b[a-f0-9]{32}\b", re.IGNORECASE),
)


def assert_valid_png(data: bytes, min_width: int = 100, min_height: int = 100) -> tuple[int, int]:
    """Validate PNG magic header and IHDR chunk dimensions."""
    assert isinstance(data, (bytes, bytearray)), f"Expected bytes, got {type(data)}"
    assert len(data) >= 24, f"PNG payload too short ({len(data)} bytes)"
    assert data[:8] == PNG_MAGIC, f"Invalid PNG magic header: {data[:8]!r}"
    assert data[12:16] == b"IHDR", f"Expected IHDR chunk at offset 12, got {data[12:16]!r}"
    width, height = struct.unpack(">II", data[16:24])
    assert width >= min_width, f"PNG width {width} < {min_width}"
    assert height >= min_height, f"PNG height {height} < {min_height}"
    return width, height


def parse_iso8601(timestamp: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string (supports trailing 'Z')."""
    assert isinstance(timestamp, str) and timestamp.strip(), f"Invalid timestamp: {timestamp!r}"
    normalized = timestamp.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)


def assert_no_secrets_leaked(text: str, dummy_keys: tuple[str, ...] = ("dummy-e2e-test-key",)) -> None:
    """Ensure neither injected dummy keys nor real hex API-Football tokens appear in output."""
    for dummy in dummy_keys:
        assert dummy not in text, f"Test API key placeholder leaked into output: {dummy}"
    for pattern in SECRET_LEAK_PATTERNS:
        match = pattern.search(text)
        assert match is None, f"Potential API secret token pattern leaked: {match.group(0)[:12]}..."


def assert_no_post_phase2_features(payload: Any) -> None:
    """Ensure post-Phase-2 features remain deferred out of v0.1 MVP contracts."""
    serialized = repr(payload).lower()
    for term in POST_PHASE2_FORBIDDEN_TERMS:
        assert term not in serialized, f"Post-Phase-2 scope creep detected: {term!r}"


def assert_player_search_item(item: dict[str, Any]) -> None:
    """Validate PlayerSearchItem contract fields from PROJECT.md."""
    required = {
        "player_id",
        "name",
        "age",
        "nationality",
        "photo",
        "team_id",
        "team_name",
        "league_id",
        "season",
        "position_group",
        "minutes",
        "appearances",
        "sample_tier",
        "source",
    }
    missing = required - set(item.keys())
    assert not missing, f"PlayerSearchItem missing keys: {sorted(missing)}"
    assert isinstance(item["player_id"], int)
    assert isinstance(item["name"], str) and item["name"].strip()
    assert isinstance(item["team_id"], int)
    assert isinstance(item["team_name"], str) and item["team_name"].strip()
    assert isinstance(item["league_id"], int)
    assert isinstance(item["season"], int)
    assert item["sample_tier"] in VALID_SAMPLE_TIERS, f"Unexpected sample_tier: {item['sample_tier']}"
    assert item["source"] in VALID_SOURCES, f"Unexpected source: {item['source']}"


def assert_reliability_schema(reliability: dict[str, Any]) -> None:
    """Validate ReliabilityMetadata contract fields from PROJECT.md."""
    required = {
        "fetched_at",
        "source",
        "is_cached",
        "completeness_ratio",
        "missing_fields",
        "validation_warnings",
        "minutes_played",
        "sample_tier",
        "small_sample_warning",
        "peer_group_size",
    }
    missing = required - set(reliability.keys())
    assert not missing, f"ReliabilityMetadata missing keys: {sorted(missing)}"
    parse_iso8601(reliability["fetched_at"])
    assert reliability["source"] in VALID_SOURCES
    assert isinstance(reliability["is_cached"], bool)
    ratio = reliability["completeness_ratio"]
    assert isinstance(ratio, (int, float)) and 0.0 <= float(ratio) <= 1.0, f"Bad completeness_ratio: {ratio}"
    assert isinstance(reliability["missing_fields"], list)
    assert isinstance(reliability["validation_warnings"], list)
    assert reliability["minutes_played"] is None or isinstance(reliability["minutes_played"], int)
    assert reliability["sample_tier"] in VALID_SAMPLE_TIERS
    assert reliability["small_sample_warning"] is None or isinstance(reliability["small_sample_warning"], str)
    assert isinstance(reliability["peer_group_size"], int) and reliability["peer_group_size"] >= 0


def assert_player_profile_schema(profile: dict[str, Any]) -> None:
    """Validate PlayerProfileResponse contract fields from PROJECT.md."""
    required = {
        "player",
        "selected_season",
        "selected_team_id",
        "available_seasons",
        "position_group",
        "reliability",
        "metrics",
        "available_charts",
    }
    missing = required - set(profile.keys())
    assert not missing, f"PlayerProfileResponse missing keys: {sorted(missing)}"

    bio = profile["player"]
    for bio_key in ("id", "name", "firstname", "lastname", "age", "nationality", "height_cm", "weight_kg", "photo", "injured"):
        assert bio_key in bio, f"Player bio missing key: {bio_key}"

    assert isinstance(profile["selected_season"], int)
    assert isinstance(profile["selected_team_id"], int)
    assert isinstance(profile["available_seasons"], list) and len(profile["available_seasons"]) >= 1
    assert isinstance(profile["position_group"], str) and profile["position_group"]
    assert_reliability_schema(profile["reliability"])

    metrics = profile["metrics"]
    assert isinstance(metrics, list) and len(metrics) >= 1
    metric_keys = {"key", "label", "category", "raw_value", "per_90", "percentile", "peer_median_per_90", "lower_is_better", "unit"}
    for m in metrics:
        m_missing = metric_keys - set(m.keys())
        assert not m_missing, f"MetricBreakdown missing keys: {sorted(m_missing)}"
        assert isinstance(m["lower_is_better"], bool)

    charts = profile["available_charts"]
    assert isinstance(charts, list) and len(charts) >= 3
    for ch in charts:
        for ch_key in ("chart_type", "title", "description", "url"):
            assert ch_key in ch, f"ChartDescriptor missing key: {ch_key}"


def discover_search_results(
    client: Any,
    league_id: int = 140,
    season: int | None = 2026,
    position: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """Query /api/players/search via opaque HTTP interface."""
    params: dict[str, Any] = {"league_id": league_id}
    if season is not None:
        params["season"] = season
    if position is not None:
        params["position"] = position
    if q is not None:
        params["q"] = q
    resp = client.get("/api/players/search", params=params)
    assert resp.status_code == 200, f"Search failed ({resp.status_code}): {resp.text}"
    data = resp.json()
    assert "results" in data and "total" in data
    assert data["total"] == len(data["results"])
    return data


def discover_all_players(client: Any, league_id: int = 140, seasons: tuple[int, ...] = (2026, 2025)) -> list[dict[str, Any]]:
    """Collect fixture player search entries across requested seasons without hardcoding IDs."""
    items: list[dict[str, Any]] = []
    seen_grains: set[tuple[int, int, int, int]] = set()
    for season in seasons:
        payload = discover_search_results(client, league_id=league_id, season=season)
        for row in payload["results"]:
            grain = (row["player_id"], row["team_id"], row["league_id"], row["season"])
            if grain not in seen_grains:
                seen_grains.add(grain)
                items.append(row)
    assert items, f"No fixture players discovered for league_id={league_id}, seasons={seasons}"
    return items


def fetch_profile(
    client: Any,
    player_id: int,
    league_id: int = 140,
    season: int | None = None,
    team_id: int | None = None,
) -> dict[str, Any]:
    """Fetch /api/players/{player_id} and verify HTTP 200."""
    params: dict[str, Any] = {"league_id": league_id}
    if season is not None:
        params["season"] = season
    if team_id is not None:
        params["team_id"] = team_id
    resp = client.get(f"/api/players/{player_id}", params=params)
    assert resp.status_code == 200, f"Profile fetch failed for player={player_id} params={params}: {resp.status_code} {resp.text}"
    return resp.json()


def find_player_by_sample_tier(
    client: Any,
    tier: str,
    league_id: int = 140,
    seasons: tuple[int, ...] = (2026, 2025),
    position: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Find (search_item, profile) matching a specific sample_tier."""
    for item in discover_all_players(client, league_id=league_id, seasons=seasons):
        if position and item["position_group"] != position:
            continue
        if item["sample_tier"] == tier:
            prof = fetch_profile(client, item["player_id"], league_id=league_id, season=item["season"], team_id=item["team_id"])
            return item, prof
    raise AssertionError(f"No fixture player found with sample_tier={tier!r}, position={position!r}, seasons={seasons}")


def find_sufficient_player(
    client: Any,
    league_id: int = 140,
    season: int = 2026,
    position: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Find a sufficient-minute (>=900) player for the given season and optional position."""
    return find_player_by_sample_tier(client, "sufficient", league_id=league_id, seasons=(season,), position=position)


def find_two_season_player(
    client: Any,
    league_id: int = 140,
    position: str | None = None,
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    """Find a player present in both 2025 and 2026 seasons."""
    players_2025 = discover_search_results(client, league_id=league_id, season=2025, position=position)["results"]
    players_2026 = discover_search_results(client, league_id=league_id, season=2026, position=position)["results"]
    ids_2025 = {p["player_id"] for p in players_2025}
    for p26 in players_2026:
        pid = p26["player_id"]
        if pid in ids_2025:
            prof_25 = fetch_profile(client, pid, league_id=league_id, season=2025)
            prof_26 = fetch_profile(client, pid, league_id=league_id, season=2026)
            return pid, prof_25, prof_26
    raise AssertionError(f"No player found across both 2025 and 2026 seasons (position={position!r})")


def find_single_season_player(client: Any, league_id: int = 140) -> tuple[int, dict[str, Any]]:
    """Find a player appearing in only one season."""
    for item in discover_all_players(client, league_id=league_id):
        prof = fetch_profile(client, item["player_id"], league_id=league_id, season=item["season"], team_id=item["team_id"])
        distinct_seasons = {opt["season"] for opt in prof["available_seasons"]}
        if len(distinct_seasons) == 1:
            return item["player_id"], prof
    raise AssertionError("No single-season player found in fixtures")


def find_multi_team_player(
    client: Any,
    league_id: int = 140,
    *,
    require_same_season: bool = False,
) -> tuple[int, int, int, int]:
    """Find a player with >=2 distinct (season, team_id) options where two teams exist.

    Returns (player_id, season, team_id_1, team_id_2) preferring same-season multi-club transfer,
    falling back to cross-season two-club transfer only when require_same_season is False.
    Also verifies that any same-season multi-club entries seen in /api/players/search are preserved
    in the profile's available_seasons (detecting grain collapse).
    """
    all_rows = discover_all_players(client, league_id=league_id)
    search_teams_by_player_season: dict[tuple[int, int], list[int]] = {}
    for row in all_rows:
        key = (row["player_id"], row["season"])
        tids = search_teams_by_player_season.setdefault(key, [])
        if row["team_id"] not in tids:
            tids.append(row["team_id"])

    seen_ids: set[int] = set()
    cross_season_candidate: tuple[int, int, int, int] | None = None
    for item in all_rows:
        pid = item["player_id"]
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        prof = fetch_profile(client, pid, league_id=league_id, season=item["season"])
        opts = prof["available_seasons"]
        by_season: dict[int, list[int]] = {}
        distinct_teams: list[tuple[int, int]] = []
        for opt in opts:
            s = opt["season"]
            tid = opt["team_id"]
            by_season.setdefault(s, [])
            if tid not in by_season[s]:
                by_season[s].append(tid)
            if all(existing_tid != tid for _, existing_tid in distinct_teams):
                distinct_teams.append((s, tid))

        for (search_pid, search_season), search_tids in search_teams_by_player_season.items():
            if search_pid == pid and len(search_tids) >= 2:
                prof_tids = set(by_season.get(search_season, []))
                assert set(search_tids).issubset(prof_tids), (
                    f"Same-season multi-club grain mismatch for player {pid} season {search_season}: "
                    f"search teams {search_tids} vs profile available_seasons {sorted(prof_tids)}"
                )

        for s, tids in by_season.items():
            if len(tids) >= 2:
                return pid, s, tids[0], tids[1]
        if len(distinct_teams) >= 2 and cross_season_candidate is None:
            cross_season_candidate = (pid, distinct_teams[0][0], distinct_teams[0][1], distinct_teams[1][1])

    if not require_same_season and cross_season_candidate is not None:
        return cross_season_candidate
    if require_same_season:
        raise AssertionError("No same-season multi-team transfer player preserved at (player_id, team_id, league_id, season) grain")
    raise AssertionError("No multi-team transfer player found in fixtures")


def find_player_with_missing_fields(client: Any, league_id: int = 140) -> tuple[dict[str, Any], dict[str, Any]]:
    """Find a fixture player with at least one missing (null) field surfaced in reliability.missing_fields."""
    for item in discover_all_players(client, league_id=league_id):
        prof = fetch_profile(client, item["player_id"], league_id=league_id, season=item["season"], team_id=item["team_id"])
        if prof["reliability"]["missing_fields"]:
            return item, prof
    raise AssertionError("No fixture player found with non-empty reliability.missing_fields")


def find_player_with_observed_zero(client: Any, league_id: int = 140) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Find a positive-minute player with at least one observed 0 metric not marked missing."""
    for item in discover_all_players(client, league_id=league_id):
        if (item.get("minutes") or 0) <= 0:
            continue
        prof = fetch_profile(client, item["player_id"], league_id=league_id, season=item["season"], team_id=item["team_id"])
        missing_set = set(prof["reliability"]["missing_fields"])
        for metric in prof["metrics"]:
            if metric["raw_value"] == 0 and metric["key"] not in missing_set:
                return item, prof, metric
    raise AssertionError("No positive-minute fixture player found with an observed 0 metric")


def resolve_node_tool(tool: str) -> list[str]:
    """Resolve npm/npx cleanly on Windows (preferring .cmd) and POSIX."""
    assert tool in {"npm", "npx"}, f"Unsupported node tool: {tool}"
    if os.name == "nt":
        found = shutil.which(f"{tool}.cmd") or shutil.which(tool)
        if found and not found.lower().endswith(".ps1"):
            return [found]
        return ["cmd", "/c", tool]
    found = shutil.which(tool)
    return [found] if found else [tool]


def run_frontend_cmd(tool: str, args: list[str], cwd: Path, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    """Execute npm/npx inside frontend/ with clean stdout/stderr capture."""
    cmd = resolve_node_tool(tool) + args
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def find_free_port() -> int:
    """Bind an ephemeral localhost TCP port and release it for uvicorn smoke startup."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def is_ignored_by_gitignore_rules(rel_path: str, gitignore_lines: list[str]) -> bool:
    """Evaluate .gitignore patterns (including negations like !.env.example) directly."""
    ignored = False
    norm = rel_path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    basename = norm.split("/")[-1]
    parts = norm.split("/")
    for raw in gitignore_lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pattern = line[1:] if negate else line
        dir_only = pattern.endswith("/")
        pattern_clean = pattern.rstrip("/")
        if pattern_clean.startswith("/"):
            pattern_clean = pattern_clean[1:]

        matched = False
        if dir_only:
            matched = any(fnmatch.fnmatch(part, pattern_clean) for part in parts[:-1]) or (
                norm.startswith(pattern_clean + "/")
            )
        elif "/" in pattern_clean:
            matched = fnmatch.fnmatch(norm, pattern_clean)
        else:
            matched = fnmatch.fnmatch(basename, pattern_clean) or any(fnmatch.fnmatch(part, pattern_clean) for part in parts)

        if matched:
            ignored = not negate
    return ignored
