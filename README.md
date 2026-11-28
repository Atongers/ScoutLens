# ScoutLens

**ScoutLens** is an open-source Football Player Intelligence Platform (**v0.1 MVP**, Phases 0–2) built for transparent, statistically rigorous single-player scouting with offline-first testing and SQLite caching.

---

## v0.1 MVP Scope (Phases 0–2)

ScoutLens v0.1 delivers the core player data pipeline, analytics engine, visualizations, and interactive web UI:

- **Competition & Season Focus**: **La Liga** (`league_id=140`) across the **previous (`2025`)** and **current (`2026`)** seasons.
- **Single-Player Search & Profile**: Search players by name, filter by season and position group, and inspect multi-team/multi-season records at the `(player_id, team_id, league_id, season)` grain.
- **Raw, Per-90 & Peer-Group Percentiles**:
  - Core peer cohorts across **`Attacker`**, **`Midfielder`**, and **`Defender`** (with graceful handling and warnings for **`Goalkeeper`** and **`Unknown`** roles).
  - Pure Python, Pandas, and NumPy analytics (no copied open-source analytics code and no delegation of core calculations to external scouting libraries).
- **Strict `0` vs `None` (`—`) Distinction**: Observed zeros (`0` / `0.0`) are preserved as numeric zeros, whereas missing or unreported fields remain `None` (rendered as `—` in the UI and excluded from percentile denominators).
- **0-Minute & Small-Sample Safety**:
  - No minimum-minutes cutoff hides players from search; `0`-minute records yield `None` for per-90 values without division-by-zero errors.
  - Explicit sample-size tiers (`zero_minutes`, `very_small_sample` `< 450` min, `small_sample` `450–899` min, `sufficient` `>= 900` min) with clear warnings.
- **Data Reliability Metadata**: Every player profile surfaces `fetched_at`, `source`, `is_cached`, `completeness_ratio`, `missing_fields`, `validation_warnings`, `minutes_played`, `sample_tier`, `small_sample_warning`, and `peer_group_size`.
- **`mplsoccer` Visualizations (4 Charts)**: Headless server-side PNG rendering (`Agg` backend):
  1. **`pizza`** (`mplsoccer.PyPizza`): Single-player percentile wheel across role-relevant metrics.
  2. **`radar`** (`mplsoccer.Radar`): Player per-90 profile compared against the La Liga peer-group median.
  3. **`trend`** (`mplsoccer.Bumpy` / fallback comparison): Multi-season percentile trajectory across `2025` and `2026` La Liga seasons.
  4. **`bars`** (`mplsoccer`-styled horizontal bars): Clean percentile breakdown across all role metrics (ensuring >=3 distinct charts even for single-season players).

---

## Deferred Post-Phase 2 Roadmap

The following capabilities are **intentionally out of scope** for v0.1 MVP and deferred to future milestones:

- Hidden Gem Score / composite talent scoring
- Machine learning player similarity & clustering
- AI narrative scouting assistant
- Market value prediction models
- Live match center / real-time match tracking
- Fantasy football or betting integrations
- Computer vision (CV) / optical tracking data pipelines

---

## Architecture & Repository Layout

### Tech Stack
- **Backend (`backend/`)**: Python 3.12+, FastAPI, Pydantic v2, SQLite (`sqlite3`), Pandas, NumPy, `mplsoccer` (Matplotlib `Agg` headless backend).
- **Frontend (`frontend/`)**: React, TypeScript, Vite (`npm`), strongly typed to the FastAPI OpenAPI/REST contracts.

### Clean-Room Analytics Guarantee
All core analytics logic — per-90 normalization, peer-group mid-rank percentile calculation (`lower_is_better` inversion, tie handling, `None` exclusion), schema/consistency validation, and reliability scoring — is implemented directly in-repo using Python, Pandas, and NumPy. `mplsoccer` is used strictly for chart rendering.

### Directory Structure

```text
ScoutLens/
├── .agents/
│   ├── rules/                  # Project-wide coding, security, and analytics-integrity rules
│   └── skills/                 # Agent workflow skills (gh CLI workflow, dev & test workflow)
├── .github/
│   ├── ISSUE_TEMPLATE/         # Bug report, feature request, and template config
│   └── PULL_REQUEST_TEMPLATE.md
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py             # FastAPI application entrypoint
│   │   ├── config.py           # Environment & mode configuration
│   │   ├── schemas/            # Pydantic v2 request/response contracts
│   │   ├── ingestion/          # FootballDataProvider, ApiFootballClient, LocalFixtureProvider
│   │   ├── storage/            # SQLite CacheRepository (raw_snapshots, player_season_stats, ingestion_runs)
│   │   ├── validation/         # Schema, consistency, deduplication & reliability metadata
│   │   ├── analytics/          # Pure Python/Pandas/NumPy per-90 & peer-group percentiles
│   │   ├── viz/                # Headless mplsoccer PNG generators (pizza, radar, trend, bars)
│   │   ├── services/           # Application orchestration layer
│   │   └── api/                # FastAPI REST route handlers
│   ├── fixtures/               # Offline La Liga (2025 & 2026) sample JSON fixtures
│   └── tests/                  # Offline pytest unit & FastAPI integration suite
├── frontend/
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── index.html
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── styles.css
│       ├── vite-env.d.ts
│       ├── api/                # Typed backend API client
│       ├── types/              # TypeScript domain & reliability contracts
│       ├── utils/              # Formatting helpers (null vs 0, season labels)
│       └── components/         # Search, season selector, profile tables, reliability badges, chart gallery
├── tests/
│   └── e2e/                    # End-to-end verification tests
├── .env.example                # Non-secret environment template
├── .gitignore
├── CONTRIBUTING.md
├── LICENSE                     # MIT License
└── README.md
```

### Core FastAPI Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service health, active data mode (`fixture` / `live` / `auto`), and cache readiness |
| `GET` | `/api/competitions` | Supported competitions and available seasons (La Liga `id=140`) |
| `GET` | `/api/seasons?league_id=140` | Season metadata and cached player counts for the selected competition |
| `GET` | `/api/players/search` | Search players by `q`, `league_id`, `season`, and `position` |
| `GET` | `/api/players/{player_id}` | Full player profile (bio, raw/per-90/percentiles, `ReliabilityMetadata`, chart descriptors) |
| `GET` | `/api/players/{player_id}/charts/{chart_type}` | Render PNG chart (`pizza`, `radar`, `trend`, or `bars`) |

---

## Data Modes: Offline Fixture vs. Live API-Football

ScoutLens supports both keyless offline execution and cached live ingestion:

### 1. Offline Fixture Mode (`SCOUTLENS_DATA_MODE=fixture` or keyless `auto`)
- Reads curated JSON fixtures from `backend/fixtures/` (matching API-Football v3 `/leagues` and `/players` schemas for La Liga `2025` and `2026`).
- Persists normalized records in SQLite without making network calls or consuming API quota.
- Default mode for automated `pytest` runs, CI, and keyless local demos.

### 2. Live API-Football Mode (`SCOUTLENS_DATA_MODE=live` or `auto` with `API_KEY`)
1. Copy `.env.example` to `.env` and set your API key:
   ```dotenv
   API_KEY=your_api_football_key_here
   SCOUTLENS_DATA_MODE=auto
   ```
   Never commit `.env` or share `API_KEY` / `x-apisports-key` headers.
2. ScoutLens calls `https://v3.football.api-sports.io` using the `x-apisports-key` header and caches both raw JSON responses (`raw_snapshots`) and normalized player-season rows (`player_season_stats`) in SQLite (`backend/data/scoutlens.db`) so repeated queries hit the local cache instead of repeating API calls.
3. **API-Football Free-Plan Constraints**: Free-tier API-Football keys enforce daily request quotas and restrict access to certain seasons (for example, returning HTTP 200 with a JSON `errors` payload indicating plan season limits). When offline or constrained by Free-plan season access, set `SCOUTLENS_DATA_MODE=fixture`.

---

## Setup, Running & Verification

### Backend (`backend/`)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1        # POSIX: source .venv/bin/activate
pip install -e ".[dev]"           # Or: pip install -e .
```

Start the FastAPI development server:

```powershell
uvicorn app.main:app --reload --port 8000
```

Run the offline `pytest` suite (uses `backend/fixtures/` and isolated temp/in-memory SQLite; consumes zero API quota):

```powershell
pytest
```

### Frontend (`frontend/`)

```powershell
cd frontend
npm install
npm run dev
```

Run TypeScript typechecking and production build verification:

```powershell
npx tsc --noEmit
npm run build
```

### End-to-End Suite (`tests/e2e/`)

Run the full offline E2E verification suite from the repository root (`SCOUTLENS_DATA_MODE=fixture`):

```powershell
$env:SCOUTLENS_DATA_MODE = "fixture"
.\backend\.venv\Scripts\python.exe -m pytest tests/e2e -v
```

---

## Contributing & License

- See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines, clean-room analytics standards, and PR checklists.
- Released under the [MIT License](LICENSE).
