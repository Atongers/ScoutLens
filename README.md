<div align="center">

# ScoutLens

**Open-source Football Player Intelligence Platform**

Transparent single-player scouting with clean-room per-90 analytics, position peer-group percentiles, rule-based Hidden Gem assessment, Cosine/K-Means similarity & role clustering, `mplsoccer` visualizations, and production-ready observability.

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[Features](#features) · [Visual Preview](#visual-preview) · [Quick Start](#quick-start) · [Data Modes](#data-modes) · [Technical Details](#technical-details) · [Contributing](#contributing)

</div>

---

## Why ScoutLens?

Most football stats dashboards show raw totals without context—hiding sample sizes, conflating missing data with zeros, or burying methodology inside black-box scores.

**ScoutLens** focuses on **evidence-first, transparent player intelligence**:

- Every number is tied to its **season, club stint, minutes played, and position peer cohort**.
- Observed `0` values stay `0`; unreported stats stay `—` and never distort percentile rankings.
- Runs **completely offline out of the box** using curated La Liga fixtures, with **cache-first API-Football** ingestion (SQLite WAL by default or optional PostgreSQL) and automatic stale-cache fallback when live quotas or upstream networks fail.

---

## Features

- **La Liga Single-Player Search & Profile (`v0.1.0`)** — Search players across the **2025/26** and **2026/27** La Liga seasons, filter by position group, and inspect separate club stints when a player transfers mid-season.
- **Clean-Room Per-90 & Peer Percentiles (`v0.1.0`)** — Pure Python, Pandas, and NumPy analytics comparing players against same-league, same-season position peers (`Attacker`, `Midfielder`, `Defender`, with explicit handling for `Goalkeeper` and `Unknown`).
- **0-Minute & Small-Sample Transparency (`v0.1.0`)** — No silent minimum-minutes cutoffs; low-minute players stay searchable with explicit reliability badges (`zero_minutes`, `very_small_sample`, `small_sample`, `sufficient`) and coverage ratios.
- **4 Headless `mplsoccer` Charts (`v0.1.0`)** — Server-rendered PNGs for **Percentile Pizza**, **Per-90 Peer Radar**, **Multi-Season Trend**, and **Metric Percentile Bars**.
- **Rule-Based Hidden Gem Score (`v0.2.0`)** — Explainable `v0.1-no-market` assessment across Performance, Efficiency, and Development pillars with proportional missing-component re-weighting, confidence tiers, and `±5%` sensitivity analysis.
- **Similar Players & Role Archetypes (`v0.3.0`)** — Same-position Cosine/KNN peer matching (`StandardScaler` / `RobustScaler`) and deterministic K-Means role archetype clustering with Silhouette/Davies-Bouldin validation and 2D PCA coordinates.
- **Engineering Reliability & Observability (`v0.4.0`)** — Pure-ASGI rate limiting (`429`) & security headers, structured JSON/text secret-redacting logging, `X-Request-ID` tracing, dynamic app version (`0.4.0`), `/api/health` cache observability, API-Football retry/backoff & differentiated season TTL with stale-cache fallback, `CacheRepositoryProtocol` (SQLite WAL & optional PostgreSQL), Docker Compose, and GitHub Actions CI.

---

## Visual Preview

*Generated directly from ScoutLens's offline La Liga fixture dataset (no API key required):*

|              Percentile Pizza (`mplsoccer.PyPizza`)              |            Per-90 Peer Radar (`mplsoccer.Radar`)            |
| :----------------------------------------------------------------: | :------------------------------------------------------------: |
| ![ScoutLens Percentile Pizza Sample](docs/assets/sample-pizza.png) | ![ScoutLens Per-90 Radar Sample](docs/assets/sample-radar.png) |

---

## Quick Start

ScoutLens works immediately in **offline fixture mode**—no API key needed.

### Option A: Docker Compose (Recommended for Self-Hosting)

```powershell
Copy-Item .env.example .env
docker compose up --build -d
```

- Frontend UI (Nginx): **`http://localhost:8080`**
- Backend API & Health Observability: **`http://localhost:8000/api/health`**

See [Deployment & Operations Guide](docs/deployment.md) for live API mode, optional PostgreSQL (`--profile postgres`), and production hardening.

### Option B: Local Development (Python + Vite)

#### 1. Start the Backend (`FastAPI`)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1        # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

> API docs available at `http://localhost:8000/docs` once running.

#### 2. Start the Frontend (`React + Vite`)

Open a second terminal at the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser to search La Liga players and explore their profiles, Hidden Gem breakdowns, similar players, role clusters, and charts.

---

## Data Modes

Configure data behavior via `.env` (copy from [`.env.example`](.env.example)):

| Mode (`SCOUTLENS_DATA_MODE`)      | Behavior                                                                                                                    | API Key Required? |
| :---------------------------------- | :-------------------------------------------------------------------------------------------------------------------------- | :---------------: |
| `fixture` *(default for tests)* | Uses curated offline JSON fixtures in `backend/fixtures/` (`La Liga`, seasons `2025` & `2026`). Zero network calls. |        No        |
| `auto`                            | Uses cached SQLite/PostgreSQL snapshots / offline fixtures, and refreshes from live API-Football with stale-cache fallback when `API_KEY` is configured. |     Optional     |
| `live`                            | Fetches live data from `https://v3.football.api-sports.io` (`x-apisports-key`) with bounded retry/backoff and differentiated season TTL caching. |        Yes        |
| `soccerdata`                      | Optional `FBref` + `Understat` ingestion via `[soccerdata]` extra (`SCOUTLENS_SOCCERDATA_LEAGUE`, cache TTL & stale-cache fallback). |        No        |

To enable live API-Football queries:

```dotenv
API_KEY=your_api_football_key_here
SCOUTLENS_DATA_MODE=auto
```

To use optional `[soccerdata]` ingestion instead (no API key; subject to FBref **Cloudflare**/rate-limit throttling):

```powershell
pip install -e "backend[soccerdata]"
```

Set `SCOUTLENS_DATA_MODE=soccerdata` in `.env`, or export validated offline fixtures via `python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026` (see [Data Sources & Dictionary](docs/data-source.md)).

> **Note:** Never commit `.env` (already excluded by `.gitignore`). API-Football Free-tier keys enforce daily request limits and season restrictions; switch to `SCOUTLENS_DATA_MODE=fixture` anytime for offline demos or development.

---

## Technical Details

For deeper technical documentation, see:

- [Analytical Methodology](docs/METHODOLOGY.md) — Per-90 formulas, mid-rank percentiles, Hidden Gem rules, sample tiers, and limitations
- [ML Similarity & Clustering Model Card](docs/model-card-v0.3.md) — Feature matrix, scaling, Cosine/KNN peer matching, K-Means archetypes, and validation caveats
- [Data Sources &amp; Dictionary](docs/data-source.md) — API-Football v3 integration, offline fixtures, normalization quirks, and field definitions
- [System Architecture](docs/architecture.md) — Data flow diagram, middleware & observability pipeline, storage abstraction, and headless `mplsoccer` rendering
- [Deployment &amp; Operations Guide](docs/deployment.md) — Docker Compose, optional PostgreSQL profile, rate-limit/TTL tuning, reverse-proxy/CORS, and low-cost hosting

<details>
<summary><strong>Architecture & Tech Stack</strong></summary>

- **Backend (`backend/`)**: Python 3.12+, FastAPI, Pydantic v2, SQLite WAL (`sqlite3`) / optional PostgreSQL (`psycopg`), Pandas, NumPy, `scikit-learn`, `mplsoccer` (headless Matplotlib `Agg` backend).
- **Frontend (`frontend/`)**: React 19, TypeScript 5.7, Vite 6, strictly typed against the FastAPI schemas.
- **Clean-Room Analytics**: Per-90 normalization, mid-rank peer percentiles (`lower_is_better` inversion, tie handling, `None` exclusion), Hidden Gem scoring, and data validation are implemented directly in-repo without copying external open-source analytics code. `mplsoccer` is used strictly for rendering.

</details>

<details>
<summary><strong>Repository Structure</strong></summary>

```text
ScoutLens/
├── .github/
│   ├── workflows/ci.yml        # GitHub Actions CI (backend, frontend, E2E)
│   ├── ISSUE_TEMPLATE/         # Structured bug/feature templates
│   └── PULL_REQUEST_TEMPLATE.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py             # FastAPI entrypoint, middleware stack & lifespan
│   │   ├── version.py          # Single-source dynamic version lookup
│   │   ├── config.py           # Environment, retry/TTL, rate-limit & log settings
│   │   ├── schemas/            # Pydantic v2 contracts
│   │   ├── middleware/         # RequestTracing, SecurityHeaders, RateLimit
│   │   ├── observability/      # Structured JSON/text logging & secret redaction
│   │   ├── ingestion/          # ApiFootballClient, LocalFixtureProvider, SoccerDataProvider & CLI sync
│   │   ├── storage/            # CacheRepositoryProtocol, SQLite WAL, optional Postgres
│   │   ├── validation/         # Schema, consistency, dedup & reliability metadata
│   │   ├── analytics/          # Pure Python/Pandas/NumPy per-90, percentiles & Hidden Gem
│   │   ├── ml/                 # Feature engineering, Cosine/KNN & K-Means clustering
│   │   ├── viz/                # Headless mplsoccer PNG chart generators
│   │   ├── services/           # Orchestration layer
│   │   └── api/                # FastAPI REST routes
│   ├── fixtures/               # Offline La Liga (2025 & 2026) JSON fixtures
│   └── tests/                  # Offline pytest unit & integration tests
├── docs/
│   ├── assets/                 # Sample chart previews for README
│   ├── architecture.md
│   ├── data-source.md
│   ├── deployment.md
│   ├── METHODOLOGY.md
│   └── model-card-v0.3.md
├── frontend/
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── src/
│       ├── api/                # Typed FastAPI client
│       ├── components/         # Search, profile, Hidden Gem, similarity & chart views
│       ├── types/              # TypeScript API contracts
│       └── utils/              # 0 vs null (—) formatting helpers
├── tests/
│   └── e2e/                    # Offline end-to-end suite (Tiers 1–4 + v0.2/v0.3/v0.4)
├── docker-compose.yml
├── .env.example
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE
├── README.md
└── SECURITY.md
```

</details>

<details>
<summary><strong>REST API Endpoints</strong></summary>

| Method  | Endpoint                                         | Description                                                                               |
| :------ | :----------------------------------------------- | :---------------------------------------------------------------------------------------- |
| `GET` | `/api/health`                                  | Service status, active data mode, dynamic `version`, and cache/storage `observability` metrics |
| `GET` | `/api/competitions`                            | Supported competitions and available seasons (La Liga `league_id=140`)                  |
| `GET` | `/api/seasons?league_id=140`                   | Season metadata and cached player counts                                                  |
| `GET` | `/api/players/search`                          | Search players by `q`, `league_id`, `season`, and `position`                      |
| `GET` | `/api/players/{player_id}`                     | Full player profile (bio, raw/per-90/percentiles, reliability, Hidden Gem, chart URLs)    |
| `GET` | `/api/players/{player_id}/hidden-gem`          | Rule-based Hidden Gem Score breakdown and `±5%` weight sensitivity scenarios              |
| `GET` | `/api/players/{player_id}/similar`             | Top-K Cosine/KNN stylistically similar peers within the same position cohort              |
| `GET` | `/api/players/{player_id}/cluster`             | K-Means role archetype assignment and internal cluster validation metrics                 |
| `GET` | `/api/players/{player_id}/charts/{chart_type}` | Rendered PNG chart (`pizza`, `radar`, `trend`, or `bars`)                         |

</details>

<details>
<summary><strong>Analytics Integrity & Reliability Rules</strong></summary>

- **Unique Grain**: Records are deduplicated at `(player_id, team_id, league_id, season)` so mid-season transfers remain distinct stints.
- **`0` vs `None` Semantics**: Observed zeros (`0` / `0.0`) are preserved; missing values remain `None` (rendered as `—`) and are excluded from peer denominators.
- **Sample Tiers**:
  - `zero_minutes`: `0` or unreported minutes (`per_90` and `percentile` return `None` safely)
  - `very_small_sample`: `1–449` minutes
  - `small_sample`: `450–899` minutes
  - `sufficient`: `>= 900` minutes
- **Reliability Metadata**: Every profile exposes `fetched_at`, `source`, `is_cached`, `is_stale`, `completeness_ratio`, `missing_fields`, `validation_warnings`, `minutes_played`, `sample_tier`, `small_sample_warning`, and `peer_group_size`.

</details>

<details>
<summary><strong>Running Full Test Suites & Linting (Offline)</strong></summary>

All automated tests run completely offline in `fixture` mode with isolated SQLite databases (zero API quota used):

```powershell
# Ruff lint check
.\backend\.venv\Scripts\ruff.exe check --config backend/pyproject.toml backend/app backend/tests tests/e2e

# Backend unit & integration tests
$env:SCOUTLENS_DATA_MODE = "fixture"
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -v

# Frontend strict typecheck & production build
cd frontend
npx tsc --noEmit
npm run build

# Full E2E suite from repository root
cd ..
$env:SCOUTLENS_DATA_MODE = "fixture"
.\backend\.venv\Scripts\python.exe -m pytest tests/e2e -v
```

</details>

---

## Contributing & License

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for setup guidelines, clean-room analytics rules, and PR checklists, or open an issue using our [GitHub templates](.github/ISSUE_TEMPLATE). Please follow our [Code of Conduct](CODE_OF_CONDUCT.md) in all project spaces.

See [CHANGELOG.md](CHANGELOG.md) for release history and [SECURITY.md](SECURITY.md) for security reporting. Released under the [MIT License](LICENSE).
