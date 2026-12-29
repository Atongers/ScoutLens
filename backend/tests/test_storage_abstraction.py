"""Offline tests for CacheRepositoryProtocol, SQLite WAL hardening, factory, and Postgres contract."""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from app.config import DEFAULT_FIXTURES_DIR, Settings, get_settings
from app.schemas.player import NormalizedPlayerSeason
from app.storage import (
    CacheRepository,
    CacheRepositoryProtocol,
    PostgresCacheRepository,
    SQLiteCacheRepository,
    create_cache_repository,
)
from app.storage.postgres import (
    POSTGRES_MIGRATION_STATEMENTS,
    POSTGRES_SCHEMA_STATEMENTS,
    redact_database_url,
)
from app.storage.schema import REQUIRED_TABLES, SCHEMA_SQL


class _FakePostgresCursor:
    """Minimal DB-API cursor shim executing PostgresCacheRepository SQL against SQLite :memory:."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._inner: sqlite3.Cursor | None = None

    def __enter__(self) -> _FakePostgresCursor:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    @staticmethod
    def _translate_sql(sql: str) -> str:
        text = sql.strip()
        # Translate schema DDL and Postgres dialect expressions to SQLite equivalents for contract tests.
        text = re.sub(r"\bBIGSERIAL\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", text)
        text = re.sub(r"\bTIMESTAMPTZ\b", "TEXT", text)
        text = re.sub(r"\bDOUBLE\s+PRECISION\b", "REAL", text)
        text = re.sub(r"CREATE INDEX IF NOT EXISTS idx_player_stats_name\s+ON player_season_stats \(LOWER\(player_name\)\)",
                      "CREATE INDEX IF NOT EXISTS idx_player_stats_name ON player_season_stats (player_name COLLATE NOCASE)", text)
        text = text.replace("DEFAULT NOW()", "DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))")
        text = text.replace("NOW()", "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')")
        text = text.replace("EXCLUDED.", "excluded.")
        text = text.replace("CAST(created_at AS TEXT)", "created_at")
        text = re.sub(r"%\(([a-zA-Z0-9_]+)\)s", r":\1", text)
        text = text.replace("%s", "?")
        if "FROM information_schema.tables" in text:
            placeholders = ", ".join("?" for _ in REQUIRED_TABLES)
            return (
                "SELECT name AS table_name FROM sqlite_master "
                f"WHERE type = 'table' AND name IN ({placeholders})"
            )
        return text

    def execute(self, sql: str, params: Any = None) -> _FakePostgresCursor:
        translated = self._translate_sql(sql)
        upper_sql = translated.upper()
        if (
            upper_sql.startswith("DO $$")
            or (upper_sql.startswith("ALTER TABLE RAW_SNAPSHOTS ") and "CONSTRAINT" in upper_sql)
            or upper_sql.startswith("ALTER TABLE PLAYER_SEASON_STATS ADD COLUMN IF NOT EXISTS")
        ):
            return self
        if params is None:
            self._inner = self._conn.execute(translated)
        else:
            self._inner = self._conn.execute(translated, params)
        return self

    def executemany(self, sql: str, seq_of_params: list[dict[str, Any]]) -> None:
        translated = self._translate_sql(sql)
        self._conn.executemany(translated, seq_of_params)

    def fetchone(self) -> sqlite3.Row | None:
        return self._inner.fetchone() if self._inner is not None else None

    def fetchall(self) -> list[sqlite3.Row]:
        return self._inner.fetchall() if self._inner is not None else []


class _FakePostgresConnection:
    """In-memory connection shim tracking executes against a shared sqlite3.Connection."""

    def __init__(self, shared_sqlite: sqlite3.Connection) -> None:
        self._conn = shared_sqlite

    def cursor(self) -> _FakePostgresCursor:
        return _FakePostgresCursor(self._conn)

    def execute(self, sql: str, params: Any = None) -> _FakePostgresCursor:
        cur = self.cursor()
        return cur.execute(sql, params)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        # Leave shared in-memory DB open across repository operations during the test.
        return None


def _sample_record(
    *,
    player_id: int = 133609,
    team_id: int = 529,
    team_name: str = "FC Barcelona",
    league_id: int = 140,
    season: int = 2026,
    player_name: str = "Lamine Yamal",
    firstname: str | None = "Lamine",
    lastname: str | None = "Yamal",
    minutes: int | None = 1200,
    goals_total: int | None = 0,
    assists: int | None = None,
    xg: float | None = None,
    npxg: float | None = None,
    xa: float | None = None,
) -> NormalizedPlayerSeason:
    return NormalizedPlayerSeason(
        player_id=player_id,
        team_id=team_id,
        league_id=league_id,
        season=season,
        player_name=player_name,
        firstname=firstname,
        lastname=lastname,
        position_raw="Attacker",
        position_group="Attacker",
        team_name=team_name,
        league_name="La Liga",
        appearances=14,
        lineups=13,
        minutes=minutes,
        goals_total=goals_total,
        assists=assists,
        xg=xg,
        npxg=npxg,
        xa=xa,
        source="api-football",
        fetched_at="2026-12-08T12:00:00Z",
        completeness_ratio=0.9,
        missing_fields=["assists"] if assists is None else [],
        validation_warnings=[],
        sample_tier="sufficient" if (minutes or 0) >= 900 else "zero_minutes",
    )


def test_sqlite_repository_conforms_to_protocol_and_enables_wal(tmp_path: Path) -> None:
    db_file = tmp_path / "wal_check.db"
    repo = SQLiteCacheRepository(db_file)
    try:
        assert CacheRepository is SQLiteCacheRepository
        assert isinstance(repo, CacheRepositoryProtocol)
        assert repo.backend_name == "sqlite"
        assert repo.is_ready() is True

        with sqlite3.connect(str(db_file)) as check_conn:
            journal_mode = str(check_conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        assert journal_mode == "wal"

        with repo._connection() as active_conn:
            busy_timeout = int(active_conn.execute("PRAGMA busy_timeout").fetchone()[0])
        assert busy_timeout == 5000
    finally:
        repo.close()


def test_factory_routing_and_database_url_redaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Default unset DATABASE_URL uses SQLiteCacheRepository at settings.db_path.
    default_settings = Settings(
        data_mode="fixture",
        db_path=tmp_path / "default.db",
        fixtures_dir=DEFAULT_FIXTURES_DIR,
    )
    default_repo = create_cache_repository(default_settings)
    assert isinstance(default_repo, SQLiteCacheRepository)
    assert default_repo.backend_name == "sqlite"

    # Explicit sqlite:///:memory: routes to in-memory SQLite.
    mem_settings = Settings(
        data_mode="fixture",
        database_url=SecretStr("sqlite:///:memory:"),
        fixtures_dir=DEFAULT_FIXTURES_DIR,
    )
    mem_repo = create_cache_repository(mem_settings)
    try:
        assert isinstance(mem_repo, SQLiteCacheRepository)
        assert mem_repo._is_memory is True
        assert mem_repo.is_ready() is True
    finally:
        mem_repo.close()

    # postgresql:// and postgres:// route cleanly to PostgresCacheRepository.
    shared = sqlite3.connect(":memory:", check_same_thread=False)
    shared.row_factory = sqlite3.Row
    try:
        pg_settings = Settings(
            data_mode="fixture",
            database_url=SecretStr("postgresql://scout:super-secret-db-pw@localhost:5432/scoutlens"),
            fixtures_dir=DEFAULT_FIXTURES_DIR,
        )
        assert "super-secret-db-pw" not in repr(pg_settings)
        assert "super-secret-db-pw" not in str(pg_settings)

        pg_repo = create_cache_repository(
            pg_settings,
            postgres_connection_factory=lambda: _FakePostgresConnection(shared),
        )
        assert isinstance(pg_repo, PostgresCacheRepository)
        assert isinstance(pg_repo, CacheRepositoryProtocol)
        assert pg_repo.backend_name == "postgresql"
        assert "super-secret-db-pw" not in repr(pg_repo)
        assert redact_database_url("postgres://u:pw123@db.internal:5432/app") == "postgres://***@db.internal:5432/app"
    finally:
        shared.close()

    # Unsupported scheme fails fast without leaking password.
    bad_settings = Settings(
        data_mode="fixture",
        database_url=SecretStr("mysql://admin:secret999@host:3306/db"),
        fixtures_dir=DEFAULT_FIXTURES_DIR,
    )
    with pytest.raises(ValueError) as exc_info:
        create_cache_repository(bad_settings)
    assert "secret999" not in str(exc_info.value)

    # Env loading reads DATABASE_URL safely as SecretStr.
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    loaded = get_settings(use_dotenv=False)
    assert loaded.has_database_url is True
    assert loaded.get_database_url_value() == "sqlite:///:memory:"


def test_postgres_repository_raises_clear_error_when_driver_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(RuntimeError, match="scoutlens-backend\\[postgres\\]"):
        PostgresCacheRepository("postgresql://user:pass@localhost:5432/scoutlens")


def test_postgres_schema_ddl_parity_and_contract_operations() -> None:
    joined_pg_ddl = "\n".join(POSTGRES_SCHEMA_STATEMENTS)
    for table in REQUIRED_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {table}" in SCHEMA_SQL
        assert f"CREATE TABLE IF NOT EXISTS {table}" in joined_pg_ddl
    assert "UNIQUE (endpoint, params_hash, source)" in joined_pg_ddl
    assert "UNIQUE (player_id, team_id, league_id, season, source)" in joined_pg_ddl
    assert "'soccerdata'" in joined_pg_ddl
    assert any("pg_constraint" in stmt and "raw_snapshots_source_check" in stmt for stmt in POSTGRES_MIGRATION_STATEMENTS)
    assert any("pg_constraint" in stmt and "UNIQUE (endpoint, params_hash, source)" in stmt for stmt in POSTGRES_MIGRATION_STATEMENTS)
    assert any("pg_constraint" in stmt and "UNIQUE (player_id, team_id, league_id, season, source)" in stmt for stmt in POSTGRES_MIGRATION_STATEMENTS)
    for col in ("xg", "npxg", "xa"):
        assert f"{col} DOUBLE PRECISION" in joined_pg_ddl
        assert any(f"ADD COLUMN IF NOT EXISTS {col}" in stmt for stmt in POSTGRES_MIGRATION_STATEMENTS)

    shared = sqlite3.connect(":memory:", check_same_thread=False)
    shared.row_factory = sqlite3.Row
    try:
        repo = PostgresCacheRepository(
            "postgresql://scout:pw@localhost:5432/scoutlens",
            connection_factory=lambda: _FakePostgresConnection(shared),
        )
        assert repo.is_ready() is True

        # Raw snapshot save/get roundtrip
        repo.save_raw_snapshot(
            endpoint="/players",
            params_hash="abc123",
            payload={"response": [{"player": {"id": 1}}]},
            source="api-football",
            fetched_at="2026-12-08T12:00:00Z",
            params={"league": 140, "season": 2026},
        )
        snap = repo.get_raw_snapshot("/players", "abc123")
        assert snap is not None
        assert snap.payload["response"][0]["player"]["id"] == 1

        # Also verify soccerdata snapshot roundtrip
        repo.save_raw_snapshot(
            endpoint="/players",
            params_hash="sd-abc123",
            payload={"response": []},
            source="soccerdata",
            fetched_at="2026-12-10T12:00:00Z",
            params={"league": 140, "season": 2026},
        )
        sd_snap = repo.get_raw_snapshot("/players", "sd-abc123")
        assert sd_snap is not None
        assert sd_snap.source == "soccerdata"

        # Preserve (player_id, team_id, league_id, season) grain + 0 vs None parity
        stint_a = _sample_record(
            player_id=101,
            team_id=529,
            team_name="FC Barcelona",
            player_name="José Ángel",
            firstname="José",
            lastname="Ángel",
            minutes=0,
            goals_total=0,
            assists=None,
            xg=0.0,
            npxg=0.0,
            xa=None,
        )
        stint_b = _sample_record(
            player_id=101,
            team_id=530,
            team_name="Atlético Madrid",
            player_name="José Ángel",
            firstname="José",
            lastname="Ángel",
            minutes=950,
            goals_total=3,
            assists=2,
            xg=2.8,
            npxg=2.0,
            xa=1.9,
        )
        assert repo.upsert_player_season_stats([stint_a, stint_b]) == 2
        assert repo.has_cached_season(140, 2026) is True
        assert repo.get_season_player_counts(140) == {2026: 1}

        fetched = repo.get_player_records(player_id=101, league_id=140, season=2026)
        assert len(fetched) == 2
        zero_stint = next(rec for rec in fetched if rec.team_id == 529)
        assert zero_stint.minutes == 0
        assert zero_stint.goals_total == 0
        assert zero_stint.assists is None
        assert zero_stint.xg == 0.0
        assert zero_stint.npxg == 0.0
        assert zero_stint.xa is None
        active_stint = next(rec for rec in fetched if rec.team_id == 530)
        assert active_stint.xg == pytest.approx(2.8)
        assert active_stint.npxg == pytest.approx(2.0)
        assert active_stint.xa == pytest.approx(1.9)

        # Accent-insensitive query_players and cohort retrieval
        search_hits = repo.query_players(league_id=140, season=2026, search="jose")
        assert len(search_hits) == 2
        cohort = repo.get_peer_group(league_id=140, season=2026, position_group="Attacker")
        assert len(cohort) == 2

        # Verify cross-source isolation & atomic replace pruning on Postgres repository
        repo.save_raw_snapshot(
            endpoint="/players",
            params_hash="abc123",
            payload={"response": [{"player": {"id": 999}}]},
            source="local-fixture",
            fetched_at="2026-12-09T12:00:00Z",
            params={"league": 140, "season": 2026},
        )
        assert repo.get_raw_snapshot("/players", "abc123", source="api-football").payload["response"][0]["player"]["id"] == 1
        assert repo.get_raw_snapshot("/players", "abc123", source="local-fixture").payload["response"][0]["player"]["id"] == 999

        fx_copy = stint_b.model_copy(update={"source": "local-fixture", "goals_total": 0})
        repo.upsert_player_season_stats([fx_copy])
        assert repo.get_season_player_counts(140, source="api-football") == {2026: 1}
        assert repo.get_season_player_counts(140, source="local-fixture") == {2026: 1}
        assert repo.replace_season_source_stats(140, 2026, "api-football", [stint_b]) == 1
        assert len(repo.query_players(140, 2026, source="api-football")) == 1
        assert repo.query_players(140, 2026, source="local-fixture")[0].goals_total == 0

        # Ingestion audit log
        repo.record_ingestion_run(
            run_id="run-pg-1",
            league_id=140,
            season=2026,
            source="api-football",
            status="success",
            records_fetched=2,
            records_upserted=2,
            warnings_count=0,
            started_at="2026-12-08T12:00:00Z",
            finished_at="2026-12-08T12:00:05Z",
        )
        latest = repo.get_latest_ingestion_run(140, 2026)
        assert latest is not None
        assert latest["run_id"] == "run-pg-1"
        assert latest["status"] == "success"
    finally:
        shared.close()
