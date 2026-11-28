---
name: scoutlens-dev
description: Run, test, and verify the ScoutLens backend (FastAPI, offline pytest, SQLite cache, mplsoccer) and frontend (React, TypeScript, Vite) safely without exposing secrets or burning live API quota.
---

# ScoutLens Development & Verification Workflow

## 1. Data Modes & Environment Hygiene
- Supported `SCOUTLENS_DATA_MODE` values (documented in `.env.example`):
  - `fixture`: Reads local sample JSON fixtures from `backend/fixtures/` (`league_id=140`, La Liga seasons `2025` & `2026`). Zero network calls or API quota consumed.
  - `auto`: Uses SQLite cache / local fixtures, falling back to API-Football v3 when `API_KEY` is configured.
  - `live`: Queries `https://v3.football.api-sports.io` using `x-apisports-key`. Subject to API-Football Free-plan season and daily rate limits.
- **NEVER** read, echo, print, or log `.env` contents or `API_KEY` values. Inspect `.env.example` when checking variable names.

## 2. Backend Development & Offline `pytest` (`backend/`)
1. Activate the backend environment and verify offline tests:
   ```powershell
   cd backend
   .venv\Scripts\Activate.ps1        # POSIX: source .venv/bin/activate
   pytest
   ```
   All `pytest` tests must run offline in `fixture` mode using isolated temporary or in-memory SQLite databases.
2. Start the FastAPI server locally:
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```
3. Smoke-test core endpoints against fixture/cached data:
   - `GET /api/health`
   - `GET /api/competitions`
   - `GET /api/seasons?league_id=140`
   - `GET /api/players/search?q=<name>&league_id=140&season=2025`
   - `GET /api/players/{player_id}?league_id=140&season=2025`
   - `GET /api/players/{player_id}/charts/{chart_type}` (`pizza`, `radar`, `trend`, `bars` -> `image/png`)

## 3. API-Football & SQLite Cache Hygiene
- SQLite tables: `raw_snapshots`, `player_season_stats` (unique grain `(player_id, team_id, league_id, season)`), and `ingestion_runs`.
- Verify cache-first behavior during development: repeated identical queries should report `is_cached: true` without invoking `ApiFootballClient`.
- **NEVER** delete existing SQLite cache files (`backend/data/*.db`) without explicit user confirmation, and **NEVER** log `x-apisports-key` headers.

## 4. Frontend Development & Verification (`frontend/`)
1. Start the Vite development server:
   ```powershell
   cd frontend
   npm run dev
   ```
2. Run strict TypeScript checking and production bundling before finishing any UI change:
   ```powershell
   npx tsc --noEmit
   npm run build
   ```
3. Verify UI behavior for data integrity:
   - Observed `0` renders as `0` (not `—`), while `None`/`null` renders as `—`.
   - `ReliabilityMetadata` (`fetched_at`, `source`, `is_cached`, `completeness_ratio`, `validation_warnings`, `peer_group_size`) and `sample_tier` warnings (`zero_minutes`, `very_small_sample`, `small_sample`) display clearly.
   - La Liga `2025` (previous) and `2026` (current) season selection and at least 3 distinct `mplsoccer` charts render cleanly.
