# ScoutLens System Architecture

This document describes the monorepo architecture, end-to-end data flow, ASGI middleware & observability pipeline, storage abstraction (SQLite WAL & optional PostgreSQL), and headless `mplsoccer` rendering safeguards in ScoutLens.

---

## 1. End-to-End Data Flow

```mermaid
flowchart LR
    UI["React + TypeScript UI (Vite :5173 / Nginx :8080)"] -->|"HTTP GET /api/*"| MW["ASGI Middleware (RequestTracing -> CORS -> SecurityHeaders -> RateLimit)"]
    MW --> API["FastAPI Routes (backend/app/api/routes.py)"]
    API --> SVC["ScoutService (services/scout_service.py)"]
    SVC --> OBS["Observability & Secret-Redacting Logs (observability/)"]
    SVC --> CACHE["CacheRepositoryProtocol (SQLite WAL / Postgres via factory.py)"]
    SVC --> ING["IngestionService (retry/TTL/stale fallback)"]
    ING -->|"fixture / fallback"| FIX["LocalFixtureProvider (backend/fixtures/)"]
    ING -->|"live / auto"| LIVE["ApiFootballClient (v3.football.api-sports.io)"]
    ING --> VAL["Validation & Normalizer (validation/)"]
    VAL --> CACHE
    CACHE --> ANA["Clean-Room Analytics & Hidden Gem (analytics/)"]
    CACHE --> ML["Cosine Similarity & K-Means Archetypes (ml/)"]
    ANA --> VIZ["Headless mplsoccer Charts (viz/charts.py)"]
    ANA --> API
    ML --> API
    VIZ -->|"image/png"| API
```

### Cache-First & Resilient Request Lifecycle
1. On startup (`backend/app/main.py` lifespan), `configure_logging()` sets up secret-redacting structured logging (`json` or `text`), `create_cache_repository()` instantiates either `SQLiteCacheRepository` (WAL mode) or `PostgresCacheRepository`, `initialize()` creates schema tables/indexes idempotently, and `ScoutService.warm_default_seasons()` pre-loads La Liga `2025` and `2026` fixtures in offline/keyless modes.
2. Incoming HTTP traffic passes through the pure-ASGI middleware chain: `RequestTracingMiddleware` assigns/propagates `X-Request-ID` and logs latency (`app.http`), `CORSMiddleware` handles preflight `OPTIONS`, `SecurityHeadersMiddleware` injects hardening headers (`nosniff`, `DENY`, `strict-origin-when-cross-origin`), and `RateLimitMiddleware` enforces sliding-window IP limits without buffering responses or blocking preflight.
3. Search and profile lookups check cached snapshots and materialized player-season stats first. Repeated hits serve from cache (`is_cached: true`, `source: "sqlite-cache"`) and increment in-process observability hit counters exposed on `GET /api/health`.
4. In `live`/`auto` mode, `IngestionService` evaluates differentiated season cache TTL (`86400s` active season, `2592000s` completed seasons). When a cached snapshot expires, `ApiFootballClient` attempts a bounded retry/backoff refresh (`429` / `5xx` / transport errors). If upstream refresh fails with rate-limit or transport errors and a prior snapshot exists, `IngestionService` serves stale cache (`is_stale: true`, `stale_cache_fallback:<ErrorType>`) rather than failing the request.
5. `ScoutService` loads the player's `(league_id, season, position_group)` cohort, computes per-90 & mid-rank percentiles (`analytics/`), Hidden Gem Score v0.1 (`analytics/hidden_gem.py`), optional Cosine/KNN similarity & K-Means archetypes (`ml/`), `ReliabilityMetadata`, and returns typed JSON or rendered PNG bytes.

---

## 2. Backend Module Boundaries (`backend/app/`)

| Layer | Module(s) | Responsibility |
| :--- | :--- | :--- |
| **Entrypoint & Version** | `main.py`, `version.py` | FastAPI `create_app()` factory, dynamic version lookup from `pyproject.toml`, lifespan setup/teardown, and middleware ordering |
| **Configuration** | `config.py` | Pydantic `Settings` with `SecretStr` redaction (`API_KEY`, `DATABASE_URL`), retry/TTL knobs, rate-limit settings, and logging config |
| **Middleware** | `middleware/` (`request_tracing.py`, `security_headers.py`, `rate_limit.py`) | Pure-ASGI `X-Request-ID` tracing, baseline HTTP security headers, and per-IP sliding-window `429` rate limiting |
| **Observability** | `observability/` (`context.py`, `logging.py`) | Request ID `ContextVar`, `SecretRedactingFilter`, and single-line JSON/text log formatters |
| **Contracts** | `schemas/` (`player.py`, `api.py`, `provider.py`) | Pydantic v2 models for player records, reliability metadata, Hidden Gem, ML similarity/clustering, and `/api/health` observability |
| **Ingestion** | `ingestion/` (`base.py`, `api_football.py`, `local_fixture.py`, `service.py`, `exceptions.py`) | `FootballDataProvider` protocol, bounded retry/backoff API-Football v3 client, local fixture reader, TTL & stale-cache fallback coordinator, and cache hit/miss metrics |
| **Storage** | `storage/` (`protocol.py`, `factory.py`, `schema.py`, `repository.py`, `postgres.py`) | Backend-agnostic `CacheRepositoryProtocol`, factory selector, SQLite WAL repository, and optional PostgreSQL adapter (`psycopg[binary]`) |
| **Validation** | `validation/` (`normalizer.py`, `rules.py`, `pipeline.py`) | Type-safe parsing (`0` vs `None`), API-Football quirk normalization, consistency checks, grain deduplication, and `ReliabilityMetadata` assembly |
| **Analytics & Scoring** | `analytics/` (`metrics.py`, `per90.py`, `percentiles.py`, `hidden_gem.py`) | Role metric catalog, pure Python/Pandas per-90 engine, NumPy mid-rank percentiles, and rule-based Hidden Gem Score v0.1 + sensitivity checks |
| **ML Engine** | `ml/` (`features.py`, `similarity.py`, `clustering.py`) | Cohort feature scaling (`StandardScaler` / `RobustScaler`), Cosine/KNN similarity matching, and K-Means archetype clustering + validation |
| **Visualization** | `viz/charts.py` | Headless `mplsoccer` PNG chart generators (`pizza`, `radar`, `trend`, `bars`) |
| **Services** | `services/scout_service.py` | Coordinates cache, ingestion, analytics, ML endpoints, `/api/health` observability, multi-season trends, and chart rendering |
| **REST API** | `api/routes.py` | FastAPI endpoints under `/api/*` and domain/provider exception-to-HTTP error translation |

---

## 3. Storage Architecture (`backend/app/storage/`)

`CacheRepositoryProtocol` defines a uniform persistence contract implemented by both `SQLiteCacheRepository` (aliased as `CacheRepository`, default) and optional `PostgresCacheRepository`:

- **SQLite Hardening (`repository.py`)**: On disk databases enable `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, `PRAGMA busy_timeout = 5000`, and `PRAGMA foreign_keys = ON`.
- **Optional PostgreSQL (`postgres.py`, `factory.py`)**: Selected automatically when `DATABASE_URL` is configured (requires installing `.[postgres]`, `psycopg[binary]>=3.2.0`), preserving identical schema constraints and `NULL` vs `0` semantics.

### Core Cache Tables (`schema.py`)

| Table | Unique Key / Constraint | Indexes | Purpose |
| :--- | :--- | :--- | :--- |
| `raw_snapshots` | `UNIQUE (endpoint, params_hash)` | `idx_raw_snapshots_lookup (endpoint, params_hash)` | Stores raw provider JSON payloads with `source` and `fetched_at` so transformations replay deterministically and stale-cache fallback remains possible |
| `player_season_stats` | `UNIQUE (player_id, team_id, league_id, season)` | `idx_player_stats_cohort (league_id, season, position_group)` / `idx_player_stats_player (player_id, league_id, season)` / `idx_player_stats_name (player_name COLLATE NOCASE)` | Stores normalized bio, 34 tracked stats (preserving SQL `NULL` vs `0`), completeness ratio, missing fields, warnings, and `sample_tier` |
| `ingestion_runs` | `run_id UNIQUE` | `idx_ingestion_runs_scope (league_id, season, started_at DESC)` | Audit trail of ingestion executions (`started`, `success`, `partial`, `fallback`, `failed`), counts, timestamps, and redacted error messages |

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

A single-page React 19 + TypeScript 5.7 + Vite 6 application strictly typed to backend contracts (served via Vite dev server on `:5173` or containerized Nginx reverse proxy on `:8080` in `frontend/Dockerfile` + `frontend/nginx.conf`):

- `api/client.ts` — Typed fetch wrappers for `/api/health`, `/api/competitions`, `/api/seasons`, `/api/players/search`, `/api/players/{id}`, `/api/players/{id}/hidden-gem`, `/api/players/{id}/similar`, `/api/players/{id}/cluster`, and chart URL resolution.
- `types/scoutlens.ts` — TypeScript interfaces mirroring Pydantic v2 schemas (`HealthResponse`, `HealthObservability`, `PlayerProfileResponse`, `HiddenGemAssessment`, `SimilarPlayersResponse`, `PlayerClusterResponse`, `MetricBreakdown`, `ReliabilityMetadata`, `ChartDescriptor`).
- `utils/format.ts` — Strict `0` vs `null` (`—`) formatters, human-readable stat field labels, and sample-tier styling helpers.
- `components/` — Modular UI views (`HeaderBar`, `SearchControls`, `SearchResultsList`, `PlayerBioHeader`, `ReliabilityPanel`, `HiddenGemPanel`, `SimilarPlayersPanel`, `StatsBreakdownTable`, `ChartGallery`).
