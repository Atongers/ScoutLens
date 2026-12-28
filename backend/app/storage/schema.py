"""SQLite DDL definitions for ScoutLens cache and audit tables."""

from __future__ import annotations

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS raw_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    payload_json TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('api-football', 'local-fixture', 'soccerdata')),
    fetched_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (endpoint, params_hash, source)
);

CREATE INDEX IF NOT EXISTS idx_raw_snapshots_lookup
    ON raw_snapshots (endpoint, params_hash, source);

CREATE TABLE IF NOT EXISTS player_season_stats (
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
);

CREATE INDEX IF NOT EXISTS idx_player_stats_cohort
    ON player_season_stats (league_id, season, position_group, source);

CREATE INDEX IF NOT EXISTS idx_player_stats_player
    ON player_season_stats (player_id, league_id, season, source);

CREATE INDEX IF NOT EXISTS idx_player_stats_source
    ON player_season_stats (league_id, season, source);

CREATE INDEX IF NOT EXISTS idx_player_stats_name
    ON player_season_stats (player_name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
);

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_scope
    ON ingestion_runs (league_id, season, started_at DESC);
"""

REQUIRED_TABLES = ("raw_snapshots", "player_season_stats", "ingestion_runs")
