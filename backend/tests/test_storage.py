"""Offline tests for SQLite CacheRepository storage and grain invariants."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.ingestion.local_fixture import LocalFixtureProvider
from app.schemas.player import NormalizedPlayerSeason
from app.storage.repository import CacheRepository, compute_params_hash
from app.validation.pipeline import validate_and_normalize_response


def _make_record(
    *,
    player_id: int = 18420,
    team_id: int = 547,
    league_id: int = 140,
    season: int = 2026,
    player_name: str = "Bryan Gil",
    team_name: str = "Girona FC",
    position_group: str = "Midfielder",
    minutes: int | None = 310,
    goals_total: int | None = 1,
    rating: float | None = 6.88,
    passes_accuracy: float | None = 78.0,
) -> NormalizedPlayerSeason:
    return NormalizedPlayerSeason(
        player_id=player_id,
        team_id=team_id,
        league_id=league_id,
        season=season,
        player_name=player_name,
        firstname="Bryan",
        lastname="Gil",
        team_name=team_name,
        league_name="La Liga",
        position_raw=position_group,
        position_group=position_group,  # type: ignore[arg-type]
        appearances=5 if (minutes or 0) > 0 else 0,
        lineups=3 if (minutes or 0) > 0 else 0,
        minutes=minutes,
        rating=rating,
        goals_total=goals_total,
        passes_accuracy=passes_accuracy,
        source="local-fixture",
        fetched_at="2026-11-27T15:00:00Z",
        completeness_ratio=0.9,
        missing_fields=[],
        validation_warnings=[],
        sample_tier="zero_minutes" if not minutes else "very_small_sample",
    )


def test_init_db_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "scoutlens.db"
    repo = CacheRepository(db_file)
    repo.init_db()
    repo.initialize()
    assert repo.is_ready() is True

    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert {"raw_snapshots", "player_season_stats", "ingestion_runs"} <= tables


def test_raw_snapshot_roundtrip_and_upsert(tmp_path: Path) -> None:
    db_file = tmp_path / "snapshots.db"
    repo = CacheRepository(db_file)
    params_hash = compute_params_hash({"league": 140, "season": 2026})

    repo.save_raw_snapshot(
        endpoint="/players",
        params_hash=params_hash,
        payload={"results": 1, "response": [{"id": 1}]},
        source="local-fixture",
        fetched_at="2026-11-27T15:00:00Z",
        params={"league": 140, "season": 2026},
    )
    snap = repo.get_raw_snapshot("/players", params_hash)
    assert snap is not None
    assert snap.payload["results"] == 1
    assert snap.source == "local-fixture"

    repo.save_raw_snapshot(
        endpoint="/players",
        params_hash=params_hash,
        payload={"results": 2, "response": [{"id": 1}, {"id": 2}]},
        source="api-football",
        fetched_at="2026-11-27T16:00:00Z",
    )
    updated = repo.get_raw_snapshot("/players", params_hash)
    assert updated is not None
    assert updated.payload["results"] == 2
    assert updated.source == "api-football"

    with sqlite3.connect(db_file) as conn:
        count = conn.execute("SELECT COUNT(*) FROM raw_snapshots").fetchone()[0]
    assert count == 1


def test_params_hash_deterministic() -> None:
    h1 = compute_params_hash({"season": 2026, "league": 140, "search": None})
    h2 = compute_params_hash({"league": 140, "season": 2026})
    assert h1 == h2
    assert len(h1) == 64


def test_upsert_multi_team_and_multi_season_grain(tmp_path: Path) -> None:
    repo = CacheRepository(tmp_path / "grain.db")
    records = [
        _make_record(player_id=18420, team_id=547, season=2025, minutes=620),
        _make_record(player_id=18420, team_id=547, season=2026, minutes=310),
        _make_record(
            player_id=18420,
            team_id=536,
            season=2026,
            team_name="Sevilla FC",
            minutes=440,
        ),
    ]
    assert repo.upsert_player_season_stats(records) == 3

    # Re-upsert updates existing grain rows without duplicating.
    records[2] = records[2].model_copy(update={"minutes": 455})
    repo.upsert_player_season_stats([records[2]])

    all_gil = repo.get_player_records(player_id=18420, league_id=140)
    assert len(all_gil) == 3
    sevilla = repo.get_player_records(player_id=18420, league_id=140, season=2026, team_id=536)
    assert len(sevilla) == 1
    assert sevilla[0].minutes == 455


def test_sqlite_preserves_zero_vs_none(tmp_path: Path) -> None:
    repo = CacheRepository(tmp_path / "zero_vs_none.db")
    record = _make_record(
        player_id=296667,
        team_id=529,
        season=2026,
        player_name="Gavi",
        minutes=0,
        goals_total=0,
        rating=None,
        passes_accuracy=None,
    )
    repo.upsert_player_season_stats([record])

    fetched = repo.get_player_records(player_id=296667, league_id=140, season=2026)
    assert len(fetched) == 1
    row = fetched[0]
    assert row.minutes == 0 and isinstance(row.minutes, int)
    assert row.goals_total == 0 and isinstance(row.goals_total, int)
    assert row.rating is None
    assert row.passes_accuracy is None


def test_query_players_filters(tmp_path: Path) -> None:
    repo = CacheRepository(tmp_path / "query.db")
    provider = LocalFixtureProvider()
    for season in (2025, 2026):
        resp = provider.fetch_players(league_id=140, season=season)
        res = validate_and_normalize_response(
            resp.payload,
            source=resp.source,
            fetched_at=resp.fetched_at,
        )
        repo.upsert_player_season_stats(res.records)

    counts = repo.get_season_player_counts(league_id=140)
    assert counts[2025] == 23
    assert counts[2026] == 24  # 24 distinct players across 25 rows

    attackers_2026 = repo.query_players(league_id=140, season=2026, position_group="Attacker")
    assert len(attackers_2026) == 8

    alvarez = repo.query_players(league_id=140, season=2025, search="alvarez")
    assert len(alvarez) == 1
    assert alvarez[0].player_id == 154

    mids_2026 = repo.get_peer_group(league_id=140, season=2026, position_group="Midfielder")
    assert len(mids_2026) == 8

    # Direct query_players callers with non-canonical casing normalize cleanly.
    lower_attackers = repo.query_players(league_id=140, season=2026, position_group=" attacker ")
    assert len(lower_attackers) == 8
    assert all(r.position_group == "Attacker" for r in lower_attackers)


def test_ingestion_runs_audit_log(tmp_path: Path) -> None:
    repo = CacheRepository(tmp_path / "runs.db")
    repo.record_ingestion_run(
        run_id="run-1",
        league_id=140,
        season=2025,
        source="local-fixture",
        status="success",
        records_fetched=23,
        records_upserted=23,
        warnings_count=1,
        started_at="2026-11-27T15:00:00Z",
        finished_at="2026-11-27T15:00:01Z",
    )
    repo.record_ingestion_run(
        run_id="run-2",
        league_id=140,
        season=2026,
        source="local-fixture",
        status="fallback",
        records_fetched=24,
        records_upserted=25,
        warnings_count=2,
        error_message="Plan limit fallback",
        started_at="2026-11-27T15:01:00Z",
        finished_at="2026-11-27T15:01:02Z",
    )
    latest = repo.get_latest_ingestion_run(league_id=140, season=2026)
    assert latest is not None
    assert latest["run_id"] == "run-2"
    assert latest["status"] == "fallback"
    assert latest["records_upserted"] == 25
