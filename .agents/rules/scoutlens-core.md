---
trigger: always_on
description: Core architecture, scope guardrails, API-Football/SQLite caching, offline-first testing, mplsoccer safety, and secret protection rules for ScoutLens v0.1 MVP.
---

# ScoutLens Core Engineering Rules

## 1. v0.1 MVP Scope Guard (Phases 0–2 Only)
- Keep all product features strictly within **Phases 0–2**:
  - Single-player search and profile view.
  - Default competition **La Liga (`league_id=140`)** across **previous (`2025`)** and **current (`2026`)** seasons.
  - Raw stats, per-90 metrics, peer-group percentiles, data validation & reliability metadata, and at least 3 distinct `mplsoccer` charts (`pizza`, `radar`, `trend`, `bars`).
- **Do NOT implement post-Phase 2 features** unless explicitly requested in an approved roadmap change:
  - Hidden Gem Score, ML similarity/clustering, AI narrative assistant, market value prediction, live match center, fantasy/betting tools, or CV/tracking pipelines.

## 2. Monorepo Architecture & Conventions
- **Backend (`backend/`)**: Python 3.12+, FastAPI, Pydantic v2, SQLite (`sqlite3`), Pandas, NumPy, `mplsoccer`.
  - Respect strict layer boundaries under `backend/app/`:
    - `config.py`: Environment and data-mode loading (`fixture` | `live` | `auto`).
    - `schemas/`: Pydantic v2 request/response and domain models.
    - `ingestion/`: `FootballDataProvider` protocol, `ApiFootballClient`, and `LocalFixtureProvider`.
    - `storage/`: SQLite `CacheRepository` (`raw_snapshots`, `player_season_stats`, `ingestion_runs`).
    - `validation/`: Schema completeness, consistency checks, deduplication, and `ReliabilityMetadata`.
    - `analytics/`: Pure Python/Pandas/NumPy per-90 and peer-group percentile engines.
    - `viz/`: Headless `mplsoccer` PNG chart generators (`pizza`, `radar`, `trend`, `bars`).
    - `services/`: Orchestration between ingestion, cache, validation, analytics, and viz.
    - `api/` & `main.py`: FastAPI REST endpoints (`/api/health`, `/api/competitions`, `/api/seasons`, `/api/players/search`, `/api/players/{player_id}`, `/api/players/{player_id}/charts/{chart_type}`).
- **Frontend (`frontend/`)**: React + TypeScript + Vite (`npm`).
  - Keep TypeScript types (`src/types/`) and API client (`src/api/`) strictly aligned with FastAPI schemas.
  - Keep TypeScript strictness clean (`npx tsc --noEmit` and `npm run build` must pass with zero errors).
- Write all code, identifiers, comments, docstrings, and documentation in **English**.

## 3. API-Football v3 & SQLite Cache-First Rules
- Base URL: `https://v3.football.api-sports.io`; send credential via `x-apisports-key` header read from `API_KEY` (with optional `API_FOOTBALL_KEY` fallback).
- Always inspect HTTP 200 `errors` payloads (handle both `dict` and non-empty `list` formats), handle paging (`paging.current` / `paging.total`), enforce `search >= 4` characters on API-Football search calls, and surface Free-tier season/plan limit errors cleanly.
- Normalize known API-Football field quirks (e.g., `appearences`, `penalty.commited`, stringified numeric fields).
- Persist raw JSON snapshots (`raw_snapshots`) and normalized player-season records (`player_season_stats`) in SQLite so repeated lookups hit the local cache rather than making repeat live API requests.

## 4. Offline-First Testing & `mplsoccer` Headless Safety
- Automated `pytest` unit, integration, and E2E tests **MUST** run completely offline against `backend/fixtures/` (`SCOUTLENS_DATA_MODE=fixture`) using temporary or in-memory SQLite databases — never require `.env` or consume live API-Football quota in automated tests.
- Every `mplsoccer` chart generator MUST:
  - Force Matplotlib's non-interactive `Agg` backend (`matplotlib.use("Agg")`) before `pyplot` imports.
  - Guard rendering with a `threading.Lock()`.
  - Render into an in-memory `io.BytesIO()` buffer and always call `plt.close(fig)` in a `finally` block to prevent figure memory leaks.
  - Use bundled/system fonts only — **never** fetch remote fonts via `FontManager` URLs (charts must work offline).

## 5. Secrets, Artifacts & Git Safety
- **NEVER** read, print, log, echo, or commit `.env`, `API_KEY`, `API_FOOTBALL_KEY`, or `x-apisports-key` headers.
- **NEVER** commit SQLite databases (`*.db`, `*.sqlite*`, `backend/data/`), `.venv/`, `__pycache__/`, `node_modules/`, or `frontend/dist/`.
- Ask for explicit user confirmation before `git commit`, `git push`, creating/merging/updating PRs or issues, installing/upgrading dependencies, or deleting/migrating databases or files.
