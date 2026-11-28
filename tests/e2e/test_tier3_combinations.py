"""Tier 3 E2E cross-feature pairwise combination tests (12 tests)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.e2e.helpers import (
    assert_valid_png,
    discover_all_players,
    discover_search_results,
    fetch_profile,
    find_multi_team_player,
    find_player_with_missing_fields,
    find_two_season_player,
)


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t3_pair_01_search_season_switch_profile_and_all_four_charts(api_client) -> None:
    pid, prof_25, prof_26 = find_two_season_player(api_client)
    assert prof_25["selected_season"] == 2025
    assert prof_26["selected_season"] == 2026

    charts_25 = {}
    charts_26 = {}
    for chart_type in ("pizza", "radar", "trend", "bars"):
        r25 = api_client.get(
            f"/api/players/{pid}/charts/{chart_type}",
            params={"league_id": 140, "season": 2025, "team_id": prof_25["selected_team_id"]},
        )
        r26 = api_client.get(
            f"/api/players/{pid}/charts/{chart_type}",
            params={"league_id": 140, "season": 2026, "team_id": prof_26["selected_team_id"]},
        )
        assert r25.status_code == 200 and r26.status_code == 200
        assert_valid_png(r25.content)
        assert_valid_png(r26.content)
        charts_25[chart_type] = r25.content
        charts_26[chart_type] = r26.content

    if prof_25["metrics"] != prof_26["metrics"]:
        assert charts_25["pizza"] != charts_26["pizza"]


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.offline
def test_t3_pair_02_cache_miss_to_cache_hit_transition_and_season_counts(make_api_client, tmp_path) -> None:
    client = make_api_client(tmp_path / "cache_transition.db")
    search_1 = discover_search_results(client, league_id=140, season=2026)
    pid = search_1["results"][0]["player_id"]
    tid = search_1["results"][0]["team_id"]

    prof_1 = fetch_profile(client, pid, league_id=140, season=2026, team_id=tid)
    search_2 = discover_search_results(client, league_id=140, season=2026)
    prof_2 = fetch_profile(client, pid, league_id=140, season=2026, team_id=tid)

    assert search_2["is_cached"] is True
    assert prof_2["reliability"]["is_cached"] is True
    assert prof_1["metrics"] == prof_2["metrics"]

    seasons_resp = client.get("/api/seasons", params={"league_id": 140}).json()
    s26 = next(s for s in seasons_resp["seasons"] if s["year"] == 2026)
    assert s26["cached_players"] >= 1


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t3_pair_03_peer_group_partition_isolation_by_season_and_position(api_client) -> None:
    checked_metrics = 0
    for season in (2025, 2026):
        for position in ("Attacker", "Midfielder", "Defender"):
            cohort = discover_search_results(api_client, league_id=140, season=season, position=position)["results"]
            if not cohort:
                continue
            profiles = [
                fetch_profile(api_client, p["player_id"], league_id=140, season=season, team_id=p["team_id"])
                for p in cohort
            ]
            for prof in profiles:
                assert prof["position_group"] == position
                assert prof["reliability"]["peer_group_size"] >= 1

            pos_profiles = [p for p in profiles if (p["reliability"]["minutes_played"] or 0) > 0]
            if len(pos_profiles) >= 2:
                metric_specs = {
                    m["key"]: bool(m["lower_is_better"])
                    for prof in pos_profiles
                    for m in prof["metrics"]
                    if m["per_90"] is not None and m["percentile"] is not None
                }
                for metric_key, is_lower_better in sorted(metric_specs.items()):
                    pts = []
                    for p in pos_profiles:
                        m = next((x for x in p["metrics"] if x["key"] == metric_key), None)
                        if m and m["per_90"] is not None and m["percentile"] is not None:
                            pts.append((float(m["per_90"]), float(m["percentile"])))
                    pts.sort(key=lambda x: x[0])
                    if len(pts) >= 2 and pts[0][0] < pts[-1][0]:
                        if is_lower_better:
                            assert pts[0][1] > pts[-1][1], (
                                f"{season}/{position}/{metric_key} (lower_is_better=True) failed strict inversion: {pts[0]} vs {pts[-1]}"
                            )
                        else:
                            assert pts[0][1] < pts[-1][1], (
                                f"{season}/{position}/{metric_key} (lower_is_better=False) failed strict ordering: {pts[0]} vs {pts[-1]}"
                            )
                        checked_metrics += 1
    assert checked_metrics >= 1, "Expected at least one cohort metric with strictly distinct per_90 values"


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t3_pair_04_multi_team_grain_propagation_across_profile_and_charts(api_client) -> None:
    pid, season1, team1, team2 = find_multi_team_player(api_client)
    base = fetch_profile(api_client, pid, league_id=140, season=season1, team_id=team1)
    opt2 = next(opt for opt in base["available_seasons"] if opt["team_id"] == team2)
    season2 = opt2["season"]

    prof1 = fetch_profile(api_client, pid, league_id=140, season=season1, team_id=team1)
    prof2 = fetch_profile(api_client, pid, league_id=140, season=season2, team_id=team2)
    assert prof1["selected_team_id"] == team1
    assert prof2["selected_team_id"] == team2

    for chart_type in ("pizza", "radar"):
        c1 = api_client.get(f"/api/players/{pid}/charts/{chart_type}", params={"league_id": 140, "season": season1, "team_id": team1})
        c2 = api_client.get(f"/api/players/{pid}/charts/{chart_type}", params={"league_id": 140, "season": season2, "team_id": team2})
        assert c1.status_code == 200 and c2.status_code == 200
        assert_valid_png(c1.content)
        assert_valid_png(c2.content)
        if prof1["metrics"] != prof2["metrics"]:
            assert c1.content != c2.content, (
                f"{chart_type} PNG bytes identical across distinct club stints (team {team1} vs {team2}) despite differing metrics"
            )


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t3_pair_05_search_sample_tier_matches_profile_reliability(api_client) -> None:
    items = discover_search_results(api_client, league_id=140, season=2026)["results"]
    assert items
    for item in items:
        prof = fetch_profile(api_client, item["player_id"], league_id=140, season=2026, team_id=item["team_id"])
        assert item["sample_tier"] == prof["reliability"]["sample_tier"]
        assert item["minutes"] == prof["reliability"]["minutes_played"]


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t3_pair_06_missing_stats_propagate_through_reliability_and_charts(api_client) -> None:
    item, prof = find_player_with_missing_fields(api_client)
    missing = set(prof["reliability"]["missing_fields"])
    assert float(prof["reliability"]["completeness_ratio"]) < 1.0
    for m in prof["metrics"]:
        if m["key"] in missing:
            assert m["raw_value"] is None
            assert m["per_90"] is None
            assert m["percentile"] is None
    for chart_type in ("pizza", "radar", "bars"):
        resp = api_client.get(
            f"/api/players/{item['player_id']}/charts/{chart_type}",
            params={"league_id": 140, "season": item["season"], "team_id": item["team_id"]},
        )
        assert resp.status_code == 200
        assert_valid_png(resp.content)


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t3_pair_07_lower_is_better_consistency_with_peer_median(api_client) -> None:
    cohort = discover_search_results(api_client, league_id=140, season=2026, position="Attacker")["results"]
    profiles = [
        fetch_profile(api_client, p["player_id"], league_id=140, season=2026, team_id=p["team_id"])
        for p in cohort
        if (p.get("minutes") or 0) > 0
    ]
    assert len(profiles) >= 2
    directions: dict[str, set[bool]] = {}
    strict_checks = 0
    non_fifty_seen = False
    for prof in profiles:
        for m in prof["metrics"]:
            directions.setdefault(m["key"], set()).add(m["lower_is_better"])
            if m["per_90"] is not None and m["peer_median_per_90"] is not None and m["percentile"] is not None:
                per90 = float(m["per_90"])
                median = float(m["peer_median_per_90"])
                pct = float(m["percentile"])
                if abs(pct - 50.0) > 1e-6:
                    non_fifty_seen = True
                if not m["lower_is_better"]:
                    if per90 > median + 1e-6:
                        assert pct > 50.0, f"{m['key']} per_90={per90} > median={median} must yield percentile > 50, got {pct}"
                        strict_checks += 1
                    elif per90 < median - 1e-6:
                        assert pct < 50.0, f"{m['key']} per_90={per90} < median={median} must yield percentile < 50, got {pct}"
                        strict_checks += 1
                else:
                    if per90 < median - 1e-6:
                        assert pct > 50.0, f"lower_is_better {m['key']} per_90={per90} < median={median} must yield percentile > 50, got {pct}"
                        strict_checks += 1
                    elif per90 > median + 1e-6:
                        assert pct < 50.0, f"lower_is_better {m['key']} per_90={per90} > median={median} must yield percentile < 50, got {pct}"
                        strict_checks += 1
    assert strict_checks >= 1 and non_fifty_seen, "Expected non-trivial percentile ordering relative to peer_median_per_90"
    for key, flags in directions.items():
        assert len(flags) == 1, f"Inconsistent lower_is_better flag for metric {key}: {flags}"


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.offline
def test_t3_pair_08_competitions_and_seasons_cached_players_sync(api_client) -> None:
    r25 = discover_search_results(api_client, league_id=140, season=2025)["results"]
    r26 = discover_search_results(api_client, league_id=140, season=2026)["results"]
    comps = api_client.get("/api/competitions").json()
    if isinstance(comps, dict) and "competitions" in comps:
        comps = comps["competitions"]
    la_liga = next(c for c in comps if c.get("id") == 140 or c.get("league_id") == 140)
    comp_by_year = {s["year"]: s["cached_players"] for s in la_liga["seasons"]}
    seasons_by_year = {s["year"]: s["cached_players"] for s in api_client.get("/api/seasons", params={"league_id": 140}).json()["seasons"]}
    assert comp_by_year[2025] == seasons_by_year[2025] >= len({x["player_id"] for x in r25})
    assert comp_by_year[2026] == seasons_by_year[2026] >= len({x["player_id"] for x in r26})


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t3_pair_09_concurrent_multi_chart_rendering_thread_safety(api_client) -> None:
    all_items = [p for p in discover_all_players(api_client, league_id=140) if (p.get("minutes") or 0) >= 450]
    assert len(all_items) >= 2
    targets = all_items[:2]
    requests = [
        (p["player_id"], p["season"], p["team_id"], chart_type)
        for p in targets
        for chart_type in ("pizza", "radar", "trend", "bars")
    ]

    def _fetch(req: tuple[int, int, int, str]) -> bytes:
        pid, season, tid, chart_type = req
        resp = api_client.get(
            f"/api/players/{pid}/charts/{chart_type}",
            params={"league_id": 140, "season": season, "team_id": tid},
        )
        assert resp.status_code == 200, f"Concurrent chart failed: {req} -> {resp.status_code}"
        assert resp.headers["content-type"].startswith("image/png")
        return resp.content

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_fetch, requests))

    assert len(results) == 8
    for png_bytes in results:
        assert_valid_png(png_bytes)


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.offline
def test_t3_pair_10_openapi_schema_aligns_with_live_responses(api_client) -> None:
    openapi = api_client.get("/openapi.json").json()
    schemas = openapi.get("components", {}).get("schemas", {})
    assert schemas, "OpenAPI components.schemas must not be empty"

    health = api_client.get("/api/health").json()
    assert {"status", "mode", "cache_ready"}.issubset(health.keys())

    seasons = api_client.get("/api/seasons", params={"league_id": 140}).json()
    assert {"league_id", "league_name", "seasons"}.issubset(seasons.keys())

    search = api_client.get("/api/players/search", params={"league_id": 140, "season": 2026}).json()
    assert {"query", "total", "source", "is_cached", "results"}.issubset(search.keys())


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.frontend
def test_t3_pair_11_frontend_ts_interfaces_align_with_backend_contracts(
    api_client, ensure_frontend_ready, frontend_dir
) -> None:
    openapi = api_client.get("/openapi.json").json()
    openapi_text = str(openapi)
    files = list((frontend_dir / "src").rglob("*.ts")) + list((frontend_dir / "src").rglob("*.tsx"))
    fe_text = "\n".join(p.read_text(encoding="utf-8") for p in files)

    for contract_field in (
        "player_id",
        "selected_season",
        "selected_team_id",
        "available_seasons",
        "reliability",
        "metrics",
        "available_charts",
        "sample_tier",
        "is_cached",
    ):
        assert contract_field in openapi_text, f"Backend OpenAPI missing {contract_field}"
        assert contract_field in fe_text, f"Frontend TS contracts missing {contract_field}"


@pytest.mark.tier3
@pytest.mark.api
@pytest.mark.offline
def test_t3_pair_12_env_example_and_gitignore_align_with_backend_config(api_client, repo_root) -> None:
    env_example = (repo_root / ".env.example").read_text(encoding="utf-8")
    gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")
    assert "SCOUTLENS_DATA_MODE" in env_example or "DATA_MODE" in env_example
    assert "SCOUTLENS_DB_PATH" in env_example or "DB_PATH" in env_example
    assert ".env" in gitignore

    health = api_client.get("/api/health").json()
    assert health["mode"] == "fixture"
    assert health["cache_ready"] is True
