"""Optional PostgreSQL cache repository implementing CacheRepositoryProtocol."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

from app.schemas.player import NormalizedPlayerSeason
from app.schemas.provider import RawSnapshot
from app.storage.repository import (
    _canonicalize_position_group,
    _fold_text,
    _record_to_row_params,
    _row_to_normalized_player,
)
from app.storage.schema import REQUIRED_TABLES

POSTGRES_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS raw_snapshots (
        id BIGSERIAL PRIMARY KEY,
        endpoint TEXT NOT NULL,
        params_hash TEXT NOT NULL,
        params_json TEXT NOT NULL DEFAULT '{}',
        payload_json TEXT NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('api-football', 'local-fixture', 'soccerdata')),
        fetched_at TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (endpoint, params_hash, source)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_raw_snapshots_lookup
        ON raw_snapshots (endpoint, params_hash, source)
    """,
    """
    CREATE TABLE IF NOT EXISTS player_season_stats (
        id BIGSERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL,
        team_id INTEGER NOT NULL,
        league_id INTEGER NOT NULL,
        season INTEGER NOT NULL,
        player_name TEXT NOT NULL,
        firstname TEXT,
        lastname TEXT,
        age INTEGER,
        birth_date TEXT,
        birth_place TEXT,
        birth_country TEXT,
        nationality TEXT,
        height_cm INTEGER,
        weight_kg INTEGER,
        injured INTEGER,
        photo TEXT,
        team_name TEXT NOT NULL,
        team_logo TEXT,
        league_name TEXT NOT NULL,
        league_country TEXT,
        league_logo TEXT,
        position_raw TEXT,
        position_group TEXT NOT NULL,
        appearances INTEGER,
        lineups INTEGER,
        minutes INTEGER,
        jersey_number INTEGER,
        rating DOUBLE PRECISION,
        captain INTEGER,
        sub_in INTEGER,
        sub_out INTEGER,
        sub_bench INTEGER,
        shots_total INTEGER,
        shots_on INTEGER,
        goals_total INTEGER,
        goals_conceded INTEGER,
        assists INTEGER,
        saves INTEGER,
        passes_total INTEGER,
        passes_key INTEGER,
        passes_accuracy DOUBLE PRECISION,
        tackles_total INTEGER,
        tackles_blocks INTEGER,
        tackles_interceptions INTEGER,
        duels_total INTEGER,
        duels_won INTEGER,
        dribbles_attempts INTEGER,
        dribbles_success INTEGER,
        dribbles_past INTEGER,
        fouls_drawn INTEGER,
        fouls_committed INTEGER,
        cards_yellow INTEGER,
        cards_yellowred INTEGER,
        cards_red INTEGER,
        penalty_won INTEGER,
        penalty_committed INTEGER,
        penalty_scored INTEGER,
        penalty_missed INTEGER,
        penalty_saved INTEGER,
        xg DOUBLE PRECISION,
        npxg DOUBLE PRECISION,
        xa DOUBLE PRECISION,
        source TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        completeness_ratio DOUBLE PRECISION NOT NULL,
        missing_fields_json TEXT NOT NULL,
        validation_warnings_json TEXT NOT NULL,
        sample_tier TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (player_id, team_id, league_id, season, source)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_player_stats_cohort
        ON player_season_stats (league_id, season, position_group, source)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_player_stats_player
        ON player_season_stats (player_id, league_id, season, source)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_player_stats_source
        ON player_season_stats (league_id, season, source)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_player_stats_name
        ON player_season_stats (LOWER(player_name))
    """,
    """
    CREATE TABLE IF NOT EXISTS ingestion_runs (
        id BIGSERIAL PRIMARY KEY,
        run_id TEXT NOT NULL UNIQUE,
        league_id INTEGER NOT NULL,
        season INTEGER NOT NULL,
        source TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('started', 'success', 'partial', 'fallback', 'failed')),
        records_fetched INTEGER NOT NULL DEFAULT 0,
        records_upserted INTEGER NOT NULL DEFAULT 0,
        warnings_count INTEGER NOT NULL DEFAULT 0,
        error_message TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_ingestion_runs_scope
        ON ingestion_runs (league_id, season, started_at DESC)
    """,
)

POSTGRES_MIGRATION_STATEMENTS: tuple[str, ...] = (
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'raw_snapshots_source_check'
              AND conrelid = 'raw_snapshots'::regclass
              AND pg_get_constraintdef(oid) LIKE '%soccerdata%'
        ) THEN
            ALTER TABLE raw_snapshots DROP CONSTRAINT IF EXISTS raw_snapshots_source_check;
            ALTER TABLE raw_snapshots ADD CONSTRAINT raw_snapshots_source_check
                CHECK (source IN ('api-football', 'local-fixture', 'soccerdata'));
        END IF;
    END $$;
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conrelid = 'raw_snapshots'::regclass
              AND contype = 'u'
              AND pg_get_constraintdef(oid) = 'UNIQUE (endpoint, params_hash, source)'
        ) THEN
            ALTER TABLE raw_snapshots DROP CONSTRAINT IF EXISTS raw_snapshots_endpoint_params_hash_key;
            ALTER TABLE raw_snapshots ADD CONSTRAINT raw_snapshots_endpoint_params_hash_source_key
                UNIQUE (endpoint, params_hash, source);
        END IF;
    END $$;
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conrelid = 'player_season_stats'::regclass
              AND contype = 'u'
              AND pg_get_constraintdef(oid) = 'UNIQUE (player_id, team_id, league_id, season, source)'
        ) THEN
            ALTER TABLE player_season_stats DROP CONSTRAINT IF EXISTS player_season_stats_player_id_team_id_league_id_season_key;
            ALTER TABLE player_season_stats ADD CONSTRAINT player_season_stats_player_team_league_season_source_key
                UNIQUE (player_id, team_id, league_id, season, source);
        END IF;
    END $$;
    """,
    "ALTER TABLE player_season_stats ADD COLUMN IF NOT EXISTS xg DOUBLE PRECISION",
    "ALTER TABLE player_season_stats ADD COLUMN IF NOT EXISTS npxg DOUBLE PRECISION",
    "ALTER TABLE player_season_stats ADD COLUMN IF NOT EXISTS xa DOUBLE PRECISION",
)

_PG_UPSERT_PLAYER_SQL = """
INSERT INTO player_season_stats (
    player_id, team_id, league_id, season,
    player_name, firstname, lastname, age, birth_date, birth_place, birth_country,
    nationality, height_cm, weight_kg, injured, photo,
    team_name, team_logo, league_name, league_country, league_logo,
    position_raw, position_group, appearances, lineups, minutes, jersey_number, rating, captain,
    sub_in, sub_out, sub_bench,
    shots_total, shots_on, goals_total, goals_conceded, assists, saves,
    passes_total, passes_key, passes_accuracy,
    tackles_total, tackles_blocks, tackles_interceptions, duels_total, duels_won,
    dribbles_attempts, dribbles_success, dribbles_past,
    fouls_drawn, fouls_committed, cards_yellow, cards_yellowred, cards_red,
    penalty_won, penalty_committed, penalty_scored, penalty_missed, penalty_saved,
    xg, npxg, xa,
    source, fetched_at, completeness_ratio, missing_fields_json, validation_warnings_json,
    sample_tier, updated_at
) VALUES (
    %(player_id)s, %(team_id)s, %(league_id)s, %(season)s,
    %(player_name)s, %(firstname)s, %(lastname)s, %(age)s, %(birth_date)s, %(birth_place)s, %(birth_country)s,
    %(nationality)s, %(height_cm)s, %(weight_kg)s, %(injured)s, %(photo)s,
    %(team_name)s, %(team_logo)s, %(league_name)s, %(league_country)s, %(league_logo)s,
    %(position_raw)s, %(position_group)s, %(appearances)s, %(lineups)s, %(minutes)s, %(jersey_number)s, %(rating)s, %(captain)s,
    %(sub_in)s, %(sub_out)s, %(sub_bench)s,
    %(shots_total)s, %(shots_on)s, %(goals_total)s, %(goals_conceded)s, %(assists)s, %(saves)s,
    %(passes_total)s, %(passes_key)s, %(passes_accuracy)s,
    %(tackles_total)s, %(tackles_blocks)s, %(tackles_interceptions)s, %(duels_total)s, %(duels_won)s,
    %(dribbles_attempts)s, %(dribbles_success)s, %(dribbles_past)s,
    %(fouls_drawn)s, %(fouls_committed)s, %(cards_yellow)s, %(cards_yellowred)s, %(cards_red)s,
    %(penalty_won)s, %(penalty_committed)s, %(penalty_scored)s, %(penalty_missed)s, %(penalty_saved)s,
    %(xg)s, %(npxg)s, %(xa)s,
    %(source)s, %(fetched_at)s, %(completeness_ratio)s, %(missing_fields_json)s, %(validation_warnings_json)s,
    %(sample_tier)s, NOW()
)
ON CONFLICT (player_id, team_id, league_id, season, source) DO UPDATE SET
    player_name = EXCLUDED.player_name,
    firstname = EXCLUDED.firstname,
    lastname = EXCLUDED.lastname,
    age = EXCLUDED.age,
    birth_date = EXCLUDED.birth_date,
    birth_place = EXCLUDED.birth_place,
    birth_country = EXCLUDED.birth_country,
    nationality = EXCLUDED.nationality,
    height_cm = EXCLUDED.height_cm,
    weight_kg = EXCLUDED.weight_kg,
    injured = EXCLUDED.injured,
    photo = EXCLUDED.photo,
    team_name = EXCLUDED.team_name,
    team_logo = EXCLUDED.team_logo,
    league_name = EXCLUDED.league_name,
    league_country = EXCLUDED.league_country,
    league_logo = EXCLUDED.league_logo,
    position_raw = EXCLUDED.position_raw,
    position_group = EXCLUDED.position_group,
    appearances = EXCLUDED.appearances,
    lineups = EXCLUDED.lineups,
    minutes = EXCLUDED.minutes,
    jersey_number = EXCLUDED.jersey_number,
    rating = EXCLUDED.rating,
    captain = EXCLUDED.captain,
    sub_in = EXCLUDED.sub_in,
    sub_out = EXCLUDED.sub_out,
    sub_bench = EXCLUDED.sub_bench,
    shots_total = EXCLUDED.shots_total,
    shots_on = EXCLUDED.shots_on,
    goals_total = EXCLUDED.goals_total,
    goals_conceded = EXCLUDED.goals_conceded,
    assists = EXCLUDED.assists,
    saves = EXCLUDED.saves,
    passes_total = EXCLUDED.passes_total,
    passes_key = EXCLUDED.passes_key,
    passes_accuracy = EXCLUDED.passes_accuracy,
    tackles_total = EXCLUDED.tackles_total,
    tackles_blocks = EXCLUDED.tackles_blocks,
    tackles_interceptions = EXCLUDED.tackles_interceptions,
    duels_total = EXCLUDED.duels_total,
    duels_won = EXCLUDED.duels_won,
    dribbles_attempts = EXCLUDED.dribbles_attempts,
    dribbles_success = EXCLUDED.dribbles_success,
    dribbles_past = EXCLUDED.dribbles_past,
    fouls_drawn = EXCLUDED.fouls_drawn,
    fouls_committed = EXCLUDED.fouls_committed,
    cards_yellow = EXCLUDED.cards_yellow,
    cards_yellowred = EXCLUDED.cards_yellowred,
    cards_red = EXCLUDED.cards_red,
    penalty_won = EXCLUDED.penalty_won,
    penalty_committed = EXCLUDED.penalty_committed,
    penalty_scored = EXCLUDED.penalty_scored,
    penalty_missed = EXCLUDED.penalty_missed,
    penalty_saved = EXCLUDED.penalty_saved,
    xg = EXCLUDED.xg,
    npxg = EXCLUDED.npxg,
    xa = EXCLUDED.xa,
    source = EXCLUDED.source,
    fetched_at = EXCLUDED.fetched_at,
    completeness_ratio = EXCLUDED.completeness_ratio,
    missing_fields_json = EXCLUDED.missing_fields_json,
    validation_warnings_json = EXCLUDED.validation_warnings_json,
    sample_tier = EXCLUDED.sample_tier,
    updated_at = NOW()
"""


def redact_database_url(dsn: str) -> str:
    """Redact credentials in database connection strings before logging or __repr__."""
    try:
        parsed = urlsplit(dsn)
    except ValueError:
        return "***"
    if not parsed.scheme:
        return "***"
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    auth = "***@" if (parsed.username or parsed.password) else ""
    return f"{parsed.scheme}://{auth}{host}{port}{parsed.path}"


class PostgresCacheRepository:
    """PostgreSQL implementation of CacheRepositoryProtocol using optional psycopg driver."""

    @property
    def backend_name(self) -> str:
        """Return canonical backend identifier."""
        return "postgresql"

    def __init__(
        self,
        dsn: str,
        *,
        connection_factory: Callable[[], Any] | None = None,
    ) -> None:
        cleaned = dsn.strip()
        if not cleaned:
            raise ValueError("PostgreSQL connection URL must not be empty.")
        self._dsn = cleaned
        self._lock = threading.RLock()
        self._connection_factory = connection_factory or self._default_connect
        self.initialize()

    def __repr__(self) -> str:
        return f"PostgresCacheRepository(dsn={redact_database_url(self._dsn)!r})"

    def __str__(self) -> str:
        return self.__repr__()

    def _default_connect(self) -> Any:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL storage backend requires optional dependency 'psycopg[binary]'. "
                "Install it with: pip install 'scoutlens-backend[postgres]'"
            ) from exc
        return psycopg.connect(self._dsn, row_factory=dict_row)

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        with self._lock:
            conn = self._connection_factory()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def close(self) -> None:
        """No persistent connections are held between operations."""
        return None

    def initialize(self) -> None:
        """Create schema tables, indexes, and constraint migrations idempotently."""
        with self._connection() as conn:
            for statement in POSTGRES_SCHEMA_STATEMENTS:
                conn.execute(statement)
            for migration in POSTGRES_MIGRATION_STATEMENTS:
                conn.execute(migration)

    def init_db(self) -> None:
        """Alias for initialize()."""
        self.initialize()

    def is_ready(self) -> bool:
        """Return True when all required cache tables exist in the active schema."""
        placeholders = ", ".join("%s" for _ in REQUIRED_TABLES)
        with self._connection() as conn:
            rows = conn.execute(
                f"""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name IN ({placeholders})
                """,
                REQUIRED_TABLES,
            ).fetchall()
            present = {row["table_name"] for row in rows}
            return all(tbl in present for tbl in REQUIRED_TABLES)

    def get_raw_snapshot(
        self,
        endpoint: str,
        params_hash: str,
        source: str | None = None,
    ) -> RawSnapshot | None:
        """Fetch a cached raw API snapshot by (endpoint, params_hash) and optional source."""
        with self._connection() as conn:
            if source is not None:
                row = conn.execute(
                    """
                    SELECT id, endpoint, params_hash, params_json, payload_json, source, fetched_at,
                           CAST(created_at AS TEXT) AS created_at
                    FROM raw_snapshots
                    WHERE endpoint = %s AND params_hash = %s AND source = %s
                    """,
                    (endpoint, params_hash, source),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT id, endpoint, params_hash, params_json, payload_json, source, fetched_at,
                           CAST(created_at AS TEXT) AS created_at
                    FROM raw_snapshots
                    WHERE endpoint = %s AND params_hash = %s
                    ORDER BY fetched_at DESC, id DESC
                    LIMIT 1
                    """,
                    (endpoint, params_hash),
                ).fetchone()
            if row is None:
                return None
            return RawSnapshot(
                id=row["id"],
                endpoint=row["endpoint"],
                params_hash=row["params_hash"],
                params_json=row["params_json"],
                payload=json.loads(row["payload_json"]),
                source=row["source"],
                fetched_at=row["fetched_at"],
                created_at=str(row["created_at"]),
            )

    def save_raw_snapshot(
        self,
        endpoint: str,
        params_hash: str,
        payload: dict[str, Any],
        source: str,
        fetched_at: str,
        params: dict[str, Any] | None = None,
    ) -> None:
        """Insert or update a raw JSON snapshot keyed by (endpoint, params_hash, source)."""
        params_json = json.dumps(params or {}, sort_keys=True, ensure_ascii=True, default=str)
        payload_json = json.dumps(payload, ensure_ascii=False)
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO raw_snapshots (
                    endpoint, params_hash, params_json, payload_json, source, fetched_at
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (endpoint, params_hash, source) DO UPDATE SET
                    params_json = EXCLUDED.params_json,
                    payload_json = EXCLUDED.payload_json,
                    fetched_at = EXCLUDED.fetched_at,
                    created_at = NOW()
                """,
                (endpoint, params_hash, params_json, payload_json, source, fetched_at),
            )

    def upsert_player_season_stats(self, records: list[NormalizedPlayerSeason]) -> int:
        """Upsert normalized player-season records at (player_id, team_id, league_id, season, source) grain."""
        if not records:
            return 0
        rows_to_upsert = [_record_to_row_params(record) for record in records]
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.executemany(_PG_UPSERT_PLAYER_SQL, rows_to_upsert)
        return len(records)

    def replace_season_source_stats(
        self,
        league_id: int,
        season: int,
        source: str,
        records: list[NormalizedPlayerSeason],
    ) -> int:
        """Atomically replace all rows for (league_id, season, source) to prune stale entries."""
        if not records:
            return 0
        rows_to_upsert = [_record_to_row_params(record) for record in records]
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM player_season_stats WHERE league_id = %s AND season = %s AND source = %s",
                    (league_id, season, source),
                )
                cur.executemany(_PG_UPSERT_PLAYER_SQL, rows_to_upsert)
        return len(records)

    def query_players(
        self,
        league_id: int,
        season: int | None = None,
        search: str | None = None,
        position_group: str | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Query cached player-season records with optional season, search, position, and source filters."""
        clauses = ["league_id = %s"]
        params: list[Any] = [league_id]

        if season is not None:
            clauses.append("season = %s")
            params.append(season)

        if source is not None:
            clauses.append("source = %s")
            params.append(source)

        if (
            position_group is not None
            and position_group.strip()
            and position_group.strip().lower() != "all"
        ):
            clauses.append("position_group = %s")
            params.append(_canonicalize_position_group(position_group))

        sql = (
            "SELECT * FROM player_season_stats "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY COALESCE(minutes, -1) DESC, player_name ASC, team_id ASC"
        )
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            records = [_row_to_normalized_player(row) for row in rows]

        if search is not None and search.strip():
            folded = _fold_text(search.strip())
            records = [
                rec
                for rec in records
                if folded in _fold_text(rec.player_name)
                or folded in _fold_text(f"{rec.firstname or ''} {rec.lastname or ''}")
            ]
        return records

    def get_player_records(
        self,
        player_id: int,
        league_id: int = 140,
        season: int | None = None,
        team_id: int | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Fetch all cached records for a specific player across seasons/teams and optional source."""
        clauses = ["player_id = %s", "league_id = %s"]
        params: list[Any] = [player_id, league_id]
        if season is not None:
            clauses.append("season = %s")
            params.append(season)
        if team_id is not None:
            clauses.append("team_id = %s")
            params.append(team_id)
        if source is not None:
            clauses.append("source = %s")
            params.append(source)

        sql = (
            "SELECT * FROM player_season_stats "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY season DESC, COALESCE(minutes, -1) DESC, team_id ASC"
        )
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_normalized_player(row) for row in rows]

    def get_peer_group(
        self,
        league_id: int,
        season: int,
        position_group: str,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Return all cached records in a (league_id, season, position_group) cohort."""
        clauses = ["league_id = %s", "season = %s", "position_group = %s"]
        params: list[Any] = [league_id, season, position_group]
        if source is not None:
            clauses.append("source = %s")
            params.append(source)
        with self._connection() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM player_season_stats
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(minutes, -1) DESC, player_id ASC, team_id ASC
                """,
                params,
            ).fetchall()
            return [_row_to_normalized_player(row) for row in rows]

    def get_season_player_counts(
        self,
        league_id: int = 140,
        source: str | None = None,
    ) -> dict[int, int]:
        """Return distinct player counts per season for a league and optional source."""
        clauses = ["league_id = %s"]
        params: list[Any] = [league_id]
        if source is not None:
            clauses.append("source = %s")
            params.append(source)
        with self._connection() as conn:
            rows = conn.execute(
                f"""
                SELECT season, COUNT(DISTINCT player_id) AS cnt
                FROM player_season_stats
                WHERE {' AND '.join(clauses)}
                GROUP BY season
                ORDER BY season ASC
                """,
                params,
            ).fetchall()
            return {int(row["season"]): int(row["cnt"]) for row in rows}

    def has_cached_season(
        self,
        league_id: int,
        season: int,
        source: str | None = None,
    ) -> bool:
        """Return True if at least one player record exists for (league_id, season) and optional source."""
        clauses = ["league_id = %s", "season = %s"]
        params: list[Any] = [league_id, season]
        if source is not None:
            clauses.append("source = %s")
            params.append(source)
        with self._connection() as conn:
            row = conn.execute(
                f"SELECT 1 AS present FROM player_season_stats WHERE {' AND '.join(clauses)} LIMIT 1",
                params,
            ).fetchone()
            return row is not None

    def record_ingestion_run(
        self,
        *,
        run_id: str,
        league_id: int,
        season: int,
        source: str,
        status: str,
        records_fetched: int = 0,
        records_upserted: int = 0,
        warnings_count: int = 0,
        error_message: str | None = None,
        started_at: str,
        finished_at: str | None = None,
    ) -> None:
        """Insert or update an ingestion run audit log entry."""
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_runs (
                    run_id, league_id, season, source, status,
                    records_fetched, records_upserted, warnings_count,
                    error_message, started_at, finished_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    source = EXCLUDED.source,
                    records_fetched = EXCLUDED.records_fetched,
                    records_upserted = EXCLUDED.records_upserted,
                    warnings_count = EXCLUDED.warnings_count,
                    error_message = EXCLUDED.error_message,
                    finished_at = EXCLUDED.finished_at
                """,
                (
                    run_id,
                    league_id,
                    season,
                    source,
                    status,
                    records_fetched,
                    records_upserted,
                    warnings_count,
                    error_message,
                    started_at,
                    finished_at,
                ),
            )

    def get_latest_ingestion_run(
        self,
        league_id: int,
        season: int,
    ) -> dict[str, Any] | None:
        """Return the most recent ingestion_runs row for (league_id, season)."""
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM ingestion_runs
                WHERE league_id = %s AND season = %s
                ORDER BY started_at DESC, id DESC
                LIMIT 1
                """,
                (league_id, season),
            ).fetchone()
            return dict(row) if row is not None else None
