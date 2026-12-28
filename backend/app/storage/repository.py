"""SQLite cache repository for raw snapshots, normalized stats, and ingestion runs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.schemas.player import NormalizedPlayerSeason
from app.schemas.provider import RawSnapshot
from app.storage.schema import REQUIRED_TABLES, SCHEMA_SQL

_CANONICAL_POSITION_GROUPS: dict[str, str] = {
    "attacker": "Attacker",
    "midfielder": "Midfielder",
    "defender": "Defender",
    "goalkeeper": "Goalkeeper",
    "unknown": "Unknown",
}


def _canonicalize_position_group(value: str) -> str:
    cleaned = value.strip()
    return _CANONICAL_POSITION_GROUPS.get(cleaned.lower(), cleaned)


def _fold_text(value: str | None) -> str:
    """Normalize text for accent-insensitive, case-insensitive matching."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return without_marks.casefold()


def _escape_like(pattern: str) -> str:
    """Escape SQLite LIKE wildcards using backslash escape."""
    return (
        pattern.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def compute_params_hash(params: Mapping[str, Any] | None) -> str:
    """Compute deterministic SHA-256 hex digest for canonicalized query parameters."""
    cleaned: dict[str, Any] = {}
    if params:
        for key, value in params.items():
            if value is None:
                continue
            cleaned[str(key)] = value
    serialized = json.dumps(
        cleaned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _optional_bool_to_int(value: bool | None) -> int | None:
    if value is None:
        return None
    return 1 if value else 0


def _int_to_optional_bool(value: int | None) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _row_to_normalized_player(row: Mapping[str, Any]) -> NormalizedPlayerSeason:
    """Hydrate a NormalizedPlayerSeason while strictly preserving 0 vs None semantics."""
    missing_raw = row["missing_fields_json"]
    warnings_raw = row["validation_warnings_json"]
    return NormalizedPlayerSeason(
        player_id=row["player_id"],
        team_id=row["team_id"],
        league_id=row["league_id"],
        season=row["season"],
        player_name=row["player_name"],
        firstname=row["firstname"],
        lastname=row["lastname"],
        age=row["age"],
        birth_date=row["birth_date"],
        birth_place=row["birth_place"],
        birth_country=row["birth_country"],
        nationality=row["nationality"],
        height_cm=row["height_cm"],
        weight_kg=row["weight_kg"],
        injured=_int_to_optional_bool(row["injured"]),
        photo=row["photo"],
        team_name=row["team_name"],
        team_logo=row["team_logo"],
        league_name=row["league_name"],
        league_country=row["league_country"],
        league_logo=row["league_logo"],
        position_raw=row["position_raw"],
        position_group=row["position_group"],
        appearances=row["appearances"],
        lineups=row["lineups"],
        minutes=row["minutes"],
        jersey_number=row["jersey_number"],
        rating=row["rating"],
        captain=_int_to_optional_bool(row["captain"]),
        sub_in=row["sub_in"],
        sub_out=row["sub_out"],
        sub_bench=row["sub_bench"],
        shots_total=row["shots_total"],
        shots_on=row["shots_on"],
        goals_total=row["goals_total"],
        goals_conceded=row["goals_conceded"],
        assists=row["assists"],
        saves=row["saves"],
        passes_total=row["passes_total"],
        passes_key=row["passes_key"],
        passes_accuracy=row["passes_accuracy"],
        tackles_total=row["tackles_total"],
        tackles_blocks=row["tackles_blocks"],
        tackles_interceptions=row["tackles_interceptions"],
        duels_total=row["duels_total"],
        duels_won=row["duels_won"],
        dribbles_attempts=row["dribbles_attempts"],
        dribbles_success=row["dribbles_success"],
        dribbles_past=row["dribbles_past"],
        fouls_drawn=row["fouls_drawn"],
        fouls_committed=row["fouls_committed"],
        cards_yellow=row["cards_yellow"],
        cards_yellowred=row["cards_yellowred"],
        cards_red=row["cards_red"],
        penalty_won=row["penalty_won"],
        penalty_committed=row["penalty_committed"],
        penalty_scored=row["penalty_scored"],
        penalty_missed=row["penalty_missed"],
        penalty_saved=row["penalty_saved"],
        xg=row["xg"],
        npxg=row["npxg"],
        xa=row["xa"],
        source=row["source"],
        fetched_at=row["fetched_at"],
        completeness_ratio=row["completeness_ratio"],
        missing_fields=json.loads(missing_raw) if isinstance(missing_raw, str) else list(missing_raw),
        validation_warnings=(
            json.loads(warnings_raw) if isinstance(warnings_raw, str) else list(warnings_raw)
        ),
        sample_tier=row["sample_tier"],
    )


def _record_to_row_params(record: NormalizedPlayerSeason) -> dict[str, Any]:
    """Serialize a NormalizedPlayerSeason to named DB parameters without coercing None to 0."""
    return {
        "player_id": record.player_id,
        "team_id": record.team_id,
        "league_id": record.league_id,
        "season": record.season,
        "player_name": record.player_name,
        "firstname": record.firstname,
        "lastname": record.lastname,
        "age": record.age,
        "birth_date": record.birth_date,
        "birth_place": record.birth_place,
        "birth_country": record.birth_country,
        "nationality": record.nationality,
        "height_cm": record.height_cm,
        "weight_kg": record.weight_kg,
        "injured": _optional_bool_to_int(record.injured),
        "photo": record.photo,
        "team_name": record.team_name,
        "team_logo": record.team_logo,
        "league_name": record.league_name,
        "league_country": record.league_country,
        "league_logo": record.league_logo,
        "position_raw": record.position_raw,
        "position_group": record.position_group,
        "appearances": record.appearances,
        "lineups": record.lineups,
        "minutes": record.minutes,
        "jersey_number": record.jersey_number,
        "rating": record.rating,
        "captain": _optional_bool_to_int(record.captain),
        "sub_in": record.sub_in,
        "sub_out": record.sub_out,
        "sub_bench": record.sub_bench,
        "shots_total": record.shots_total,
        "shots_on": record.shots_on,
        "goals_total": record.goals_total,
        "goals_conceded": record.goals_conceded,
        "assists": record.assists,
        "saves": record.saves,
        "passes_total": record.passes_total,
        "passes_key": record.passes_key,
        "passes_accuracy": record.passes_accuracy,
        "tackles_total": record.tackles_total,
        "tackles_blocks": record.tackles_blocks,
        "tackles_interceptions": record.tackles_interceptions,
        "duels_total": record.duels_total,
        "duels_won": record.duels_won,
        "dribbles_attempts": record.dribbles_attempts,
        "dribbles_success": record.dribbles_success,
        "dribbles_past": record.dribbles_past,
        "fouls_drawn": record.fouls_drawn,
        "fouls_committed": record.fouls_committed,
        "cards_yellow": record.cards_yellow,
        "cards_yellowred": record.cards_yellowred,
        "cards_red": record.cards_red,
        "penalty_won": record.penalty_won,
        "penalty_committed": record.penalty_committed,
        "penalty_scored": record.penalty_scored,
        "penalty_missed": record.penalty_missed,
        "penalty_saved": record.penalty_saved,
        "xg": record.xg,
        "npxg": record.npxg,
        "xa": record.xa,
        "source": record.source,
        "fetched_at": record.fetched_at,
        "completeness_ratio": record.completeness_ratio,
        "missing_fields_json": json.dumps(record.missing_fields, ensure_ascii=True),
        "validation_warnings_json": json.dumps(record.validation_warnings, ensure_ascii=False),
        "sample_tier": record.sample_tier,
    }


_UPSERT_PLAYER_SQL = """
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
    :player_id, :team_id, :league_id, :season,
    :player_name, :firstname, :lastname, :age, :birth_date, :birth_place, :birth_country,
    :nationality, :height_cm, :weight_kg, :injured, :photo,
    :team_name, :team_logo, :league_name, :league_country, :league_logo,
    :position_raw, :position_group, :appearances, :lineups, :minutes, :jersey_number, :rating, :captain,
    :sub_in, :sub_out, :sub_bench,
    :shots_total, :shots_on, :goals_total, :goals_conceded, :assists, :saves,
    :passes_total, :passes_key, :passes_accuracy,
    :tackles_total, :tackles_blocks, :tackles_interceptions, :duels_total, :duels_won,
    :dribbles_attempts, :dribbles_success, :dribbles_past,
    :fouls_drawn, :fouls_committed, :cards_yellow, :cards_yellowred, :cards_red,
    :penalty_won, :penalty_committed, :penalty_scored, :penalty_missed, :penalty_saved,
    :xg, :npxg, :xa,
    :source, :fetched_at, :completeness_ratio, :missing_fields_json, :validation_warnings_json,
    :sample_tier, strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
)
ON CONFLICT(player_id, team_id, league_id, season, source) DO UPDATE SET
    player_name = excluded.player_name,
    firstname = excluded.firstname,
    lastname = excluded.lastname,
    age = excluded.age,
    birth_date = excluded.birth_date,
    birth_place = excluded.birth_place,
    birth_country = excluded.birth_country,
    nationality = excluded.nationality,
    height_cm = excluded.height_cm,
    weight_kg = excluded.weight_kg,
    injured = excluded.injured,
    photo = excluded.photo,
    team_name = excluded.team_name,
    team_logo = excluded.team_logo,
    league_name = excluded.league_name,
    league_country = excluded.league_country,
    league_logo = excluded.league_logo,
    position_raw = excluded.position_raw,
    position_group = excluded.position_group,
    appearances = excluded.appearances,
    lineups = excluded.lineups,
    minutes = excluded.minutes,
    jersey_number = excluded.jersey_number,
    rating = excluded.rating,
    captain = excluded.captain,
    sub_in = excluded.sub_in,
    sub_out = excluded.sub_out,
    sub_bench = excluded.sub_bench,
    shots_total = excluded.shots_total,
    shots_on = excluded.shots_on,
    goals_total = excluded.goals_total,
    goals_conceded = excluded.goals_conceded,
    assists = excluded.assists,
    saves = excluded.saves,
    passes_total = excluded.passes_total,
    passes_key = excluded.passes_key,
    passes_accuracy = excluded.passes_accuracy,
    tackles_total = excluded.tackles_total,
    tackles_blocks = excluded.tackles_blocks,
    tackles_interceptions = excluded.tackles_interceptions,
    duels_total = excluded.duels_total,
    duels_won = excluded.duels_won,
    dribbles_attempts = excluded.dribbles_attempts,
    dribbles_success = excluded.dribbles_success,
    dribbles_past = excluded.dribbles_past,
    fouls_drawn = excluded.fouls_drawn,
    fouls_committed = excluded.fouls_committed,
    cards_yellow = excluded.cards_yellow,
    cards_yellowred = excluded.cards_yellowred,
    cards_red = excluded.cards_red,
    penalty_won = excluded.penalty_won,
    penalty_committed = excluded.penalty_committed,
    penalty_scored = excluded.penalty_scored,
    penalty_missed = excluded.penalty_missed,
    penalty_saved = excluded.penalty_saved,
    xg = excluded.xg,
    npxg = excluded.npxg,
    xa = excluded.xa,
    source = excluded.source,
    fetched_at = excluded.fetched_at,
    completeness_ratio = excluded.completeness_ratio,
    missing_fields_json = excluded.missing_fields_json,
    validation_warnings_json = excluded.validation_warnings_json,
    sample_tier = excluded.sample_tier,
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
"""


class SQLiteCacheRepository:
    """Thread-safe and Windows-safe SQLite repository for ScoutLens."""

    @property
    def backend_name(self) -> str:
        """Return canonical backend identifier."""
        return "sqlite"

    def __init__(self, db_path: Path | str) -> None:
        self._lock = threading.RLock()
        self._is_memory = str(db_path) == ":memory:"
        self._memory_conn: sqlite3.Connection | None = None
        if self._is_memory:
            self._db_path = Path(":memory:")
            self._memory_conn = self._create_connection(":memory:")
        else:
            self._db_path = Path(db_path)
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @staticmethod
    def _create_connection(target: str | Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(target), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.create_function("fold_text", 1, _fold_text)
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._is_memory:
                if self._memory_conn is None:
                    self._memory_conn = self._create_connection(":memory:")
                try:
                    yield self._memory_conn
                    self._memory_conn.commit()
                except Exception:
                    self._memory_conn.rollback()
                    raise
            else:
                conn = self._create_connection(self._db_path)
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    # Explicitly close per-operation connection so Windows temp files clean up cleanly.
                    conn.close()

    def close(self) -> None:
        """Close persistent in-memory connection if used."""
        with self._lock:
            if self._memory_conn is not None:
                self._memory_conn.close()
                self._memory_conn = None

    @staticmethod
    def _migrate_raw_snapshots_table(conn: sqlite3.Connection) -> None:
        """Upgrade legacy raw_snapshots constraints idempotently for soccerdata and source grain."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'raw_snapshots'"
        ).fetchone()
        table_sql = row["sql"] or "" if row is not None else ""
        if (
            row is None
            or (
                "'soccerdata'" in table_sql
                and "UNIQUE (endpoint, params_hash, source)" in table_sql
            )
        ):
            return

        # Rebuild raw_snapshots cleanly so existing SQLite caches upgrade without DB drops.
        conn.execute("DROP TABLE IF EXISTS raw_snapshots_migrated")
        conn.execute(
            """
            CREATE TABLE raw_snapshots_migrated (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint TEXT NOT NULL,
                params_hash TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('api-football', 'local-fixture', 'soccerdata')),
                fetched_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                UNIQUE (endpoint, params_hash, source)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO raw_snapshots_migrated (
                id, endpoint, params_hash, params_json, payload_json, source, fetched_at, created_at
            )
            SELECT
                id, endpoint, params_hash, params_json, payload_json, source, fetched_at, created_at
            FROM raw_snapshots
            """
        )
        conn.execute("DROP TABLE raw_snapshots")
        conn.execute("ALTER TABLE raw_snapshots_migrated RENAME TO raw_snapshots")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_raw_snapshots_lookup
                ON raw_snapshots (endpoint, params_hash, source)
            """
        )

    @staticmethod
    def _migrate_player_season_stats_expected_columns(conn: sqlite3.Connection) -> None:
        """Add nullable xG/npxG/xA columns idempotently for existing SQLite databases."""
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(player_season_stats)").fetchall()
        }
        if not cols:
            return
        for column_name in ("xg", "npxg", "xa"):
            if column_name not in cols:
                conn.execute(f"ALTER TABLE player_season_stats ADD COLUMN {column_name} REAL")

    @staticmethod
    def _migrate_player_season_stats_source_unique(conn: sqlite3.Connection) -> None:
        """Upgrade legacy player_season_stats UNIQUE constraint idempotently to include source."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'player_season_stats'"
        ).fetchone()
        table_sql = row["sql"] or "" if row is not None else ""
        if row is None or "UNIQUE (player_id, team_id, league_id, season, source)" in table_sql:
            return

        # Rebuild table in place after expected-column migration so every existing row is preserved.
        cols = [
            str(col_row["name"])
            for col_row in conn.execute("PRAGMA table_info(player_season_stats)").fetchall()
        ]
        col_list = ", ".join(cols)
        conn.execute("DROP TABLE IF EXISTS player_season_stats_migrated")
        conn.execute(
            """
            CREATE TABLE player_season_stats_migrated (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                rating REAL,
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
                passes_accuracy REAL,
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
                xg REAL,
                npxg REAL,
                xa REAL,
                source TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                completeness_ratio REAL NOT NULL,
                missing_fields_json TEXT NOT NULL,
                validation_warnings_json TEXT NOT NULL,
                sample_tier TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                UNIQUE (player_id, team_id, league_id, season, source)
            )
            """
        )
        conn.execute(
            f"INSERT INTO player_season_stats_migrated ({col_list}) "
            f"SELECT {col_list} FROM player_season_stats"
        )
        conn.execute("DROP TABLE player_season_stats")
        conn.execute("ALTER TABLE player_season_stats_migrated RENAME TO player_season_stats")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_player_stats_cohort
                ON player_season_stats (league_id, season, position_group, source)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_player_stats_player
                ON player_season_stats (player_id, league_id, season, source)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_player_stats_source
                ON player_season_stats (league_id, season, source)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_player_stats_name
                ON player_season_stats (player_name COLLATE NOCASE)
            """
        )

    def initialize(self) -> None:
        """Create schema tables and indexes idempotently with WAL hardening on disk DBs."""
        with self._connection() as conn:
            if not self._is_memory:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(SCHEMA_SQL)
            self._migrate_raw_snapshots_table(conn)
            self._migrate_player_season_stats_expected_columns(conn)
            self._migrate_player_season_stats_source_unique(conn)

    def init_db(self) -> None:
        """Alias for initialize()."""
        self.initialize()

    def is_ready(self) -> bool:
        """Return True when all required cache tables exist."""
        placeholders = ", ".join("?" for _ in REQUIRED_TABLES)
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ({placeholders})",
                REQUIRED_TABLES,
            ).fetchall()
            present = {row["name"] for row in rows}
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
                    SELECT id, endpoint, params_hash, params_json, payload_json, source, fetched_at, created_at
                    FROM raw_snapshots
                    WHERE endpoint = ? AND params_hash = ? AND source = ?
                    """,
                    (endpoint, params_hash, source),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT id, endpoint, params_hash, params_json, payload_json, source, fetched_at, created_at
                    FROM raw_snapshots
                    WHERE endpoint = ? AND params_hash = ?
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
                created_at=row["created_at"],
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
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(endpoint, params_hash, source) DO UPDATE SET
                    params_json = excluded.params_json,
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at,
                    created_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                """,
                (endpoint, params_hash, params_json, payload_json, source, fetched_at),
            )

    def upsert_player_season_stats(self, records: list[NormalizedPlayerSeason]) -> int:
        """Upsert normalized player-season records at (player_id, team_id, league_id, season, source) grain."""
        if not records:
            return 0
        rows_to_upsert = [_record_to_row_params(record) for record in records]
        with self._connection() as conn:
            conn.executemany(_UPSERT_PLAYER_SQL, rows_to_upsert)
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
            conn.execute(
                "DELETE FROM player_season_stats WHERE league_id = ? AND season = ? AND source = ?",
                (league_id, season, source),
            )
            conn.executemany(_UPSERT_PLAYER_SQL, rows_to_upsert)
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
        clauses = ["league_id = ?"]
        params: list[Any] = [league_id]

        if season is not None:
            clauses.append("season = ?")
            params.append(season)

        if source is not None:
            clauses.append("source = ?")
            params.append(source)

        if position_group is not None and position_group.strip() and position_group.strip().lower() != "all":
            clauses.append("position_group = ?")
            params.append(_canonicalize_position_group(position_group))

        if search is not None and search.strip():
            folded = _fold_text(search.strip())
            like_pattern = f"%{_escape_like(folded)}%"
            clauses.append(
                "(fold_text(player_name) LIKE ? ESCAPE '\\' "
                "OR fold_text(COALESCE(firstname, '') || ' ' || COALESCE(lastname, '')) LIKE ? ESCAPE '\\')"
            )
            params.extend([like_pattern, like_pattern])

        sql = (
            "SELECT * FROM player_season_stats "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY COALESCE(minutes, -1) DESC, player_name ASC, team_id ASC"
        )
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_normalized_player(row) for row in rows]

    def get_player_records(
        self,
        player_id: int,
        league_id: int = 140,
        season: int | None = None,
        team_id: int | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        """Fetch all cached records for a specific player across seasons/teams and optional source."""
        clauses = ["player_id = ?", "league_id = ?"]
        params: list[Any] = [player_id, league_id]
        if season is not None:
            clauses.append("season = ?")
            params.append(season)
        if team_id is not None:
            clauses.append("team_id = ?")
            params.append(team_id)
        if source is not None:
            clauses.append("source = ?")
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
        clauses = ["league_id = ?", "season = ?", "position_group = ?"]
        params: list[Any] = [league_id, season, position_group]
        if source is not None:
            clauses.append("source = ?")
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
        clauses = ["league_id = ?"]
        params: list[Any] = [league_id]
        if source is not None:
            clauses.append("source = ?")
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
        clauses = ["league_id = ?", "season = ?"]
        params: list[Any] = [league_id, season]
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        with self._connection() as conn:
            row = conn.execute(
                f"SELECT 1 FROM player_season_stats WHERE {' AND '.join(clauses)} LIMIT 1",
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    source = excluded.source,
                    records_fetched = excluded.records_fetched,
                    records_upserted = excluded.records_upserted,
                    warnings_count = excluded.warnings_count,
                    error_message = excluded.error_message,
                    finished_at = excluded.finished_at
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
                WHERE league_id = ? AND season = ?
                ORDER BY started_at DESC, id DESC
                LIMIT 1
                """,
                (league_id, season),
            ).fetchone()
            return dict(row) if row is not None else None


# Preserve legacy symbol name for existing callers and tests.
CacheRepository = SQLiteCacheRepository
