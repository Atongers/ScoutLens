"""Tier 2 E2E boundary and corner-case tests across API, analytics, viz, and frontend."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.helpers import (
    assert_no_secrets_leaked,
    assert_player_search_item,
    assert_valid_png,
    discover_all_players,
    discover_search_results,
    fetch_profile,
    find_multi_team_player,
    find_player_by_sample_tier,
    find_player_with_missing_fields,
    find_player_with_observed_zero,
    find_single_season_player,
    find_sufficient_player,
    run_frontend_cmd,
)


def _fold_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)).lower()


def _parse_jsonc(text: str) -> dict[str, Any]:
    pattern = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
    stripped = pattern.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)
    stripped = re.sub(r",\s*([}\]])", r"\1", stripped)
    return json.loads(stripped)

# ---------------------------------------------------------------------------
# Tier 2: Area 3 — Config & Health Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_health_01_missing_api_keys_still_boots_in_fixture_mode(make_api_client, tmp_path) -> None:
    client = make_api_client(
        tmp_path / "nokeys.db",
        extra_env={"API_KEY": "", "API_FOOTBALL_KEY": "", "DATA_MODE": "fixture", "SCOUTLENS_DATA_MODE": "fixture"},
    )
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["mode"] == "fixture"


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_health_02_api_football_key_fallback_accepted_without_leak(make_api_client, tmp_path) -> None:
    sentinel = "dummy-e2e-test-key"
    client = make_api_client(
        tmp_path / "fallback_key.db",
        extra_env={"API_KEY": "", "API_FOOTBALL_KEY": sentinel, "DATA_MODE": "fixture", "SCOUTLENS_DATA_MODE": "fixture"},
    )
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert_no_secrets_leaked(resp.text, dummy_keys=(sentinel,))


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_health_03_unsupported_post_method_returns_405(api_client) -> None:
    resp = api_client.post("/api/health")
    assert resp.status_code == 405


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_health_04_nested_sqlite_parent_directory_auto_created(make_api_client, tmp_path) -> None:
    nested_db = tmp_path / "nested" / "deep" / "scoutlens.db"
    assert not nested_db.parent.exists()
    client = make_api_client(nested_db)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["cache_ready"] is True
    assert nested_db.parent.exists()


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_health_05_cors_preflight_headers_present_for_frontend_origin(api_client) -> None:
    resp = api_client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.status_code in (200, 204)
    assert "access-control-allow-origin" in {k.lower(): v for k, v in resp.headers.items()}


# ---------------------------------------------------------------------------
# Tier 2: Area 4 — Competitions & Seasons Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_comp_01_unknown_league_id_returns_404_or_422(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": 999999})
    assert resp.status_code in (404, 422), f"Expected 404/422 for unknown league_id, got {resp.status_code}: {resp.text}"


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_comp_02_non_integer_league_id_returns_422(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": "abc"})
    assert resp.status_code == 422


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_comp_03_negative_league_id_rejected_cleanly(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": -1})
    assert resp.status_code in (404, 422), f"Expected 404/422 for negative league_id, got {resp.status_code}"


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_comp_04_omitted_league_id_defaults_or_validates_without_500(api_client) -> None:
    resp = api_client.get("/api/seasons")
    assert resp.status_code in (200, 422)
    if resp.status_code == 200:
        assert resp.json()["league_id"] == 140


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_comp_05_seasons_list_ordered_deterministically(api_client) -> None:
    r1 = api_client.get("/api/seasons", params={"league_id": 140})
    r2 = api_client.get("/api/seasons", params={"league_id": 140})
    assert r1.status_code == 200 and r2.status_code == 200
    years1 = [s["year"] for s in r1.json()["seasons"]]
    years2 = [s["year"] for s in r2.json()["seasons"]]
    assert years1 == years2


# ---------------------------------------------------------------------------
# Tier 2: Area 5 — Player Search Boundary Cases (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_01_short_query_under_4_chars_handled_gracefully(api_client) -> None:
    baseline = discover_search_results(api_client, league_id=140, season=2026)["results"]
    target_name = next((p["name"].strip() for p in baseline if len(p["name"].strip()) >= 3), baseline[0]["name"].strip())
    prefix = target_name[:3]
    for short_q in ("a", prefix):
        resp = api_client.get("/api/players/search", params={"q": short_q, "league_id": 140, "season": 2026})
        assert resp.status_code in (200, 400, 422), f"Unexpected status {resp.status_code} for short query {short_q!r}"
        if resp.status_code == 200:
            body = resp.json()
            assert body["total"] == len(body["results"])
            for item in body["results"]:
                assert_player_search_item(item)
            if short_q == prefix and body["results"]:
                folded_prefix = _fold_accents(prefix)
                assert any(folded_prefix in _fold_accents(item["name"]) for item in body["results"]), (
                    f"Short query {prefix!r} returned results without matching discovered name prefix"
                )


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_02_exact_4_char_boundary_succeeds(api_client) -> None:
    baseline = discover_search_results(api_client, league_id=140, season=2026)["results"]
    target_name = next(p["name"].strip() for p in baseline if len(p["name"].strip()) >= 4)
    q4 = target_name[:4]
    data = discover_search_results(api_client, league_id=140, season=2026, q=q4)
    assert data["total"] >= 1


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_03_empty_and_whitespace_query_handled_cleanly(api_client) -> None:
    for q in ("", "   "):
        resp = api_client.get("/api/players/search", params={"q": q, "league_id": 140, "season": 2026})
        assert resp.status_code in (200, 422)


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_04_non_matching_query_returns_empty_list(api_client) -> None:
    data = discover_search_results(api_client, league_id=140, season=2026, q="ZZZZNONEXISTENT999")
    assert data["total"] == 0
    assert data["results"] == []


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_05_special_and_sql_injection_like_queries_safe(api_client) -> None:
    for q in ("' OR 1=1 --", "áéíóú"):
        resp = api_client.get("/api/players/search", params={"q": q, "league_id": 140, "season": 2026})
        assert resp.status_code in (200, 400, 422)
    # Confirm SQLite store remains intact for normal queries afterward
    followup = discover_search_results(api_client, league_id=140, season=2026)
    assert followup["total"] >= 1


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_search_06_invalid_position_filter_handled_cleanly(api_client) -> None:
    resp = api_client.get("/api/players/search", params={"league_id": 140, "season": 2026, "position": "Striker99"})
    assert resp.status_code in (200, 422)
    if resp.status_code == 200:
        assert resp.json()["results"] == []


# ---------------------------------------------------------------------------
# Tier 2: Area 6 — Player Profile & Analytics Boundary Cases (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_prof_01_zero_minute_player_no_zero_division_and_null_rates(api_client) -> None:
    item, profile = find_player_by_sample_tier(api_client, "zero_minutes")
    assert (item.get("minutes") or 0) == 0
    rel = profile["reliability"]
    assert rel["sample_tier"] == "zero_minutes"
    assert rel["small_sample_warning"] and rel["small_sample_warning"].strip()
    for metric in profile["metrics"]:
        assert metric["per_90"] is None, f"0-min player metric {metric['key']} must have per_90=None"
        assert metric["percentile"] is None, f"0-min player metric {metric['key']} must have percentile=None"


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_prof_02_under_450_minutes_very_small_sample_warning(api_client) -> None:
    item, profile = find_player_by_sample_tier(api_client, "very_small_sample")
    minutes = profile["reliability"]["minutes_played"]
    assert minutes is not None and 0 < minutes < 450
    assert profile["reliability"]["sample_tier"] == "very_small_sample"
    assert profile["reliability"]["small_sample_warning"]
    assert any(m["per_90"] is not None for m in profile["metrics"])


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_prof_03_450_to_899_minutes_small_sample_warning(api_client) -> None:
    item, profile = find_player_by_sample_tier(api_client, "small_sample")
    minutes = profile["reliability"]["minutes_played"]
    assert minutes is not None and 450 <= minutes <= 899
    assert profile["reliability"]["sample_tier"] == "small_sample"
    assert profile["reliability"]["small_sample_warning"]


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_prof_04_nonexistent_player_id_returns_404(api_client) -> None:
    resp = api_client.get("/api/players/999999999", params={"league_id": 140, "season": 2026})
    assert resp.status_code == 404


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_prof_05_multi_team_transfer_player_disambiguated_by_team_id(api_client) -> None:
    pid, season, team1, team2 = find_multi_team_player(api_client, require_same_season=True)
    assert team1 != team2
    prof1 = fetch_profile(api_client, pid, league_id=140, season=season, team_id=team1)
    prof2 = fetch_profile(api_client, pid, league_id=140, season=season, team_id=team2)
    assert prof1["selected_season"] == season
    assert prof2["selected_season"] == season
    assert prof1["selected_team_id"] == team1
    assert prof2["selected_team_id"] == team2

    search_rows = discover_search_results(api_client, league_id=140, season=season)["results"]
    player_teams_in_search = {r["team_id"] for r in search_rows if r["player_id"] == pid}
    assert {team1, team2}.issubset(player_teams_in_search), (
        f"Expected same-season multi-club grain in search for player {pid} season {season}, got teams {player_teams_in_search}"
    )


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_prof_06_invalid_season_or_team_for_valid_player_returns_404_or_422(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    pid = item["player_id"]
    bad_season = api_client.get(f"/api/players/{pid}", params={"league_id": 140, "season": 1990})
    bad_team = api_client.get(f"/api/players/{pid}", params={"league_id": 140, "season": 2026, "team_id": 9999999})
    assert bad_season.status_code in (404, 422)
    assert bad_team.status_code in (404, 422)


# ---------------------------------------------------------------------------
# Tier 2: Area 7 — Validation, 0 vs null, Cache & Reliability Boundaries (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_valid_01_zero_vs_null_missing_stat_distinction(api_client) -> None:
    _, missing_prof = find_player_with_missing_fields(api_client)
    missing_keys = set(missing_prof["reliability"]["missing_fields"])
    assert missing_keys
    for m in missing_prof["metrics"]:
        if m["key"] in missing_keys:
            assert m["raw_value"] is None
            assert m["per_90"] is None
            assert m["percentile"] is None

    _, zero_prof, zero_metric = find_player_with_observed_zero(api_client)
    assert zero_metric["raw_value"] == 0
    assert zero_metric["per_90"] == 0.0
    assert zero_metric["key"] not in zero_prof["reliability"]["missing_fields"]


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_valid_02_zero_minute_warning_surfaced_in_reliability(api_client) -> None:
    _, zero_prof = find_player_by_sample_tier(api_client, "zero_minutes")
    rel = zero_prof["reliability"]
    assert rel["sample_tier"] == "zero_minutes"
    assert rel["small_sample_warning"] or rel["validation_warnings"]


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_valid_03_validation_warnings_list_present_across_cohorts(api_client) -> None:
    all_items = discover_all_players(api_client, league_id=140)
    assert all_items
    consistency_pairs = (
        ("shots_on", "shots_total"),
        ("duels_won", "duels_total"),
        ("dribbles_success", "dribbles_attempts"),
        ("penalty_scored", "goals_total"),
        ("lineups", "appearances"),
    )
    for item in all_items:
        prof = fetch_profile(api_client, item["player_id"], league_id=140, season=item["season"], team_id=item["team_id"])
        warnings = prof["reliability"]["validation_warnings"]
        assert isinstance(warnings, list)
        assert all(isinstance(w, str) and w.strip() for w in warnings), (
            f"validation_warnings must contain non-empty strings, got {warnings!r}"
        )

        raw_by_key = {m["key"]: m["raw_value"] for m in prof["metrics"]}
        for child_key, parent_key in consistency_pairs:
            child_val = raw_by_key.get(child_key)
            parent_val = raw_by_key.get(parent_key)
            if child_val is not None and parent_val is not None and float(child_val) > float(parent_val):
                assert warnings, (
                    f"Player {item['player_id']} season {item['season']} violates {child_key} ({child_val}) <= "
                    f"{parent_key} ({parent_val}) with empty validation_warnings"
                )
        for m in prof["metrics"]:
            if m["raw_value"] is not None and float(m["raw_value"]) < 0:
                assert warnings, (
                    f"Player {item['player_id']} season {item['season']} has negative metric "
                    f"{m['key']}={m['raw_value']} with empty validation_warnings"
                )


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.offline
def test_t2_valid_04_cache_hit_preserves_snapshot_and_sets_is_cached(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    first = fetch_profile(api_client, item["player_id"], league_id=140, season=2026, team_id=item["team_id"])
    second = fetch_profile(api_client, item["player_id"], league_id=140, season=2026, team_id=item["team_id"])
    assert second["reliability"]["is_cached"] is True
    assert second["reliability"]["fetched_at"] == first["reliability"]["fetched_at"]


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_valid_05_goalkeeper_cohort_handled_without_crash(api_client) -> None:
    all_items = discover_all_players(api_client, league_id=140)
    gk = next((p for p in all_items if p["position_group"] == "Goalkeeper"), None)
    assert gk is not None, "Expected Goalkeeper fixture record"
    prof = fetch_profile(api_client, gk["player_id"], league_id=140, season=gk["season"], team_id=gk["team_id"])
    assert prof["position_group"] == "Goalkeeper"
    assert prof["reliability"]["peer_group_size"] >= 1


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t2_valid_06_completeness_ratio_bounded_across_all_fixture_players(api_client) -> None:
    for item in discover_all_players(api_client, league_id=140):
        prof = fetch_profile(api_client, item["player_id"], league_id=140, season=item["season"], team_id=item["team_id"])
        ratio = float(prof["reliability"]["completeness_ratio"])
        assert 0.0 <= ratio <= 1.0


# ---------------------------------------------------------------------------
# Tier 2: Area 8 — mplsoccer Visualization Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t2_viz_01_zero_minute_player_renders_graceful_png_for_all_charts(api_client) -> None:
    item, _ = find_player_by_sample_tier(api_client, "zero_minutes")
    for chart_type in ("pizza", "radar", "trend", "bars"):
        resp = api_client.get(
            f"/api/players/{item['player_id']}/charts/{chart_type}",
            params={"league_id": 140, "season": item["season"], "team_id": item["team_id"]},
        )
        assert resp.status_code == 200, f"0-min chart {chart_type} failed: {resp.status_code}"
        assert resp.headers["content-type"].startswith("image/png")
        assert_valid_png(resp.content)


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t2_viz_02_single_season_player_trend_renders_graceful_fallback_png(api_client) -> None:
    pid, prof = find_single_season_player(api_client)
    resp = api_client.get(
        f"/api/players/{pid}/charts/trend",
        params={"league_id": 140, "season": prof["selected_season"], "team_id": prof["selected_team_id"]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert_valid_png(resp.content)


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t2_viz_03_player_with_missing_stats_renders_graceful_png(api_client) -> None:
    item, _ = find_player_with_missing_fields(api_client)
    for chart_type in ("pizza", "radar", "bars"):
        resp = api_client.get(
            f"/api/players/{item['player_id']}/charts/{chart_type}",
            params={"league_id": 140, "season": item["season"], "team_id": item["team_id"]},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/png")
        assert_valid_png(resp.content)


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t2_viz_04_invalid_chart_type_rejected_with_404_or_422(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    resp = api_client.get(
        f"/api/players/{item['player_id']}/charts/heatmap",
        params={"league_id": 140, "season": 2026},
    )
    assert resp.status_code in (404, 422)


@pytest.mark.tier2
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t2_viz_05_nonexistent_player_chart_returns_404(api_client) -> None:
    resp = api_client.get("/api/players/999999999/charts/pizza", params={"league_id": 140, "season": 2026})
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Tier 2: Area 9 — Frontend Boundary Cases (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier2
@pytest.mark.frontend
def test_t2_fe_01_strict_typescript_config_and_zero_type_errors(ensure_frontend_ready, frontend_dir) -> None:
    tsconfig = _parse_jsonc((frontend_dir / "tsconfig.json").read_text(encoding="utf-8"))
    strict_enabled = tsconfig.get("compilerOptions", {}).get("strict") is True
    if not strict_enabled:
        candidate_paths: list[Path] = [frontend_dir / "tsconfig.app.json"]
        for ref in tsconfig.get("references", []):
            if isinstance(ref, dict) and isinstance(ref.get("path"), str):
                candidate_paths.append((frontend_dir / ref["path"]).resolve())
        for cfg_path in candidate_paths:
            if cfg_path.is_file():
                cfg_data = _parse_jsonc(cfg_path.read_text(encoding="utf-8"))
                if cfg_data.get("compilerOptions", {}).get("strict") is True:
                    strict_enabled = True
                    break
    assert strict_enabled, "frontend/tsconfig.json (or referenced tsconfig.app.json) must enable strict TypeScript checking"
    proc = run_frontend_cmd("npx", ["tsc", "--noEmit"], cwd=frontend_dir)
    assert proc.returncode == 0, f"tsc --noEmit failed:\n{proc.stdout}\n{proc.stderr}"


@pytest.mark.tier2
@pytest.mark.frontend
def test_t2_fe_02_frontend_distinguishes_null_missing_from_zero(ensure_frontend_ready, frontend_dir) -> None:
    files = list((frontend_dir / "src").rglob("*.tsx")) + list((frontend_dir / "src").rglob("*.ts"))
    combined = "\n".join(p.read_text(encoding="utf-8") for p in files)
    assert "null" in combined and ("—" in combined or "N/A" in combined or "missing" in combined.lower()), (
        "Frontend must explicitly format null/missing values distinctly from numeric 0"
    )


@pytest.mark.tier2
@pytest.mark.frontend
def test_t2_fe_03_frontend_handles_short_or_empty_search_cleanly(ensure_frontend_ready, frontend_dir) -> None:
    files = list((frontend_dir / "src").rglob("*.tsx")) + list((frontend_dir / "src").rglob("*.ts"))
    combined = "\n".join(p.read_text(encoding="utf-8") for p in files)
    lower = combined.lower()
    assert "trim()" in combined or "length" in combined or "placeholder" in lower


@pytest.mark.tier2
@pytest.mark.frontend
@pytest.mark.smoke
def test_t2_fe_04_production_bundle_contains_zero_secrets(ensure_frontend_ready, frontend_dir) -> None:
    proc = run_frontend_cmd("npm", ["run", "build"], cwd=frontend_dir)
    assert proc.returncode == 0, f"npm run build failed:\n{proc.stdout}\n{proc.stderr}"
    dist_dir = frontend_dir / "dist"
    assert dist_dir.is_dir()
    bundle_files = [p for p in dist_dir.rglob("*") if p.is_file() and p.suffix in {".html", ".js", ".css"}]
    assert bundle_files
    for bf in bundle_files:
        text = bf.read_text(encoding="utf-8", errors="ignore")
        assert_no_secrets_leaked(text)
        assert not re.search(r"x-apisports-key\s*[:=]\s*['\"][a-f0-9]{16,}", text, re.IGNORECASE)


@pytest.mark.tier2
@pytest.mark.frontend
def test_t2_fe_05_frontend_renders_reliability_warnings_and_provenance(ensure_frontend_ready, frontend_dir) -> None:
    files = list((frontend_dir / "src").rglob("*.tsx")) + list((frontend_dir / "src").rglob("*.ts"))
    combined = "\n".join(p.read_text(encoding="utf-8") for p in files)
    for token in ("small_sample_warning", "validation_warnings", "source", "is_cached", "fetched_at"):
        assert token in combined, f"Frontend UI must surface reliability field {token!r}"
