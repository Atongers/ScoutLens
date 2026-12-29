# ScoutLens Data Sources & Data Dictionary

This document covers ScoutLens's data providers, data modes, record grain, API-Football normalization quirks, and full field dictionary (`backend/app/ingestion/`, `backend/app/schemas/player.py`, and `backend/app/validation/normalizer.py`).

---

## 1. Data Modes

Configured via `SCOUTLENS_DATA_MODE` in `.env` (see [`.env.example`](../.env.example)):

| Mode | Provider Behavior | Network Calls | Typical Use |
| :--- | :--- | :---: | :--- |
| `fixture` | Reads curated JSON fixtures in `backend/fixtures/` and caches normalized rows in SQLite | Never | Automated `pytest`, CI, offline demos |
| `auto` *(default)* | Serves cached SQLite records first; queries API-Football v3 when `API_KEY` is set, falling back to fixtures on missing key or Free-plan/auth/rate-limit errors | Cache miss only | Local development & interactive usage |
| `live` | Queries API-Football v3 directly (still reading/writing SQLite cache); surfaces provider errors without silent fixture fallback | Cache miss only | Live quota-monitored ingestion |
| `soccerdata` | Optional `FBref` (primary) + `Understat` (supplement/fallback) ingestion via `[soccerdata]` extra; lazy demand-driven caching with TTL & stale-cache fallback | Cache miss / expired TTL | Keyless full-season La Liga ingestion |

---

## 2. Primary Provider: API-Football v3

- **Base URL**: `https://v3.football.api-sports.io`
- **Authentication**: Sent exclusively via the `x-apisports-key` request header, loaded from `API_KEY` (with optional `API_FOOTBALL_KEY` fallback). Secrets are redacted from error messages and never logged or committed.
- **Endpoints Used**:
  - `GET /leagues?id=140` — Competition metadata and available seasons (La Liga).
  - `GET /players/seasons` — Supported season years.
  - `GET /players?league=140&season=<year>&page=<n>` — Paginated player season statistics (`search` parameter supported when `len(search) >= 4`).
- **Provider Constraints & Error Handling** (`backend/app/ingestion/api_football.py`):
  - **HTTP 200 Error Payloads**: API-Football often returns HTTP `200` with a non-empty `errors` field (either a `dict` or a `list`). ScoutLens inspects both shapes in precedence order (`rate-limit -> plan -> auth`) and maps them to typed exceptions (`ProviderRateLimitError` with daily-quota fail-fast, `ProviderPlanError`, `ProviderAuthError`, `ProviderQueryError`).
  - **Search Minimum Length**: Live `/players` search queries require at least 4 characters (`search >= 4`). Shorter queries (`< 4` chars) are served from cached full-season records. Profiles backed only by search-cached rows emit `partial_cohort_from_search`.
  - **Pagination Guard & Pacing**: Merges pages using `paging.current` / `paging.total` up to `SCOUTLENS_API_MAX_PAGES` (`20`), optionally paces inter-page calls via `SCOUTLENS_API_PAGE_DELAY_SECONDS`, preserves already-fetched pages on mid-pagination interruptions (`truncated=True`, `partial_error`), and stops cleanly on stagnant pagination.
  - **Source-Isolated Caching & Cooldown**: `raw_snapshots` and `player_season_stats` are isolated by `source` (`local-fixture`, `api-football`, `soccerdata`) so switching `SCOUTLENS_DATA_MODE` never mixes cohorts or serves stale data from another source. In `auto` mode, fixture fallbacks are gated by `SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS` (`300s`) instead of poisoning live cache.
  - **Free-Tier Season Limits**: Free API-Football plans enforce daily request quotas and restrict access to certain seasons. Switch to `SCOUTLENS_DATA_MODE=fixture` whenever offline or constrained by plan limits.

---

## 2A. Optional Provider: `soccerdata` (`FBref` + `Understat`)

ScoutLens supports an optional `[soccerdata]` ingestion extra (`backend/app/ingestion/soccerdata_provider.py`, `backend/app/ingestion/soccerdata_mapper.py`) that loads La Liga player-season tables without an API-Football key while keeping all analytics, percentiles, validation, and Hidden Gem scoring 100% clean-room in-repo.

### Installation & Runtime Settings

Base installs and default Docker builds omit `soccerdata` to stay lightweight. Install the optional extra when needed:

```powershell
# From backend/
pip install -e ".[soccerdata]"

# Or from repository root
pip install -e "backend[soccerdata]"
```

Configure in `.env` (see [`.env.example`](../.env.example)):

```dotenv
SCOUTLENS_DATA_MODE=soccerdata
SCOUTLENS_SOCCERDATA_LEAGUE=ESP-La Liga
SCOUTLENS_SOCCERDATA_CACHE_DIR=backend/data/soccerdata
SCOUTLENS_SOCCERDATA_NO_STORE=false
SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT=true
```

- **Lazy Startup**: FastAPI startup does not scrape upstream pages; seasons are fetched on demand when searched or viewed and stored in `raw_snapshots` + `player_season_stats`.
- **Two-Source Merge Strategy**:
  - **FBref (Primary)**: Pulls 7 seasonal tables (`standard`, `shooting`, `passing`, `defense`, `possession`, `misc`, `keepers`) mapped onto `(player_id, team_id, league_id, season)` stints (`2025` -> `2526`, `2026` -> `2627`).
  - **Understat (`None`-Only Supplement & Fallback)**: Fills only fields that are `None` in FBref (never overwrites observed `0` / `0.0`), and acts as an automatic fallback if FBref raises a transport or block error when `SCOUTLENS_SOCCERDATA_ENABLE_UNDERSTAT=true`.
- **Deterministic 32-Bit Cross-Season IDs**: Names are accent-folded and club aliases normalized (`"FC Barcelona"` and `"Barcelona"` resolve identically) into stable synthetic `player_id` (`1_000_000_000`–`1_899_999_999`) and `team_id` (`2_000_000_000`–`2_098_999_999`) values so multi-season trends and mid-season transfers remain aligned.
- **Missing Extra Safety**: Starting the server in `fixture` mode works without `[soccerdata]`. If `SCOUTLENS_DATA_MODE=soccerdata` runs without the extra installed, cold API requests fail cleanly with HTTP `503` and an actionable install message (`OptionalDependencyError`).

### API-Football v3 vs. `soccerdata` Comparison

| Dimension | API-Football v3 (`live` / `auto`) | `soccerdata` (`FBref` + `Understat`) |
| :--- | :--- | :--- |
| **API Key** | Required (`API_KEY` header `x-apisports-key`) | Not required |
| **Granularity & Transfers** | Native `(player_id, team_id, league_id, season)` stints | Preserved identically via club-per-stint extraction |
| **Match Ratings & Birth Bio** | Included when reported | `rating`, `birth.*`, `height`, `weight`, and `sub_*` stay `None` |
| **Failure / Throttling Modes** | HTTP `429` quota / Free-plan season limits | HTTP `403` / `429` Cloudflare anti-bot challenges |
| **Offline Determinism** | `fixture` JSON + SQLite/Postgres cache | SQLite/Postgres cache TTL + optional CLI fixture sync |

### Politeness, Rate-Limit & Cloudflare Caveats

- Upstream sports sites (especially FBref) actively enforce rate limits and **Cloudflare** anti-bot challenges (`HTTP 403` / `429`), which ScoutLens translates into `ProviderRateLimitError` (`HTTP 429`) when uncached.
- Keep `SCOUTLENS_SOCCERDATA_NO_STORE=false` and preserve cache TTL windows (`SCOUTLENS_CACHE_TTL_ACTIVE_SEASON_SECONDS` / `SCOUTLENS_CACHE_TTL_COMPLETED_SEASON_SECONDS`) so ScoutLens respects upstream hosts and serves expired snapshots via stale-cache fallback (`reliability.is_stale = true`, warning `stale_cache_fallback:...`) during blocks.
- Automated `pytest` and CI workflows must **never** scrape live sites; all automated tests mock `soccerdata` DataFrames offline.

### Offline CLI Fixture Sync Utility

Generate or validate API-Football-compatible fixture JSONs explicitly from `soccerdata` using [`backend/app/ingestion/sync_fixtures.py`](../backend/app/ingestion/sync_fixtures.py):

```powershell
cd backend

# Validate without writing files (safe dry-run)
python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026 --dry-run

# Export to the gitignored staging directory (default: backend/data/synced_fixtures)
python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026

# Explicitly overwrite curated offline fixtures (only after reviewing changes)
python -m app.ingestion.sync_fixtures --league 140 --seasons 2025 2026 --output fixtures
```

Before writing any JSON file, `sync_fixtures` runs `validate_and_normalize_response` across **all** requested seasons and blocks disk writes on rejected records, duplicate grains, negative counts, or domain consistency violations (`--allow-warnings` overrides non-rejected warnings if explicitly desired).

---

## 3. Offline Fixtures (`backend/fixtures/`)

Curated JSON fixtures matching the API-Football v3 envelope schema allow zero-quota offline runs and deterministic testing:

| File | Contents |
| :--- | :--- |
| `leagues_140.json` | La Liga (`league_id=140`) metadata for seasons `2025` (`2025/26`) and `2026` (`2026/27`) |
| `players_seasons.json` | Available season list |
| `players_140_2025.json` | Curated La Liga `2025/26` player statistics across core positions |
| `players_140_2026.json` | Curated La Liga `2026/27` player statistics including edge cases (mid-season transfers, `0`-minute records, small samples, and sparse `None` fields) |

---

## 4. Unique Grain & Deduplication

Every normalized record is uniquely identified at the **`(player_id, team_id, league_id, season)`** grain:

- **Mid-Season Transfers**: If a player represents two clubs in La Liga during the same season, both stints are preserved as separate rows rather than overwritten or merged.
- **Deterministic Deduplication**: When duplicate rows share the exact same `(player_id, team_id, league_id, season)` key in an ingestion batch, `deduplicate_player_seasons()` retains the highest-ranked candidate by:
  ```text
  (completeness_ratio, minutes if minutes is not None else -1, fetched_at, index)
  ```
  and appends `duplicate_grain:(player_id,team_id,league_id,season)` to `validation_warnings`.

---

## 5. API-Football Normalization Quirks

Handled in `backend/app/validation/normalizer.py`:

| Raw API-Football Field / Format | Normalized Field / Behavior |
| :--- | :--- |
| `games.appearences` *(provider typo)* | Mapped to `appearances` (falls back to `games.appearances` if present; preserves explicit `0`) |
| `penalty.commited` *(provider typo)* | Mapped to `penalty_committed` (falls back to `penalty.committed` if present) |
| `games.rating` (`"7.42"`, `"N/A"`, `""`) | Parsed to `float` or `None` (`"N/A"`, `"NA"`, `"null"`, `"-"` become `None`) |
| `passes.accuracy` (`84`, `"84"`, `"84%"`) | Parsed to `float` percentage (`84.0`) or `None` |
| `player.height` (`"178 cm"`) / `player.weight` (`"72 kg"`) | Parsed via regex to positive integer `height_cm` / `weight_kg` (non-positive values rejected with warning) |
| `games.position` (`"Forward"`, `"FW"`, `"Midfield"`, `"DF"`, `"GK"`, etc.) | Canonicalized to `PositionGroup`: `Attacker`, `Midfielder`, `Defender`, `Goalkeeper`, or `Unknown` |

---

## 6. Data Dictionary (`NormalizedPlayerSeason`)

### Identity & Context Fields
| Field | Type | Description |
| :--- | :--- | :--- |
| `player_id`, `team_id`, `league_id`, `season` | `int` | Composite primary grain (`season` = starting year, e.g. `2026` for `2026/27`) |
| `player_name`, `firstname`, `lastname` | `str` / `str \| None` | Display name and legal name parts |
| `age`, `height_cm`, `weight_kg` | `int \| None` | Biographical measurements (`cm`, `kg`) |
| `birth_date`, `birth_place`, `birth_country`, `nationality` | `str \| None` | Birth and nationality metadata |
| `injured`, `captain` | `bool \| None` | Injury flag and team captain flag |
| `photo`, `team_logo`, `league_logo` | `str \| None` | Media URLs |
| `team_name`, `league_name`, `league_country` | `str` / `str \| None` | Club and competition labels |
| `position_raw`, `position_group` | `str \| None`, `PositionGroup` | Raw provider position and canonical cohort group |
| `jersey_number` | `int \| None` | Squad shirt number |

### 34 Tracked Performance Fields (`TRACKED_STAT_FIELDS`)
All 34 fields preserve `0` vs `None` strictly and contribute to `completeness_ratio`:

| Category | Fields | Unit / Type |
| :--- | :--- | :--- |
| **Games** | `appearances`, `lineups`, `minutes`, `rating` | count (`int`), minutes (`int`), `0–10` (`float`) |
| **Substitutes** | `sub_in`, `sub_out`, `sub_bench` | count (`int`) |
| **Attacking & Goals** | `shots_total`, `shots_on`, `goals_total`, `goals_conceded`, `assists`, `saves` | count (`int`) |
| **Passing** | `passes_total`, `passes_key`, `passes_accuracy` | count (`int`), percentage `0–100` (`float`) |
| **Defending & Duels** | `tackles_total`, `tackles_blocks`, `tackles_interceptions`, `duels_total`, `duels_won` | count (`int`) |
| **Dribbling** | `dribbles_attempts`, `dribbles_success`, `dribbles_past` | count (`int`) |
| **Discipline** | `fouls_drawn`, `fouls_committed`, `cards_yellow`, `cards_yellowred`, `cards_red` | count (`int`) |
| **Penalties** | `penalty_won`, `penalty_committed`, `penalty_scored`, `penalty_missed`, `penalty_saved` | count (`int`) |

### Optional Expected Metrics (`OPTIONAL_EXPECTED_STAT_FIELDS`)
Populated when running in `soccerdata` mode (`FBref` / `Understat`) and kept strictly `None` (`—`) for API-Football v3 / core offline fixtures without penalizing `completeness_ratio`:

| Category | Fields | Unit / Type |
| :--- | :--- | :--- |
| **Expected** | `xg`, `npxg`, `xa` | expected count (`float \| None`) |

### Provenance & Reliability Fields
| Field | Type | Description |
| :--- | :--- | :--- |
| `source` | `"api-football" \| "local-fixture" \| "sqlite-cache" \| "soccerdata"` | Data origin for the response |
| `fetched_at` | `str` (ISO-8601 UTC) | Timestamp when the raw snapshot was ingested |
| `completeness_ratio` | `float` (`0.0–1.0`) | Fraction of the 34 tracked fields that are non-`None` |
| `missing_fields` | `list[str]` | Names of tracked fields currently `None` |
| `validation_warnings` | `list[str]` | Consistency, range, unknown-position, or deduplication warning codes |
| `sample_tier` | `SampleTier` | `zero_minutes`, `very_small_sample`, `small_sample`, or `sufficient` |

---

## 7. Licensing, Attribution & Privacy Hygiene

- Users running in `live` or `auto` mode with an API-Football key must comply with API-Football's Terms of Service, rate limits, and redistribution rules.
- Users enabling optional `[soccerdata]` ingestion (`FBref` / `Understat`) are responsible for complying with upstream Terms of Service, `robots` / politeness intervals, and non-abusive caching policies.
- Cached SQLite databases (`*.db`, `backend/data/`, including `backend/data/soccerdata/`) and `.env` files are excluded from Git via `.gitignore` and must never be committed or redistributed.
