# ScoutLens Deployment & Operations Guide

This guide covers containerized deployment with Docker Compose, optional PostgreSQL storage, environment tuning (rate limiting, retries, cache TTL, structured logging), reverse-proxy & CORS configuration, secret hygiene, and low-cost hosting options.

---

## 1. Prerequisites

- **Docker Engine** & **Docker Compose v2** (`docker compose version`) for containerized deployment.
- **Optional (Live Mode)**: An [API-Football v3](https://www.api-football.com/) key stored strictly in a local `.env` file or platform secret manager (never committed to Git).

---

## 2. Quick Start with Docker Compose

### Option A: Offline `fixture` Mode (Default — Zero API Quota)

`docker-compose.yml` defaults to `SCOUTLENS_DATA_MODE=fixture` and persists SQLite data in the `scoutlens_sqlite_data` named volume mounted at `/app/backend/data`:

```powershell
# Copy the sample environment file and start both services
Copy-Item .env.example .env
docker compose up --build -d

# Inspect container status and backend healthcheck
docker compose ps
```

Verify the stack:

- **Frontend UI (Nginx)**: `http://localhost:8080`
- **Backend API & Observability Health**: `http://localhost:8000/api/health`
- **Interactive OpenAPI Docs**: `http://localhost:8000/docs`

Stop containers while keeping cached data volumes:

```powershell
docker compose down
```

### Option B: `auto` or `live` Mode with API-Football

1. Set your real key and desired data mode in `.env` (never commit `.env`):

```dotenv
API_KEY=your_api_football_key_here
SCOUTLENS_DATA_MODE=auto
```

2. Restart the backend so updated environment variables take effect:

```powershell
docker compose up --build -d
```

- **`auto` mode**: Serves cached SQLite snapshots first; refreshes from API-Football when snapshots expire and falls back to stale cache (or curated local fixtures if uncached) during upstream rate-limit/network outages.
- **`live` mode**: Queries `https://v3.football.api-sports.io` (`x-apisports-key`) directly and caches payloads locally. Free-tier plans enforce daily request quotas and season access restrictions.

### Option C: Optional `soccerdata` Mode (FBref / Understat — No API Key)

Install the optional extra locally (`pip install -e ".[soccerdata]"` in `backend/`), or pass the build extra in Docker Compose via `SCOUTLENS_DOCKER_EXTRAS=soccerdata` in `.env` (or `postgres,soccerdata` when combining with PostgreSQL), and configure:

```dotenv
SCOUTLENS_DOCKER_EXTRAS=soccerdata
SCOUTLENS_DATA_MODE=soccerdata
SCOUTLENS_SOCCERDATA_LEAGUE=ESP-La Liga
SCOUTLENS_SOCCERDATA_CACHE_DIR=backend/data/soccerdata
SCOUTLENS_SOCCERDATA_NO_STORE=false
SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT=true
```

- **Lazy Demand-Driven Loading**: Startup skips background scraping so boots stay fast; first-time queries fetch full-league FBref tables (`2526` / `2627`), supplement missing `None` fields with Understat, and serve subsequent searches and profiles directly from SQLite/PostgreSQL cache.
- **Cloudflare & Rate-Limit Caveats**: Upstream sites (`FBref`) frequently enforce **Cloudflare** challenges and request throttling (`HTTP 403` / `429`). Once a season snapshot is cached, `IngestionService` serves expired snapshots cleanly via stale-cache fallback (`reliability.is_stale = true`) if upstream refreshes are blocked. Keep `SCOUTLENS_SOCCERDATA_NO_STORE=false` and avoid aggressive forced refreshes. See [Data Sources & Dictionary](data-source.md) for source comparison and CLI sync usage.

---

## 3. Storage Backends: SQLite (Default) vs. Optional PostgreSQL

ScoutLens uses `CacheRepositoryProtocol` (`backend/app/storage/protocol.py`) and selects the repository implementation automatically in `backend/app/storage/factory.py`:

| Mode | Condition | Backend | Best For |
| :--- | :--- | :--- | :--- |
| **Default** | `DATABASE_URL` unset | `SQLiteCacheRepository` (`WAL` mode + `busy_timeout=5000`) | Local development, single-container Compose, low-cost VPS/Fly/Render |
| **PostgreSQL** | `DATABASE_URL=postgresql://...` set | `PostgresCacheRepository` (`psycopg[binary]>=3.2.0`) | Managed cloud DBs, multi-service deployments, external SQL backups |

### Running the Optional PostgreSQL Profile

1. Ensure the backend runtime environment includes the PostgreSQL driver extra (`pip install -e ".[postgres]"` for non-Docker runs, or set `SCOUTLENS_DOCKER_EXTRAS=postgres` — or `postgres,soccerdata` — in `.env` before building with Docker Compose).
2. Configure strong non-default credentials and `DATABASE_URL` in `.env`:

```dotenv
POSTGRES_DB=scoutlens
POSTGRES_USER=scoutlens
POSTGRES_PASSWORD=replace_with_strong_password
DATABASE_URL=postgresql://scoutlens:replace_with_strong_password@postgres:5432/scoutlens
```

3. Start the optional `postgres` service profile alongside `backend` and `frontend`:

```powershell
docker compose --profile postgres up --build -d
```

4. Confirm the active storage backend via `/api/health`:

```json
"observability": {
  "storage_backend": "postgresql"
}
```

> **Note**: Both backends isolate cached snapshots and stats by `source` (`UNIQUE (player_id, team_id, league_id, season, source)` / `UNIQUE (endpoint, params_hash, source)`) and preserve SQL `NULL` vs `0`.

---

## 4. Environment Configuration & Tuning Reference

See [`.env.example`](../.env.example) for default values.

### Rate Limiting & Security Headers

Implemented as pure-ASGI middleware (`backend/app/middleware/`) without buffering streaming PNG responses:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SCOUTLENS_RATE_LIMIT_ENABLED` | `true` | Enable/disable per-IP sliding-window rate limiter (`false` disables enforcement) |
| `SCOUTLENS_RATE_LIMIT_PER_MINUTE` | `120` | Maximum requests allowed per client IP per window |
| `SCOUTLENS_RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window duration in seconds |

Blocked requests return HTTP `429` with `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers. Every HTTP response also carries:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `X-Request-ID` (propagated if valid `[A-Za-z0-9._-]{1,128}`, otherwise generated UUIDv4)

### Upstream Retry, Backoff & Cache TTL

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SCOUTLENS_API_MAX_RETRIES` | `3` | Retry budget for transient HTTP `429` / `5xx` and transport errors (`0` disables retries; daily quota fails fast) |
| `SCOUTLENS_API_RETRY_BASE_DELAY_SECONDS` | `0.5` | Initial exponential backoff base delay in seconds |
| `SCOUTLENS_API_RETRY_MAX_DELAY_SECONDS` | `8.0` | Upper cap on backoff delay (honors `Retry-After` when bounded) |
| `SCOUTLENS_API_MAX_PAGES` | `20` | Maximum `/players` pagination pages fetched per query |
| `SCOUTLENS_API_PAGE_DELAY_SECONDS` | `0.0` | Optional delay between paginated requests (recommend `6.5` for Free-tier `10 req/min`) |
| `SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS` | `86400` | Freshness window (`24h`) for the active/latest default season |
| `SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS` | `2592000` | Freshness window (`30d`) for completed historical seasons |
| `SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS` | `300` | Cooldown before `auto` mode retries live API-Football after falling back to local fixtures (`0` disables) |

When live refresh fails with a rate-limit or transport error and an expired cached snapshot already exists, `IngestionService` automatically serves the stale cache (`reliability.is_stale = true`) and logs a warning instead of failing the request.

### Optional `[soccerdata]` Ingestion & Fixture Sync CLI

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SCOUTLENS_SOCCERDATA_LEAGUE` | `ESP-La Liga` | Target `soccerdata` competition identifier |
| `SCOUTLENS_SOCCERDATA_CACHE_DIR` | `backend/data/soccerdata` | Local on-disk cache path for `[soccerdata]` downloads (gitignored under `backend/data/`) |
| `SCOUTLENS_SOCCERDATA_NO_STORE` | `false` | Disable `[soccerdata]` local file cache when set to `true` (leave `false` for politeness) |
| `SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT` | `true` | Enable Understat `None`-field supplement and automatic fallback when FBref fails |

For air-gapped environments or curated fixture refreshes, run the opt-in CLI utility (`backend/app/ingestion/sync_fixtures.py`):

```powershell
cd backend
python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026 --dry-run
python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026 --output data/synced_fixtures
```

Outputs are blocked automatically if schema validation, `(player_id, team_id, league_id, season)` grain uniqueness, `0` vs `None`, or consistency checks fail.

### Structured Logging & Health Observability

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SCOUTLENS_LOG_LEVEL` | `INFO` | Application logger level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `SCOUTLENS_LOG_FORMAT` | `json` | Single-line `json` (machine-parseable) or `text` log formatting |

Every log record runs through `SecretRedactingFilter` (`backend/app/observability/logging.py`), masking raw `API_KEY`, `API_FOOTBALL_KEY`, `DATABASE_URL` passwords, `x-apisports-key` headers, and 32+ character hex tokens with `***` across messages and tracebacks.

`GET /api/health` returns non-sensitive operational observability alongside legacy readiness fields:

```json
{
  "status": "ok",
  "mode": "fixture",
  "cache_ready": true,
  "version": "0.4.2",
  "observability": {
    "storage_backend": "sqlite",
    "cache_hits": 4,
    "cache_misses": 2,
    "stale_hits": 0,
    "latest_ingestion_at": "2026-12-08T10:00:00Z",
    "seasons_freshness": {
      "2025": "2026-12-08T10:00:00Z",
      "2026": "2026-12-08T10:00:00Z"
    }
  }
}
```

---

## 5. Reverse Proxy, Nginx, & CORS Configuration

1. **Frontend Proxy (`frontend/nginx.conf`)**:
   - Static React assets are served by Nginx (`try_files $uri $uri/ /index.html`).
   - `/api/` requests proxy upstream to `http://backend:8000` with `proxy_buffering off` and `proxy_read_timeout 120s` so server-rendered `mplsoccer` PNG charts stream cleanly and cold `soccerdata` scrapes do not time out at `60s`.
2. **TLS & Public Exposure**:
   - Terminate HTTPS at a reverse proxy (Caddy, Nginx, Cloudflare Tunnel, or platform ingress) in front of the Nginx `frontend` container on port `80` (mapped to `${FRONTEND_PORT:-8080}`).
   - In production, keep port `8000` private inside the Docker network unless external API consumers require direct backend access.
3. **CORS Origins**:
   - `Settings.cors_origins` in [`backend/app/config.py`](../backend/app/config.py) allows local Vite/preview origins (`:5173`, `:4173`, `:3000`). When hosting the frontend and API on separate public domains instead of the built-in `/api/` Nginx proxy, configure explicit HTTPS origins in `cors_origins` rather than wildcards with credentials.
4. **Client IP Behind Proxies**:
   - `RateLimitMiddleware` currently keys on the direct ASGI connection IP (`scope["client"]`). When deployed behind an external proxy or load balancer, ensure edge rate limiting is also enabled at the proxy layer so shared container proxy traffic does not exhaust a single window.

---

## 6. Secret Hygiene & Container Hardening

- **Non-Root Runtime**: `backend/Dockerfile` runs Uvicorn as non-root user `appuser` with writable `/app/backend/data` and `/tmp/matplotlib` directories.
- **No Tracked Secrets or DB Files**: `.gitignore` and `.dockerignore` exclude `.env`, `.env.*`, `*.db`, `*.sqlite*`, and local virtual environments.
- **Production Secrets**: Inject `API_KEY` and `DATABASE_URL` via your host's secret store (Fly secrets, Render environment groups, or protected host `.env` outside version control) — never bake credentials into Docker images.
- **Docker Path & Binding Note**: `docker-compose.yml` explicitly mounts both SQLite (`SCOUTLENS_DB_PATH=/app/backend/data/scoutlens.db`) and `soccerdata` caches (`SCOUTLENS_SOCCERDATA_CACHE_DIR=/app/backend/data/soccerdata`) inside the non-root `scoutlens_sqlite_data` volume, and binds the optional `postgres` port strictly to `127.0.0.1` by default.

---

## 7. Low-Cost Deployment Targets

| Target | Suggested Setup | Persistence & Notes |
| :--- | :--- | :--- |
| **Render** | Deploy `backend/Dockerfile` as a Web Service (`PORT=8000`) and `frontend` static build or `frontend/Dockerfile` | Attach a Persistent Disk at `/app/backend/data` for SQLite WAL, or connect managed PostgreSQL via `DATABASE_URL` |
| **Fly.io** | Single or dual Fly Apps from `backend/Dockerfile` & `frontend/Dockerfile` | Create a Fly Volume mounted at `/app/backend/data` for SQLite persistence; store `API_KEY` with `fly secrets set` |
| **Single VPS (Ubuntu + Docker)** | Clone repo on VPS, configure `.env` with `chmod 600 .env`, run `docker compose up -d` behind Caddy/Nginx TLS | Simplest full-stack setup; SQLite `scoutlens_sqlite_data` volume persists across container upgrades |
