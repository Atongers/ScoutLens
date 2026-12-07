"""Tier 4 E2E real-world scouting workflows and full-stack build/startup smoke scenarios (6 tests)."""

from __future__ import annotations

import httpx
import pytest

from tests.e2e.helpers import (
    assert_no_post_phase2_features,
    assert_no_secrets_leaked,
    assert_player_profile_schema,
    assert_valid_png,
    discover_search_results,
    fetch_profile,
    find_multi_team_player,
    find_player_by_sample_tier,
    find_player_with_missing_fields,
    find_player_with_observed_zero,
    find_two_season_player,
    is_ignored_by_gitignore_rules,
    run_frontend_cmd,
)


@pytest.mark.tier4
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.viz
@pytest.mark.offline
def test_t4_scen_01_attacker_cross_season_evaluation_2025_vs_2026(api_client) -> None:
    """Scenario 1: Scout evaluates a La Liga Attacker across 2025 (Previous) & 2026 (Current) with all 4 charts."""
    seasons = api_client.get("/api/seasons", params={"league_id": 140}).json()["seasons"]
    years = {s["year"]: s for s in seasons}
    assert years[2025]["is_current"] is False and years[2026]["is_current"] is True

    pid, prof_25, prof_26 = find_two_season_player(api_client, league_id=140, position="Attacker")
    assert_player_profile_schema(prof_25)
    assert_player_profile_schema(prof_26)
    assert prof_25["position_group"] == "Attacker"
    assert prof_26["position_group"] == "Attacker"

    charts = {}
    for chart_type in ("pizza", "radar", "trend", "bars"):
        resp = api_client.get(
            f"/api/players/{pid}/charts/{chart_type}",
            params={"league_id": 140, "season": 2026, "team_id": prof_26["selected_team_id"]},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/png")
        assert_valid_png(resp.content)
        charts[chart_type] = resp.content
    assert len(set(charts.values())) == 4


@pytest.mark.tier4
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.viz
@pytest.mark.offline
def test_t4_scen_02_transferred_player_two_club_evaluation(api_client) -> None:
    """Scenario 2: Scout compares two club stints for a transferred player via team_id disambiguation."""
    pid, season1, team1, team2 = find_multi_team_player(api_client, league_id=140)
    prof1 = fetch_profile(api_client, pid, league_id=140, season=season1, team_id=team1)
    assert_player_profile_schema(prof1)

    opt2 = next(opt for opt in prof1["available_seasons"] if opt["team_id"] == team2)
    season2 = opt2["season"]
    prof2 = fetch_profile(api_client, pid, league_id=140, season=season2, team_id=team2)
    assert_player_profile_schema(prof2)

    assert prof1["selected_team_id"] == team1
    assert prof2["selected_team_id"] == team2

    for chart_type in ("pizza", "radar"):
        r1 = api_client.get(f"/api/players/{pid}/charts/{chart_type}", params={"league_id": 140, "season": season1, "team_id": team1})
        r2 = api_client.get(f"/api/players/{pid}/charts/{chart_type}", params={"league_id": 140, "season": season2, "team_id": team2})
        assert r1.status_code == 200 and r2.status_code == 200
        assert_valid_png(r1.content)
        assert_valid_png(r2.content)
        if prof1["metrics"] != prof2["metrics"]:
            assert r1.content != r2.content, (
                f"{chart_type} PNG bytes identical across distinct club stints (team {team1} vs {team2}) despite differing metrics"
            )


@pytest.mark.tier4
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.viz
@pytest.mark.offline
def test_t4_scen_03_low_minute_wonderkid_and_zero_vs_null_reliability_audit(api_client) -> None:
    """Scenario 3: Scout audits <450-min wonderkid, 0-min player, and 0 vs null metric distinction."""
    _, wonderkid = find_player_by_sample_tier(api_client, "very_small_sample")
    assert wonderkid["reliability"]["sample_tier"] == "very_small_sample"
    assert wonderkid["reliability"]["small_sample_warning"]

    zero_item, zero_prof = find_player_by_sample_tier(api_client, "zero_minutes")
    assert zero_prof["reliability"]["sample_tier"] == "zero_minutes"
    assert zero_prof["reliability"]["small_sample_warning"]
    for m in zero_prof["metrics"]:
        assert m["per_90"] is None
        assert m["percentile"] is None

    for chart_type in ("pizza", "radar", "trend", "bars"):
        resp = api_client.get(
            f"/api/players/{zero_item['player_id']}/charts/{chart_type}",
            params={"league_id": 140, "season": zero_item["season"], "team_id": zero_item["team_id"]},
        )
        assert resp.status_code == 200
        assert_valid_png(resp.content)

    _, missing_prof = find_player_with_missing_fields(api_client)
    assert float(missing_prof["reliability"]["completeness_ratio"]) < 1.0
    _, zero_obs_prof, zero_metric = find_player_with_observed_zero(api_client)
    assert zero_metric["raw_value"] == 0 and zero_metric["per_90"] == 0.0
    assert zero_metric["key"] not in zero_obs_prof["reliability"]["missing_fields"]


@pytest.mark.tier4
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t4_scen_04_offline_fixture_to_png_scouting_journey_and_cache(make_api_client, tmp_path) -> None:
    """Scenario 4: Fresh temp DB offline workflow from /api/health to cached profile and 4 PNGs."""
    client = make_api_client(tmp_path / "journey.db")
    health = client.get("/api/health").json()
    assert health.get("status") == "ok"
    assert health.get("mode") == "fixture"
    assert health.get("cache_ready") is True

    comps = client.get("/api/competitions")
    assert comps.status_code == 200
    seasons = client.get("/api/seasons", params={"league_id": 140})
    assert seasons.status_code == 200

    mids = discover_search_results(client, league_id=140, season=2026, position="Midfielder")["results"]
    defs = discover_search_results(client, league_id=140, season=2026, position="Defender")["results"]
    assert mids and defs

    target = mids[0]
    cold = fetch_profile(client, target["player_id"], league_id=140, season=2026, team_id=target["team_id"])
    warm = fetch_profile(client, target["player_id"], league_id=140, season=2026, team_id=target["team_id"])
    assert warm["reliability"]["is_cached"] is True
    assert cold["metrics"] == warm["metrics"]

    for chart_type in ("pizza", "radar", "trend", "bars"):
        png = client.get(
            f"/api/players/{target['player_id']}/charts/{chart_type}",
            params={"league_id": 140, "season": 2026, "team_id": target["team_id"]},
        )
        assert png.status_code == 200
        assert_valid_png(png.content)


@pytest.mark.tier4
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.frontend
@pytest.mark.smoke
@pytest.mark.offline
def test_t4_scen_05_full_stack_uvicorn_startup_and_frontend_build_smoke(
    live_server_url, ensure_frontend_ready, frontend_dir
) -> None:
    """Scenario 5: Real uvicorn TCP HTTP smoke check + frontend tsc --noEmit + npm run build."""
    health = httpx.get(f"{live_server_url}/api/health", timeout=5.0)
    assert health.status_code == 200
    assert health.json()["mode"] == "fixture"

    comps = httpx.get(f"{live_server_url}/api/competitions", timeout=5.0)
    assert comps.status_code == 200

    search = httpx.get(f"{live_server_url}/api/players/search", params={"league_id": 140, "season": 2026}, timeout=5.0)
    assert search.status_code == 200
    players = search.json()["results"]
    assert players
    pid = players[0]["player_id"]
    tid = players[0]["team_id"]

    pizza = httpx.get(
        f"{live_server_url}/api/players/{pid}/charts/pizza",
        params={"league_id": 140, "season": 2026, "team_id": tid},
        timeout=10.0,
    )
    assert pizza.status_code == 200
    assert pizza.headers["content-type"].startswith("image/png")
    assert_valid_png(pizza.content)

    tsc = run_frontend_cmd("npx", ["tsc", "--noEmit"], cwd=frontend_dir)
    assert tsc.returncode == 0, f"Frontend tsc --noEmit failed:\n{tsc.stdout}\n{tsc.stderr}"
    build = run_frontend_cmd("npm", ["run", "build"], cwd=frontend_dir)
    assert build.returncode == 0, f"Frontend npm run build failed:\n{build.stdout}\n{build.stderr}"


@pytest.mark.tier4
@pytest.mark.agents
@pytest.mark.api
@pytest.mark.offline
def test_t4_scen_06_oss_contributor_and_agents_governance_audit(repo_root, api_client) -> None:
    """Scenario 6: End-to-end OSS docs, .github templates, optional local .agents/, and secret isolation audit."""
    for rel in (
        "README.md",
        "LICENSE",
        "CONTRIBUTING.md",
        ".env.example",
        ".gitignore",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/ISSUE_TEMPLATE/bug_report.md",
        ".github/ISSUE_TEMPLATE/feature_request.md",
        ".github/ISSUE_TEMPLATE/config.yml",
    ):
        assert (repo_root / rel).is_file(), f"Missing governance/OSS file: {rel}"

    if (repo_root / ".agents").is_dir():
        for rel in (
            ".agents/rules/scoutlens-core.md",
            ".agents/rules/analytics-integrity.md",
            ".agents/skills/github-workflow/SKILL.md",
            ".agents/skills/scoutlens-dev/SKILL.md",
        ):
            assert (repo_root / rel).is_file(), f"Missing local .agents governance file: {rel}"

    gitignore_lines = (repo_root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert is_ignored_by_gitignore_rules(".env", gitignore_lines)

    openapi = api_client.get("/openapi.json")
    assert openapi.status_code == 200
    assert_no_secrets_leaked(openapi.text)
    assert_no_post_phase2_features(openapi.json())
