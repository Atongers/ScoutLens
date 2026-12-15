# ScoutLens E2E Test Suite (`tests/e2e/`)

Opaque-box, requirement-driven end-to-end verification suite for **ScoutLens** (`v0.1.0`–`v0.4.1`, Phases 0–5).

## Design Principles

- **Strictly Opaque-Box**: Tests interact only through public interfaces: filesystem layout/templates, FastAPI HTTP routes (`/api/...`, `/openapi.json`), PNG binary payloads, `uvicorn` TCP HTTP, and frontend CLI checks (`npx tsc --noEmit`, `npm run build`). Internal backend modules (`app.analytics.*`, `app.validation.*`, `app.storage.*`, `app.ingestion.*`, `app.viz.*`) are never imported.
- **Dynamic Fixture Discovery**: Players, seasons (`2025` Previous / `2026` Current), teams, and edge-case cohorts (`0`-min, `<450`, `450-899`, `>=900`, `Goalkeeper`, multi-team transfers, `0` vs `null`) are discovered dynamically via `/api/competitions`, `/api/seasons`, and `/api/players/search`.
- **Hermetic Offline Isolation**:
  - Never reads, logs, or exposes root `.env`.
  - Uses per-test `tmp_path` SQLite DBs (`SCOUTLENS_DB_PATH` / `DB_PATH`).
  - Forces offline fixture mode (`SCOUTLENS_DATA_MODE=fixture`, `DATA_MODE=fixture`), dummy API keys, and `MPLBACKEND=Agg`.
  - Installs an in-process socket guard blocking outbound non-localhost connections (`127.0.0.1`, `localhost`, `::1` allowed).

## Suite Structure

| File | Tier | Scope | Tests |
|---|---|---|---:|
| `test_tier1_repo.py` | Tier 1 & 2 | OSS docs, `.github/` templates, `.gitignore`, `.env.example`, `.agents/` rules & `gh`-CLI skills | 21 |
| `test_tier1_api_and_viz.py` | Tier 1 | Health/config, competitions/seasons, search, profile/per-90/percentiles, reliability, 4 `mplsoccer` PNG charts, frontend contracts & build | 39 |
| `test_tier2_boundaries.py` | Tier 2 | `0`-min, `<450`, `450-899`, `0` vs `null`, multi-team grain, `<4` vs `>=4` search, 404/422 errors, cache hit, graceful PNG fallbacks, frontend boundaries | 38 |
| `test_tier3_combinations.py` | Tier 3 | Pairwise cross-feature combos (season switch, cache miss->hit, concurrent chart rendering, OpenAPI <-> TS alignment) | 12 |
| `test_tier4_scenarios.py` | Tier 4 | Real-world scouting workflows + live `uvicorn` TCP HTTP smoke + frontend `tsc --noEmit` & `npm run build` | 6 |
| `test_v020_hidden_gem.py` | Phase 3 | Rule-based Hidden Gem Score v0.1, `0`-min unavailability, and cross-season development trend | 3 |
| `test_v030_similarity_clustering.py` | Phase 4 | Cosine/KNN player similarity, K-Means archetype clustering, and small/0-min fallbacks | 2 |
| `test_v040_reliability.py` | Phase 5 | `/api/health` observability, `X-Request-ID`, security headers, `429` rate limit, stale-cache fallback, and docs/link validation | 5 |
| `test_v041_soccerdata.py` | v0.4.1 | Optional `soccerdata` cache TTL, Cloudflare stale-cache fallback & PNG charts, CLI fixture sync roundtrip, and docs/link validation | 3 |
| **Total** | **Tiers 1–4 + v0.2–v0.4.1** | **All Platform Capabilities** | **129** |

## Running Tests

### 1. Full Strict E2E Suite (default — requires M1–M4 complete)
```powershell
backend\.venv\Scripts\python.exe -m pytest tests/e2e -v
```
*(Or using global Python once dependencies are installed: `python -m pytest tests/e2e -v`)*

By default, if `backend/app/main.py`, required Python packages (`fastapi`, `pandas`, `numpy`, `mplsoccer`, `httpx`), or `frontend/package.json` / `frontend/node_modules` are missing, affected tests **fail with a readiness diagnostic** (never silently skipped).

### 2. Repo & `.agents/` Governance Checks Only (M1)
```powershell
python -m pytest tests/e2e -m repo -v
```

### 3. Progressive Parallel Runs (Optional `--allow-unbuilt`)
During parallel M2–M4 development, pass `--allow-unbuilt` to skip unbuilt backend/frontend layers while still running all `repo`/`agents` assertions:
```powershell
python -m pytest tests/e2e --allow-unbuilt -v
```

### 4. Marker Filtering
Available markers: `tier1`, `tier2`, `tier3`, `tier4`, `repo`, `agents`, `api`, `analytics`, `viz`, `frontend`, `smoke`, `offline`.
```powershell
python -m pytest tests/e2e -m "api and offline" -v
python -m pytest tests/e2e -m "viz" -v
python -m pytest tests/e2e -m "tier4" -v
```
