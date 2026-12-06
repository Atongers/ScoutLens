"""Offline E2E verification tests for v0.3.0 Player Similarity & Clustering (Phase 4)."""

from __future__ import annotations

import pytest

from tests.e2e.helpers import find_player_by_sample_tier, find_sufficient_player

pytestmark = [pytest.mark.tier1, pytest.mark.api, pytest.mark.analytics, pytest.mark.offline]


def test_v030_similar_players_and_cluster_for_active_outfield_player(api_client) -> None:
    item, profile = find_sufficient_player(
        api_client, league_id=140, season=2026, position="Midfielder"
    )
    params = {"league_id": 140, "season": 2026, "team_id": item["team_id"]}

    sim_resp = api_client.get(f"/api/players/{item['player_id']}/similar", params=params)
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["available"] is True
    assert sim["position_group"] == profile["position_group"]
    assert len(sim["matches"]) >= 1
    assert all(m["player_id"] != item["player_id"] for m in sim["matches"])
    assert all(0.0 <= float(m["similarity_score"]) <= 100.0 for m in sim["matches"])
    assert len(sim["caveats"]) >= 1

    cl_resp = api_client.get(f"/api/players/{item['player_id']}/cluster", params=params)
    assert cl_resp.status_code == 200
    cl = cl_resp.json()
    assert cl["available"] is True
    assert cl["player_cluster_id"] is not None
    assert isinstance(cl["player_archetype"], str) and cl["player_archetype"]
    assert cl["validation"]["selected_k"] >= 2
    assert -1.0 <= float(cl["validation"]["silhouette_score"]) <= 1.0
    assert float(cl["validation"]["davies_bouldin_score"]) >= 0.0


def test_v030_zero_minute_and_small_gk_cohort_graceful_fallbacks(api_client) -> None:
    zero_item, _ = find_player_by_sample_tier(
        api_client, "zero_minutes", league_id=140, seasons=(2026,)
    )
    zero_params = {"league_id": 140, "season": 2026, "team_id": zero_item["team_id"]}
    assert api_client.get(
        f"/api/players/{zero_item['player_id']}/similar", params=zero_params
    ).json()["available"] is False
    assert api_client.get(
        f"/api/players/{zero_item['player_id']}/cluster", params=zero_params
    ).json()["available"] is False

    gk_item, _ = find_sufficient_player(
        api_client, league_id=140, season=2026, position="Goalkeeper"
    )
    gk_cl = api_client.get(
        f"/api/players/{gk_item['player_id']}/cluster",
        params={"league_id": 140, "season": 2026, "team_id": gk_item["team_id"]},
    ).json()
    assert gk_cl["available"] is False
    assert gk_cl["unavailable_reason"] is not None
