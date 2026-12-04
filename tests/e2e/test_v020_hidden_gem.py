"""Offline E2E verification tests for v0.2.0 Hidden Gem Score v0.1 (Phase 3)."""

from __future__ import annotations

import pytest

from tests.e2e.helpers import (
    find_player_by_sample_tier,
    find_sufficient_player,
    find_two_season_player,
)

pytestmark = [pytest.mark.tier1, pytest.mark.api, pytest.mark.analytics, pytest.mark.offline]


def test_v020_profile_includes_transparent_hidden_gem_assessment(api_client) -> None:
    item, profile = find_sufficient_player(api_client, league_id=140, season=2026)
    hg = profile["hidden_gem"]

    assert hg["version"] == "v0.1-no-market"
    assert hg["market_value_included"] is False
    assert hg["position_group"] == profile["position_group"]
    assert 0.0 <= float(hg["score"]) <= 100.0
    assert hg["signal_tier"] in {"strong_signal", "watch_list", "neutral"}
    assert hg["confidence"] in {"high", "medium", "low"}
    assert len(hg["components"]) == 3
    total_weight = sum(float(c["effective_weight"]) for c in hg["components"])
    assert abs(total_weight - 1.0) <= 1e-3

    # Dedicated /hidden-gem endpoint aligns with profile and returns sensitivity scenarios
    detail_resp = api_client.get(
        f"/api/players/{item['player_id']}/hidden-gem",
        params={"league_id": 140, "season": 2026, "team_id": item["team_id"]},
    )
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["assessment"]["score"] == hg["score"]
    sens = detail["sensitivity"]
    assert sens["baseline_score"] == hg["score"]
    assert sens["min_score"] <= sens["baseline_score"] <= sens["max_score"]
    assert len(sens["scenarios"]) >= 4


def test_v020_zero_minute_player_hidden_gem_unavailable(api_client) -> None:
    zero_item, zero_prof = find_player_by_sample_tier(
        api_client, "zero_minutes", league_id=140, seasons=(2026,)
    )
    assert zero_prof["hidden_gem"]["score"] is None
    assert zero_prof["hidden_gem"]["signal_tier"] == "unavailable"

    resp = api_client.get(
        f"/api/players/{zero_item['player_id']}/hidden-gem",
        params={"league_id": 140, "season": 2026, "team_id": zero_item["team_id"]},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["assessment"]["score"] is None
    assert payload["assessment"]["signal_tier"] == "unavailable"
    assert payload["assessment"]["confidence"] == "unavailable"
    assert payload["sensitivity"]["baseline_score"] is None
    assert payload["sensitivity"]["scenarios"] == []


def test_v020_multi_season_player_includes_development_progression(api_client) -> None:
    player_id, _, prof_26 = find_two_season_player(api_client, league_id=140)
    hg = prof_26["hidden_gem"]
    assert hg["score"] is not None
    dev_comp = next(c for c in hg["components"] if c["key"] == "development")
    assert dev_comp["available"] is True
    assert "progression" in dev_comp["summary"].lower()
    assert not any("age profile only" in w.lower() for w in hg["warnings"])
    assert prof_26["player"]["id"] == player_id
