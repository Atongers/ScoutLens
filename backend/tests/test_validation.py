"""Offline tests for pure-Python normalization, validation, deduplication, and reliability."""

from __future__ import annotations

from app.ingestion.local_fixture import LocalFixtureProvider
from app.validation.normalizer import (
    normalize_position,
    parse_height_cm,
    parse_optional_float,
    parse_optional_percentage,
    parse_weight_kg,
)
from app.validation.pipeline import (
    build_reliability_metadata,
    validate_and_normalize_response,
)
from app.validation.rules import classify_sample_tier


def _build_payload_item(
    *,
    player_id: int = 10,
    name: str = "Test Player",
    team_id: int = 541,
    team_name: str = "Real Madrid",
    league_id: int = 140,
    season: int = 2026,
    position: str = "Midfielder",
    minutes: int | None = 950,
    appearances: int | None = 12,
    lineups: int | None = 11,
    rating: str | float | None = "7.45",
    passes_accuracy: str | int | None = "84",
    shots_total: int | None = 10,
    shots_on: int | None = 5,
    goals_total: int | None = 2,
    penalty_scored: int | None = 0,
    duels_total: int | None = 20,
    duels_won: int | None = 10,
    dribbles_attempts: int | None = 8,
    dribbles_success: int | None = 4,
) -> dict:
    return {
        "player": {
            "id": player_id,
            "name": name,
            "firstname": "Test",
            "lastname": "Player",
            "age": 24,
            "nationality": "Spain",
            "height": "178 cm",
            "weight": "72 kg",
            "injured": False,
        },
        "statistics": [
            {
                "team": {"id": team_id, "name": team_name},
                "league": {"id": league_id, "name": "La Liga", "season": season},
                "games": {
                    "appearences": appearances,
                    "lineups": lineups,
                    "minutes": minutes,
                    "position": position,
                    "rating": rating,
                    "captain": False,
                },
                "substitutes": {"in": 1, "out": 2, "bench": 3},
                "shots": {"total": shots_total, "on": shots_on},
                "goals": {"total": goals_total, "conceded": 0, "assists": 1, "saves": 0},
                "passes": {"total": 200, "key": 10, "accuracy": passes_accuracy},
                "tackles": {"total": 10, "blocks": 1, "interceptions": 5},
                "duels": {"total": duels_total, "won": duels_won},
                "dribbles": {"attempts": dribbles_attempts, "success": dribbles_success, "past": 3},
                "fouls": {"drawn": 4, "committed": 2},
                "cards": {"yellow": 1, "yellowred": 1, "red": 0},
                "penalty": {
                    "won": 0,
                    "commited": 1,
                    "scored": penalty_scored,
                    "missed": 0,
                    "saved": 0,
                },
            }
        ],
    }


def test_parse_api_football_quirks() -> None:
    warnings: list[str] = []
    assert parse_height_cm("178 cm", warnings) == 178
    assert parse_weight_kg("72 kg", warnings) == 72
    assert parse_optional_float("7.45", "rating", warnings) == 7.45
    assert parse_optional_float("N/A", "rating", warnings) is None
    assert parse_optional_float("", "rating", warnings) is None
    assert parse_optional_percentage("84%", "passes_accuracy", warnings) == 84.0
    assert normalize_position("Attacker") == ("Attacker", False)
    assert normalize_position("Wingback") == ("Unknown", True)

    payload = {"response": [_build_payload_item()]}
    result = validate_and_normalize_response(
        payload,
        source="api-football",
        fetched_at="2026-11-27T15:00:00Z",
    )
    assert len(result.records) == 1
    rec = result.records[0]
    assert rec.appearances == 12
    assert rec.penalty_committed == 1
    assert rec.cards_yellowred == 1
    assert rec.rating == 7.45
    assert rec.passes_accuracy == 84.0
    assert rec.height_cm == 178
    assert rec.weight_kg == 72


def test_parse_height_and_weight_reject_non_positive_numbers() -> None:
    for bad_height in (0, -5, 0.0, "0 cm", "-10 cm"):
        warnings: list[str] = []
        assert parse_height_cm(bad_height, warnings) is None
        assert any(w.startswith("invalid_height:") for w in warnings), (bad_height, warnings)

    for bad_weight in (0, -3, 0.0, "0 kg", "-8 kg"):
        warnings = []
        assert parse_weight_kg(bad_weight, warnings) is None
        assert any(w.startswith("invalid_weight:") for w in warnings), (bad_weight, warnings)

    ok_warnings: list[str] = []
    assert parse_height_cm(180, ok_warnings) == 180
    assert parse_weight_kg(75, ok_warnings) == 75
    assert ok_warnings == []


def test_zero_vs_none_and_completeness_ratio() -> None:
    rec_a_item = _build_payload_item(player_id=1, shots_total=0, shots_on=0)
    rec_b_item = _build_payload_item(player_id=2, passes_accuracy=None, rating=None)
    result = validate_and_normalize_response(
        {"response": [rec_a_item, rec_b_item]},
        source="local-fixture",
        fetched_at="2026-11-27T15:00:00Z",
    )
    by_id = {r.player_id: r for r in result.records}

    rec_a = by_id[1]
    assert rec_a.shots_total == 0
    assert "shots_total" not in rec_a.missing_fields
    assert rec_a.completeness_ratio == 1.0

    rec_b = by_id[2]
    assert rec_b.passes_accuracy is None
    assert rec_b.rating is None
    assert "passes_accuracy" in rec_b.missing_fields
    assert "rating" in rec_b.missing_fields
    assert rec_b.completeness_ratio < 1.0

    rel = build_reliability_metadata(rec_b, is_cached=True, peer_group_size=1)
    assert rel.is_cached is True
    assert rel.peer_group_size == 1
    assert "peer_group_single_player" in rel.validation_warnings


def test_deduplication_same_grain_vs_transfer() -> None:
    dup_low = _build_payload_item(player_id=10, team_id=541, minutes=200, rating=None)
    dup_high = _build_payload_item(player_id=10, team_id=541, minutes=800, rating="7.50")
    transfer_item = _build_payload_item(player_id=2061, team_id=547, team_name="Girona FC")
    transfer_item["statistics"].append(
        _build_payload_item(player_id=2061, team_id=536, team_name="Sevilla FC")["statistics"][0]
    )

    result = validate_and_normalize_response(
        {"response": [dup_low, dup_high, transfer_item]},
        source="api-football",
        fetched_at="2026-11-27T15:00:00Z",
    )
    assert len(result.records) == 3
    assert "duplicate_grain:(10,541,140,2026)" in result.warnings

    kept_dup = next(r for r in result.records if r.player_id == 10)
    assert kept_dup.minutes == 800
    assert "duplicate_grain:(10,541,140,2026)" in kept_dup.validation_warnings

    transfer_records = [r for r in result.records if r.player_id == 2061]
    assert {r.team_id for r in transfer_records} == {547, 536}


def test_consistency_and_range_warnings() -> None:
    bad_item = _build_payload_item(
        minutes=-1,
        appearances=5,
        lineups=7,
        shots_total=4,
        shots_on=6,
        duels_total=10,
        duels_won=12,
        dribbles_attempts=3,
        dribbles_success=5,
        goals_total=1,
        penalty_scored=2,
        passes_accuracy=105,
    )
    result = validate_and_normalize_response(
        {"response": [bad_item]},
        source="api-football",
        fetched_at="2026-11-27T15:00:00Z",
    )
    rec = result.records[0]
    expected_warnings = {
        "negative_value:minutes",
        "out_of_range:passes_accuracy",
        "inconsistent_shots:shots_on>shots_total",
        "inconsistent_duels:duels_won>duels_total",
        "inconsistent_dribbles:dribbles_success>dribbles_attempts",
        "inconsistent_goals:penalty_scored>goals_total",
        "inconsistent_games:lineups>appearances",
    }
    assert expected_warnings <= set(rec.validation_warnings)
    assert rec.minutes is None
    assert rec.passes_accuracy is None


def test_sample_tier_boundaries() -> None:
    assert classify_sample_tier(None)[0] == "zero_minutes"
    assert classify_sample_tier(0)[0] == "zero_minutes"
    assert classify_sample_tier(1)[0] == "very_small_sample"
    assert classify_sample_tier(449)[0] == "very_small_sample"
    assert classify_sample_tier(450)[0] == "small_sample"
    assert classify_sample_tier(899)[0] == "small_sample"
    tier, warning = classify_sample_tier(900)
    assert tier == "sufficient"
    assert warning is None


def test_full_la_liga_fixtures_validate_cleanly() -> None:
    provider = LocalFixtureProvider()
    for season in (2025, 2026):
        resp = provider.fetch_players(league_id=140, season=season)
        result = validate_and_normalize_response(
            resp.payload,
            source=resp.source,
            fetched_at=resp.fetched_at,
        )
        assert result.rejected_count == 0
        for rec in result.records:
            assert rec.validation_warnings == [], (
                f"Unexpected validation warnings on {rec.player_name} ({season}): "
                f"{rec.validation_warnings}"
            )

        if season == 2025:
            fortea = next(r for r in result.records if r.player_id == 443595)
            assert fortea.minutes is None
            assert fortea.sample_tier == "zero_minutes"
            assert fortea.validation_warnings == []

        for role in ("Attacker", "Midfielder", "Defender"):
            active_peers = [
                r
                for r in result.records
                if r.position_group == role and r.minutes is not None and r.minutes > 0
            ]
            assert len(active_peers) >= 6, f"Expected >=6 active {role}s in {season}"

        gks = [r for r in result.records if r.position_group == "Goalkeeper"]
        assert len(gks) >= 2


def test_activity_with_null_minutes_emits_warning() -> None:
    bad_item = _build_payload_item(
        minutes=None,
        appearances=0,
        lineups=0,
        goals_total=1,
        shots_total=2,
        shots_on=1,
    )
    result = validate_and_normalize_response(
        {"response": [bad_item]},
        source="api-football",
        fetched_at="2026-11-27T15:00:00Z",
    )
    assert len(result.records) == 1
    assert "activity_with_zero_minutes" in result.records[0].validation_warnings


def test_fixture_player_ids_and_photo_urls_are_consistent() -> None:
    provider = LocalFixtureProvider()
    id_to_names: dict[int, set[str]] = {}
    name_to_ids: dict[str, set[int]] = {}

    for season in (2025, 2026):
        payload = provider.fetch_players(league_id=140, season=season).payload
        for item in payload.get("response", []):
            player = item["player"]
            player_id = int(player["id"])
            player_name = str(player["name"])
            expected_photo = f"https://media.api-sports.io/football/players/{player_id}.png"
            assert player["photo"] == expected_photo, (
                f"Photo mismatch for {player_name} ({season}): "
                f"{player['photo']} != {expected_photo}"
            )
            id_to_names.setdefault(player_id, set()).add(player_name)
            name_to_ids.setdefault(player_name, set()).add(player_id)

            for stat in item.get("statistics", []):
                team = stat["team"]
                team_id = int(team["id"])
                assert team["logo"] == f"https://media.api-sports.io/football/teams/{team_id}.png"

    assert all(len(names) == 1 for names in id_to_names.values()), (
        f"ID collisions found across fixtures: {id_to_names}"
    )
    assert all(len(ids) == 1 for ids in name_to_ids.values()), (
        f"Player ID drift across seasons: {name_to_ids}"
    )
