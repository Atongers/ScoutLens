# ScoutLens System Architecture

This document describes the monorepo architecture, end-to-end data flow, SQLite storage schema, and headless `mplsoccer` rendering safeguards in ScoutLens.

---

## 1. End-to-End Data Flow

```mermaid
flowchart LR
    UI["React + TypeScript UI (Vite :5173)"] -->|"HTTP GET /api/*"| API["FastAPI Routes (backend/app/api/routes.py)"]
    API --> SVC["ScoutService (services/scout_service.py)"]
    SVC --> CACHE["SQLite CacheRepository (storage/repository.py)"]
    SVC --> ING["IngestionService (ingestion/service.py)"]
    ING -->|"fixture / fallback"| FIX["LocalFixtureProvider (backend/fixtures/)"]
    ING -->|"live / auto"| LIVE["ApiFootballClient (v3.football.api-sports.io)"]
    ING --> VAL["Validation & Normalizer (validation/)"]
    VAL --> CACHE
    CACHE --> ANA["Clean-Room Analytics (Pandas + NumPy)"]
    ANA --> VIZ["Headless mplsoccer Charts (viz/charts.py)"]
    ANA --> API
    VIZ -->|"image/png"| API
```

### Cache-First Request Lifecycle
1. On startup (`backend/app/main.py` lifespan), `CacheRepository.initialize()` ensures all SQLite tables and indexes exist. In offline `fixture` or keyless `auto` mode, `ScoutService.warm_default_seasons()` pre-loads La Liga `2025` and `2026` fixtures into SQLite.
2. Incoming search or profile requests check `raw_snapshots` and `player_season_stats` first. Repeated lookups serve directly from SQLite (`is_cached: true`, `source: "sqlite-cache"`) without calling API-Football again.
3. On a cache miss, `IngestionService` fetches raw JSON, stores the immutable snapshot in `raw_snapshots`, runs `validate_and_normalize_response()`, upserts normalized rows into `player_season_stats`, and logs an audit entry in `ingestion_runs`.
4. `ScoutService` loads the player's `(league_id, season, position_group)` peer cohort from SQLite, computes per-90 & mid-rank percentiles via `analyze_player_against_cohort()`, builds `ReliabilityMetadata`, and returns typed JSON or rendered PNG bytes.

---

## 2. Backend Module Boundaries (`backend/app/`)

| Layer | Module(s) | Responsibility |
| :--- | :--- | :--- |
| **Entrypoint** | `main.py` | FastAPI `create_app()` factory, lifespan resource setup/teardown, and CORS configuration (`:5173`, `:3000`, `:4173`) |
| **Configuration** | `config.py` | Pydantic `Settings` for `SCOUTLENS_DATA_MODE`, `API_KEY` (SecretStr), `DB_PATH`, default competition/seasons, and sample-tier thresholds |
| **Contracts** | `schemas/` (`player.py`, `api.py`, `provider.py`) | Pydantic v2 models for normalized player records, reliability metadata, and REST request/response payloads |
| **Ingestion** | `ingestion/` (`base.py`, `api_football.py`, `local_fixture.py`, `service.py`, `exceptions.py`) | `FootballDataProvider` protocol, HTTPX API-Football v3 client, local fixture reader, cache-first orchestration, and secret redaction |
| **Storage** | `storage/` (`schema.py`, `repository.py`) | Thread-safe SQLite `CacheRepository` with parameterized queries, deterministic `params_hash`, and cohort/search queries |
| **Validation** | `validation/` (`normalizer.py`, `rules.py`, `pipeline.py`) | Type-safe parsing (`0` vs `None`), API-Football quirk normalization, consistency checks, grain deduplication, and `ReliabilityMetadata` assembly |
| **Analytics** | `analytics/` (`metrics.py`, `per90.py`, `percentiles.py`) | Role metric catalog, pure Python/Pandas per-90 computation, and NumPy mid-rank percentile engine |
| **Visualization** | `viz/charts.py` | Headless `mplsoccer` PNG chart generators (`pizza`, `radar`, `trend`, `bars`) |
| **Services** | `services/scout_service.py` | Coordinates cache, ingestion, analytics, multi-season trend assembly, and chart rendering |
| **REST API** | `api/routes.py` | FastAPI endpoints under `/api/*` and domain/provider exception-to-HTTP error translation |

---

## 3. SQLite Storage Schema (`backend/app/storage/schema.py`)

ScoutLens persists three tables in a local SQLite database (default `backend/data/scoutlens.db`):

| Table | Unique Key / Constraint | Indexes | Purpose |
| :--- | :--- | :--- | :--- |
| `raw_snapshots` | `UNIQUE (endpoint, params_hash)` | `idx_raw_snapshots_lookup (endpoint, params_hash)` | Stores raw provider JSON payloads with `source` and `fetched_at` so transformations can be replayed without re-fetching |
| `player_season_stats` | `UNIQUE (player_id, team_id, league_id, season)` | `idx_player_stats_cohort (league_id, season, position_group)` / `idx_player_stats_player (player_id, league_id, season)` / `idx_player_stats_name (player_name COLLATE NOCASE)` | Stores normalized bio, 34 tracked stats (preserving SQL `NULL` vs `0`), completeness ratio, missing fields, warnings, and `sample_tier` |
| `ingestion_runs` | `run_id UNIQUE` | `idx_ingestion_runs_scope (league_id, season, started_at DESC)` | Audit trail of ingestion executions (`started`, `success`, `partial`, `fallback`, `failed`), counts, and redacted error messages |

---

## 4. Headless `mplsoccer` Rendering Architecture (`backend/app/viz/charts.py`)

Chart generation runs server-side inside FastAPI and returns `image/png` bytes (`Cache-Control: no-store`). Because Matplotlib is not thread-safe and servers run headless, every chart generator enforces:

1. **Non-Interactive Backend**: `matplotlib.use("Agg")` is forced before importing `matplotlib.pyplot`.
2. **Thread Safety**: All rendering paths acquire a module-level `threading.Lock()` (`_RENDER_LOCK`).
3. **Zero Memory Leaks**: Figures serialize into an in-memory `io.BytesIO()` buffer (`dpi=150`) and always execute `plt.close(fig)` inside a `finally` block.
4. **Offline Fonts Only**: Uses bundled `DejaVu Sans` (`plt.rcParams["font.family"] = "DejaVu Sans"`) — never fetches remote fonts via `FontManager` URLs.
5. **Edge-Case & Fallback Guards**:
   - **Zero-variance Radar guard**: If `high - low < 1e-6` for a metric in `mplsoccer.Radar`, `high` is nudged by `+0.1` to prevent division-by-zero errors.
   - **0-minute / sparse fallback**: Renders a dark-themed informational PNG card explaining why per-90/percentile distributions are unavailable.
   - **Single-season trend fallback**: When a player has fewer than 2 active seasons, `trend` renders a clean single-season percentile bar snapshot instead of failing.

---

## 5. Frontend Architecture (`frontend/src/`)

A single-page React 19 + TypeScript 5.7 + Vite 6 application strictly typed to backend contracts:

- `api/client.ts` — Typed fetch wrappers for `/api/health`, `/api/competitions`, `/api/seasons`, `/api/players/search`, `/api/players/{id}`, and chart URL resolution.
- `types/scoutlens.ts` — TypeScript interfaces mirroring Pydantic v2 schemas (`PlayerProfileResponse`, `MetricBreakdown`, `ReliabilityMetadata`, `ChartDescriptor`).
- `utils/format.ts` — Strict `0` vs `null` (`—`) formatters, human-readable stat field labels, and sample-tier styling helpers.
- `components/` — Modular UI views (`HeaderBar`, `SearchControls`, `SearchResultsList`, `PlayerBioHeader`, `ReliabilityPanel`, `StatsBreakdownTable`, `ChartGallery`).
