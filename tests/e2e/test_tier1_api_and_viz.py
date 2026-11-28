"""Tier 1 E2E tests for backend config/health, competitions/seasons, search, analytics, viz, and frontend MVP."""

from __future__ import annotations

import pytest

from tests.e2e.helpers import (
    VALID_MODES,
    VALID_SOURCES,
    assert_no_post_phase2_features,
    assert_no_secrets_leaked,
    assert_player_profile_schema,
    assert_player_search_item,
    assert_reliability_schema,
    assert_valid_png,
    discover_all_players,
    discover_search_results,
    fetch_profile,
    find_player_with_missing_fields,
    find_player_with_observed_zero,
    find_sufficient_player,
    find_two_season_player,
    run_frontend_cmd,
)

# ---------------------------------------------------------------------------
# Tier 1: Area 3 — Backend Config & Health (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.smoke
@pytest.mark.offline
def test_t1_health_01_returns_200_ok_in_fixture_mode(api_client) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["mode"] == "fixture"
    assert data["cache_ready"] is True


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.smoke
@pytest.mark.offline
def test_t1_health_02_conforms_to_strict_schema(api_client) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert {"status", "mode", "cache_ready"}.issubset(data.keys())
    assert data["mode"] in VALID_MODES
    assert isinstance(data["cache_ready"], bool)


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.smoke
@pytest.mark.offline
def test_t1_health_03_openapi_schema_reachable_and_documents_mvp_routes(api_client) -> None:
    resp = api_client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.json()
    paths = set(spec.get("paths", {}).keys())
    expected_paths = {
        "/api/health",
        "/api/competitions",
        "/api/seasons",
        "/api/players/search",
        "/api/players/{player_id}",
        "/api/players/{player_id}/charts/{chart_type}",
    }
    missing = expected_paths - paths
    assert not missing, f"OpenAPI missing expected MVP routes: {sorted(missing)}"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_health_04_zero_outbound_network_calls_in_fixture_mode(api_client, network_guard) -> None:
    assert api_client.get("/api/health").status_code == 200
    assert api_client.get("/api/competitions").status_code == 200
    assert api_client.get("/api/seasons", params={"league_id": 140}).status_code == 200
    assert api_client.get("/api/players/search", params={"league_id": 140, "season": 2026}).status_code == 200
    assert not network_guard, f"Attempted outbound network connections in fixture mode: {network_guard}"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_health_05_no_secret_leakage_in_api_or_openapi(api_client) -> None:
    for path in (
        "/api/health",
        "/api/competitions",
        "/api/seasons?league_id=140",
        "/api/players/search?league_id=140&season=2026",
        "/openapi.json",
    ):
        resp = api_client.get(path)
        assert resp.status_code == 200
        assert_no_secrets_leaked(resp.text)

    search_results = api_client.get("/api/players/search", params={"league_id": 140, "season": 2026}).json()["results"]
    assert search_results
    pid = search_results[0]["player_id"]
    prof_resp = api_client.get(f"/api/players/{pid}", params={"league_id": 140, "season": 2026})
    assert prof_resp.status_code == 200
    assert_no_secrets_leaked(prof_resp.text)


# ---------------------------------------------------------------------------
# Tier 1: Area 4 — Competition & La Liga Season Selection (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_comp_01_competitions_includes_la_liga_140(api_client) -> None:
    resp = api_client.get("/api/competitions")
    assert resp.status_code == 200
    comps = resp.json()
    if isinstance(comps, dict) and "competitions" in comps:
        comps = comps["competitions"]
    assert isinstance(comps, list) and len(comps) >= 1
    la_liga = [c for c in comps if c.get("id") == 140 or c.get("league_id") == 140]
    assert la_liga, f"La Liga (140) missing from /api/competitions: {comps}"
    name = str(la_liga[0].get("name") or la_liga[0].get("league_name") or "")
    assert "la liga" in name.lower(), f"Expected La Liga name, got {name!r}"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_comp_02_competitions_includes_2025_and_2026_seasons(api_client) -> None:
    resp = api_client.get("/api/competitions")
    assert resp.status_code == 200
    comps = resp.json()
    if isinstance(comps, dict) and "competitions" in comps:
        comps = comps["competitions"]
    la_liga = next(c for c in comps if c.get("id") == 140 or c.get("league_id") == 140)
    years = {s["year"] for s in la_liga["seasons"]}
    assert {2025, 2026}.issubset(years), f"Expected both 2025 and 2026 seasons, got {years}"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_comp_03_seasons_endpoint_returns_la_liga_metadata(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": 140})
    assert resp.status_code == 200
    data = resp.json()
    assert data["league_id"] == 140
    assert "la liga" in data["league_name"].lower()
    assert isinstance(data["seasons"], list) and len(data["seasons"]) >= 2


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_comp_04_seasons_distinguish_previous_2025_vs_current_2026(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": 140})
    assert resp.status_code == 200
    by_year = {s["year"]: s for s in resp.json()["seasons"]}
    assert 2025 in by_year and 2026 in by_year
    assert by_year[2025]["is_current"] is False
    assert by_year[2026]["is_current"] is True
    assert isinstance(by_year[2025]["label"], str) and by_year[2025]["label"].strip()
    assert isinstance(by_year[2026]["label"], str) and by_year[2026]["label"].strip()


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_comp_05_seasons_expose_cached_players_integer_count(api_client) -> None:
    resp = api_client.get("/api/seasons", params={"league_id": 140})
    assert resp.status_code == 200
    for season_entry in resp.json()["seasons"]:
        assert isinstance(season_entry["cached_players"], int)
        assert season_entry["cached_players"] >= 0


# ---------------------------------------------------------------------------
# Tier 1: Area 5 — Player Search (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_01_returns_matching_fixture_players_for_4plus_query(api_client) -> None:
    baseline = discover_search_results(api_client, league_id=140, season=2026)
    assert baseline["results"], "Expected fixture players in La Liga 2026"
    candidate_name = next(
        p["name"] for p in baseline["results"] if len(p["name"].strip()) >= 4
    )
    query = candidate_name.strip()[:4]
    filtered = discover_search_results(api_client, league_id=140, season=2026, q=query)
    assert filtered["total"] >= 1
    assert any(query.lower() in r["name"].lower() for r in filtered["results"])


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_02_response_item_schema_completeness(api_client) -> None:
    payload = discover_search_results(api_client, league_id=140, season=2026)
    assert len(payload["results"]) >= 1
    for item in payload["results"]:
        assert_player_search_item(item)
        assert item["league_id"] == 140
        assert item["season"] == 2026


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_03_filters_by_season_2025_vs_2026(api_client) -> None:
    res_25 = discover_search_results(api_client, league_id=140, season=2025)
    res_26 = discover_search_results(api_client, league_id=140, season=2026)
    assert res_25["results"] and res_26["results"]
    assert all(r["season"] == 2025 for r in res_25["results"])
    assert all(r["season"] == 2026 for r in res_26["results"])


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_04_filters_by_primary_mvp_positions(api_client) -> None:
    for position in ("Attacker", "Midfielder", "Defender"):
        payload = discover_search_results(api_client, league_id=140, season=2026, position=position)
        assert payload["total"] >= 1, f"Expected fixture players for position={position}"
        assert all(r["position_group"] == position for r in payload["results"])


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_05_supports_goalkeeper_fixture_records(api_client) -> None:
    gk_filtered = discover_search_results(api_client, league_id=140, season=2026, position="Goalkeeper")
    if gk_filtered["total"] >= 1:
        assert all(r["position_group"] == "Goalkeeper" for r in gk_filtered["results"])
    else:
        all_players = discover_all_players(api_client, league_id=140)
        assert any(p["position_group"] == "Goalkeeper" for p in all_players), (
            "Expected at least one Goalkeeper record in offline fixtures"
        )


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_search_06_reports_provenance_source_and_is_cached(api_client) -> None:
    payload = discover_search_results(api_client, league_id=140, season=2026)
    assert payload["source"] in VALID_SOURCES
    assert payload["source"] != "api-football", "Offline fixture run must never report live api-football source"
    assert isinstance(payload["is_cached"], bool)


# ---------------------------------------------------------------------------
# Tier 1: Area 6 — Player Profile, Per-90 & Peer-Group Percentiles (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_prof_01_returns_full_player_profile_contract(api_client) -> None:
    item, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    assert_player_profile_schema(profile)
    assert profile["player"]["id"] == item["player_id"]
    assert profile["selected_season"] == 2026


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_prof_02_per_90_math_accuracy_on_positive_minute_player(api_client) -> None:
    _, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    minutes = profile["reliability"]["minutes_played"]
    assert minutes is not None and minutes >= 900

    checked = 0
    for metric in profile["metrics"]:
        unit = str(metric["unit"] or "").lower()
        if metric["raw_value"] is not None and metric["per_90"] is not None and unit not in {"%", "percent", "rating", "ratio"}:
            expected = float(metric["raw_value"]) * 90.0 / float(minutes)
            assert abs(float(metric["per_90"]) - expected) <= 0.05, (
                f"Metric {metric['key']} per_90={metric['per_90']} != expected {expected:.4f} (raw={metric['raw_value']}, min={minutes})"
            )
            checked += 1
    assert checked >= 3, "Expected at least 3 rate/count per-90 metrics verified"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_prof_03_peer_percentiles_bounded_and_peer_median_present(api_client) -> None:
    item, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    assert profile["reliability"]["peer_group_size"] >= 1
    non_null_percentiles = [m for m in profile["metrics"] if m["percentile"] is not None]
    assert len(non_null_percentiles) >= 3
    per90_with_median = 0
    for m in non_null_percentiles:
        assert 0.0 <= float(m["percentile"]) <= 100.0
        if m["per_90"] is not None:
            assert m["peer_median_per_90"] is not None
            per90_with_median += 1
    assert per90_with_median >= 3

    # Verify non-trivial percentile ranking across cohort when >=2 players have distinct per_90 values
    checked_spread = False
    for position in (profile["position_group"], "Attacker", "Midfielder", "Defender"):
        cohort = discover_search_results(api_client, league_id=140, season=2026, position=position)["results"]
        pos_profiles = [
            fetch_profile(api_client, p["player_id"], league_id=140, season=2026, team_id=p["team_id"])
            for p in cohort
            if (p.get("minutes") or 0) > 0
        ]
        if len(pos_profiles) < 2:
            continue
        metric_keys = {m["key"] for prof in pos_profiles for m in prof["metrics"] if m["per_90"] is not None and m["percentile"] is not None}
        for key in sorted(metric_keys):
            values = []
            pcts = []
            for prof in pos_profiles:
                metric = next((m for m in prof["metrics"] if m["key"] == key), None)
                if metric and metric["per_90"] is not None and metric["percentile"] is not None:
                    values.append(float(metric["per_90"]))
                    pcts.append(float(metric["percentile"]))
            if len(values) >= 2 and min(values) < max(values):
                assert any(abs(pct - 50.0) > 1e-6 for pct in pcts), (
                    f"Cohort percentiles for {position}/{key} are all trivially pinned to 50.0 despite distinct per_90 values"
                )
                checked_spread = True
                break
        if checked_spread:
            break
    assert checked_spread, "Expected at least one multi-player cohort metric with non-identical per_90 values"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_prof_04_lower_is_better_inverts_percentile_direction(api_client) -> None:
    verified_count = 0
    for position in ("Attacker", "Midfielder", "Defender"):
        cohort = discover_search_results(api_client, league_id=140, season=2026, position=position)["results"]
        profiles = [
            fetch_profile(api_client, p["player_id"], league_id=140, season=2026, team_id=p["team_id"])
            for p in cohort
            if (p.get("minutes") or 0) > 0
        ]
        if len(profiles) < 2:
            continue
        metric_keys_lower = sorted(
            {m["key"] for prof in profiles for m in prof["metrics"] if m["lower_is_better"] is True}
        )
        for key in metric_keys_lower:
            pairs = []
            for prof in profiles:
                metric = next((m for m in prof["metrics"] if m["key"] == key), None)
                if metric and metric["per_90"] is not None and metric["percentile"] is not None:
                    pairs.append((float(metric["per_90"]), float(metric["percentile"])))
            pairs.sort(key=lambda x: x[0])
            if len(pairs) >= 2 and pairs[0][0] < pairs[-1][0]:
                assert pairs[0][1] > pairs[-1][1], (
                    f"lower_is_better=True metric {position}/{key} did not strictly invert percentile: "
                    f"lowest per_90={pairs[0]} vs highest={pairs[-1]}"
                )
                verified_count += 1
    assert verified_count >= 1, "No lower_is_better=True metric with distinct cohort values found across MVP positions"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_prof_05_available_seasons_lists_player_seasons_and_teams(api_client) -> None:
    pid, prof_25, prof_26 = find_two_season_player(api_client)
    opts = prof_26["available_seasons"]
    seasons_listed = {opt["season"] for opt in opts}
    assert {2025, 2026}.issubset(seasons_listed), f"Player {pid} missing 2025/2026 in available_seasons: {opts}"
    for opt in opts:
        assert isinstance(opt["season"], int)
        assert isinstance(opt["team_id"], int)
    assert prof_25["selected_season"] == 2025


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_prof_06_mvp_scope_excludes_post_phase2_features(api_client) -> None:
    _, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    search_payload = discover_search_results(api_client, league_id=140, season=2026)
    openapi = api_client.get("/openapi.json").json()
    assert_no_post_phase2_features(profile)
    assert_no_post_phase2_features(search_payload)
    assert_no_post_phase2_features(openapi)


# ---------------------------------------------------------------------------
# Tier 1: Area 7 — Data Validation, Grain & Reliability Metadata (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_valid_01_reliability_metadata_schema_complete(api_client) -> None:
    _, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    assert_reliability_schema(profile["reliability"])


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_valid_02_sufficient_sample_tier_has_no_small_sample_warning(api_client) -> None:
    _, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    rel = profile["reliability"]
    assert rel["minutes_played"] >= 900
    assert rel["sample_tier"] == "sufficient"
    assert rel["small_sample_warning"] is None


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_valid_03_grain_uniqueness_in_search_results(api_client) -> None:
    for season in (2025, 2026):
        results = discover_search_results(api_client, league_id=140, season=season)["results"]
        grains = [(r["player_id"], r["team_id"], r["league_id"], r["season"]) for r in results]
        assert len(grains) == len(set(grains)), f"Duplicate (player, team, league, season) grain found in season {season}"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_valid_04_observed_zero_preserved_as_zero_not_null(api_client) -> None:
    _, profile, zero_metric = find_player_with_observed_zero(api_client)
    assert zero_metric["raw_value"] == 0
    assert zero_metric["per_90"] == 0.0
    assert zero_metric["key"] not in profile["reliability"]["missing_fields"]


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.offline
def test_t1_valid_05_sqlite_cache_persists_across_repeated_requests(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    first = fetch_profile(api_client, item["player_id"], league_id=140, season=2026, team_id=item["team_id"])
    second = fetch_profile(api_client, item["player_id"], league_id=140, season=2026, team_id=item["team_id"])
    assert first["metrics"] == second["metrics"]
    assert second["reliability"]["is_cached"] is True


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.analytics
@pytest.mark.offline
def test_t1_valid_06_completeness_ratio_reflects_missing_fields(api_client) -> None:
    _, incomplete_prof = find_player_with_missing_fields(api_client)
    inc_ratio = float(incomplete_prof["reliability"]["completeness_ratio"])
    assert 0.0 <= inc_ratio < 1.0, f"Player with missing_fields should have completeness_ratio < 1.0, got {inc_ratio}"


# ---------------------------------------------------------------------------
# Tier 1: Area 8 — mplsoccer PNG Visualizations (6 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_01_pizza_chart_renders_valid_png(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    resp = api_client.get(
        f"/api/players/{item['player_id']}/charts/pizza",
        params={"league_id": 140, "season": 2026, "team_id": item["team_id"]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert_valid_png(resp.content)


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_02_radar_chart_renders_valid_png(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    resp = api_client.get(
        f"/api/players/{item['player_id']}/charts/radar",
        params={"league_id": 140, "season": 2026, "team_id": item["team_id"]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert_valid_png(resp.content)


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_03_trend_chart_renders_valid_png_for_two_season_player(api_client) -> None:
    pid, _, prof_26 = find_two_season_player(api_client)
    resp = api_client.get(
        f"/api/players/{pid}/charts/trend",
        params={"league_id": 140, "season": 2026, "team_id": prof_26["selected_team_id"]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert_valid_png(resp.content)


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_04_bars_chart_renders_valid_png(api_client) -> None:
    item, _ = find_sufficient_player(api_client, league_id=140, season=2026)
    resp = api_client.get(
        f"/api/players/{item['player_id']}/charts/bars",
        params={"league_id": 140, "season": 2026, "team_id": item["team_id"]},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert_valid_png(resp.content)


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_05_all_four_chart_types_produce_distinct_images(api_client) -> None:
    pid, _, prof_26 = find_two_season_player(api_client)
    payloads = []
    for chart_type in ("pizza", "radar", "trend", "bars"):
        resp = api_client.get(
            f"/api/players/{pid}/charts/{chart_type}",
            params={"league_id": 140, "season": 2026, "team_id": prof_26["selected_team_id"]},
        )
        assert resp.status_code == 200
        assert_valid_png(resp.content)
        payloads.append(resp.content)
    assert len(set(payloads)) == 4, "All 4 mplsoccer chart endpoints must generate distinct PNGs"


@pytest.mark.tier1
@pytest.mark.api
@pytest.mark.viz
@pytest.mark.offline
def test_t1_viz_06_available_charts_urls_on_profile_are_fetchable(api_client) -> None:
    _, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    charts = profile["available_charts"]
    assert len(charts) >= 3
    for ch in charts:
        resp = api_client.get(ch["url"])
        assert resp.status_code == 200, f"Chart URL {ch['url']} returned {resp.status_code}"
        assert resp.headers["content-type"].startswith("image/png")
        assert_valid_png(resp.content)


# ---------------------------------------------------------------------------
# Tier 1: Area 9 — Frontend TypeScript Check, Build & UI Contracts (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.tier1
@pytest.mark.frontend
def test_t1_fe_01_frontend_project_files_and_dependencies_defined(ensure_frontend_ready, frontend_dir) -> None:
    for rel in ("package.json", "tsconfig.json", "vite.config.ts", "index.html", "src/main.tsx", "src/App.tsx"):
        target = frontend_dir / rel
        assert target.is_file(), f"Missing frontend file: {target}"
    pkg_text = (frontend_dir / "package.json").read_text(encoding="utf-8")
    for dep in ("react", "typescript", "vite"):
        assert f'"{dep}"' in pkg_text, f"frontend/package.json must declare {dep}"


@pytest.mark.tier1
@pytest.mark.frontend
@pytest.mark.smoke
def test_t1_fe_02_typescript_typecheck_passes(ensure_frontend_ready, frontend_dir) -> None:
    proc = run_frontend_cmd("npx", ["tsc", "--noEmit"], cwd=frontend_dir)
    assert proc.returncode == 0, f"npx tsc --noEmit failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


@pytest.mark.tier1
@pytest.mark.frontend
@pytest.mark.smoke
def test_t1_fe_03_vite_production_build_succeeds(ensure_frontend_ready, frontend_dir) -> None:
    proc = run_frontend_cmd("npm", ["run", "build"], cwd=frontend_dir)
    assert proc.returncode == 0, f"npm run build failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    dist_index = frontend_dir / "dist" / "index.html"
    assert dist_index.is_file() and dist_index.stat().st_size > 0
    assets = list((frontend_dir / "dist" / "assets").glob("*.js"))
    assert assets and any(a.stat().st_size > 0 for a in assets), "Expected non-empty built JS bundle in frontend/dist/assets/"


@pytest.mark.tier1
@pytest.mark.frontend
def test_t1_fe_04_frontend_types_and_api_client_cover_backend_contracts(ensure_frontend_ready, frontend_dir) -> None:
    src_dir = frontend_dir / "src"
    all_src_files = list(src_dir.rglob("*.ts*"))
    types_api_files = list((src_dir / "types").rglob("*.ts*")) + list((src_dir / "api").rglob("*.ts*"))
    if not types_api_files:
        types_api_files = all_src_files
    types_api_combined = "\n".join(p.read_text(encoding="utf-8") for p in types_api_files)
    all_src_combined = "\n".join(p.read_text(encoding="utf-8") for p in all_src_files)

    for token in ("sample_tier", "per_90", "percentile", "is_cached"):
        assert token in types_api_combined, f"Frontend types/API layer missing contract token {token!r}"
    for segment in ("seasons", "players/search"):
        assert segment in all_src_combined, f"Frontend source missing backend route segment {segment!r}"
    assert "available_charts" in all_src_combined or "charts" in all_src_combined, (
        "Frontend source must reference 'available_charts' or chart endpoints"
    )


@pytest.mark.tier1
@pytest.mark.frontend
def test_t1_fe_05_frontend_components_cover_search_season_reliability_and_charts(ensure_frontend_ready, frontend_dir) -> None:
    src_dir = frontend_dir / "src"
    files = list(src_dir.rglob("*.tsx")) + list(src_dir.rglob("*.ts"))
    combined = "\n".join(p.read_text(encoding="utf-8") for p in files)
    lower = combined.lower()
    assert "search" in lower
    assert "season" in lower
    assert "reliability" in lower or "small_sample_warning" in lower
    chart_hits = sum(1 for c in ("pizza", "radar", "trend", "bars") if c in lower)
    assert chart_hits >= 3, f"Frontend must reference >=3 mplsoccer chart types, found {chart_hits}"
