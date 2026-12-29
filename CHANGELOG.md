# Changelog

All notable changes to **ScoutLens** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.2] - 2026-12-29

### Fixed
- **La Liga Fixture Player ID & Portrait Audit**: Aligned 15 mismatched `player.id` and `player.photo` entries across `2025` and `2026` La Liga fixture snapshots to official API-Football IDs so all 24/24 portraits resolve correctly, synced hardcoded test IDs, and added offline `test_fixture_player_ids_and_photo_urls_are_consistent` guard ([#58](https://github.com/Atongers/ScoutLens/pull/58)).
- **DB & Cache Source Isolation, Anti-Poisoning Cooldown & Postgres Hardening**: Upgraded `raw_snapshots` (`UNIQUE (endpoint, params_hash, source)`) and `player_season_stats` (`UNIQUE (player_id, team_id, league_id, season, source)`) with idempotent SQLite table-rebuild and catalog-checked lock-free PostgreSQL `DO $$` migrations; scoped repository/service/health reads by active source with atomic `replace_season_source_stats` pruning; added `/leagues` TTL + stale fallback; added `SCOUTLENS_AUTO_FALLBACK_COOLDOWN_SECONDS` (`300s`) so `auto`-mode fixture fallbacks never poison live caches; and replaced hardcoded `is_ready()` placeholders with dynamic `REQUIRED_TABLES` placeholders ([#59](https://github.com/Atongers/ScoutLens/pull/59)).
- **API-Football Quota, Pagination, Error Precedence & Single-Flight Lock**: Added `retryable` handling on `ProviderRateLimitError` to fail fast on daily quota exhaustion; fixed `_classify_api_errors` precedence (`rate-limit -> plan -> auth`); added configurable `SCOUTLENS_API_MAX_PAGES` (`20`) and `SCOUTLENS_API_PAGE_DELAY_SECONDS` (`0.0`); preserved already-fetched pages on mid-pagination rate-limit/transport interruptions (`truncated=True`, `partial_error`); added per-`(league_id, season, params_hash, source)` single-flight locking in `IngestionService.ingest_players()`; enforced TTL/stale fallback on search-cached player records; and emitted `partial_cohort_from_search` reliability warnings when no full-season snapshot exists ([#60](https://github.com/Atongers/ScoutLens/pull/60)).

## [0.4.1] - 2026-12-15

### Added
- **Optional `[soccerdata]` Extra, Config & Provider Scaffold**: Added optional `soccerdata>=1.8.0` dependency group in `backend/pyproject.toml`, `SCOUTLENS_DATA_MODE=soccerdata` and `SCOUTLENS_SOCCERDATA_*` settings in `backend/app/config.py` and `.env.example`, lazy `OptionalDependencyError` handling, and `SoccerDataProvider` scaffold implementing `FootballDataProvider` ([#46](https://github.com/Atongers/ScoutLens/issues/46), [#51](https://github.com/Atongers/ScoutLens/pull/51)).
- **FBref & Understat Adapter Mapper**: Added pure-Python/Pandas `soccerdata_mapper.py` converting 7 FBref tables (`standard`, `shooting`, `passing`, `defense`, `possession`, `misc`, `keepers`) plus Understat (`None`-only supplement and automatic fallback on FBref errors) with deterministic 32-bit cross-season player/team IDs, preserved transfer grain, and strict `0` vs `None` semantics ([#47](https://github.com/Atongers/ScoutLens/issues/47), [#52](https://github.com/Atongers/ScoutLens/pull/52)).
- **Cache-First TTL, Stale Fallback & Storage Migration**: Wired `SoccerDataProvider` into `IngestionService`, `ScoutService`, and `/api/health` (lazy startup with zero boot scraping, full-league snapshot caching, differentiated active/completed season TTLs, stale-cache fallback on blocks/outages, and HTTP `503` missing-extra error handling), alongside idempotent SQLite/PostgreSQL `raw_snapshots` `CHECK` constraint migrations ([#48](https://github.com/Atongers/ScoutLens/issues/48), [#53](https://github.com/Atongers/ScoutLens/pull/53)).
- **Offline CLI Fixture Sync, Hermetic Tests & Docs**: Added opt-in CLI utility `python -m app.ingestion.sync_fixtures` with pre-write validation blocking and `--dry-run`, added offline unit & E2E verification (`tests/e2e/test_v041_soccerdata.py`), and documented `[soccerdata]` setup, Cloudflare/rate-limit caveats, and source comparison in `docs/data-source.md`, `docs/deployment.md`, and `README.md` ([#49](https://github.com/Atongers/ScoutLens/issues/49), [#54](https://github.com/Atongers/ScoutLens/pull/54)).
- **Non-Breaking Optional Expected Metrics (`xG`, `npxG`, `xA`)**: Added nullable `xg`, `npxg`, `xa` columns with idempotent SQLite/PostgreSQL `ADD COLUMN` migrations, relational/non-negativity validation without penalizing API-Football/fixture completeness, clean-room per-90 rates and peer percentiles (`in_wheel=False`), and UI field labels ([#50](https://github.com/Atongers/ScoutLens/issues/50), [#55](https://github.com/Atongers/ScoutLens/pull/55)).

### Fixed
- **Fixture JSON Consistency**: Normalized `backend/fixtures/leagues_140.json` `parameters.id` to `"140"` and aligned cross-season player ages across `2025` and `2026` La Liga fixture snapshots ([#45](https://github.com/Atongers/ScoutLens/pull/45)).
- **Docker Compose & Container Hardening**: Added `ARG INSTALL_EXTRAS` (`SCOUTLENS_DOCKER_EXTRAS`) for optional `[postgres]`/`[soccerdata]` container builds, mounted `/app/backend/data/soccerdata` inside the non-root `appuser` volume, removed duplicate `tsc` in `frontend/Dockerfile`, added proxy-bypassing container healthchecks, raised Nginx `/api/` `proxy_read_timeout` to `120s`, and bound optional PostgreSQL ports to `127.0.0.1` by default ([#56](https://github.com/Atongers/ScoutLens/pull/56)).

## [0.4.0] - 2026-12-09

### Added
- **GitHub Actions CI & Ruff Linting**: Added multi-job offline CI workflow (`.github/workflows/ci.yml` covering `backend-checks`, `frontend-checks`, and `e2e-checks`), added `ruff>=0.9.0` lint configuration in `backend/pyproject.toml`, and guarded local-only `.agents/` E2E checks on clean clones ([#30](https://github.com/Atongers/ScoutLens/issues/30), [#38](https://github.com/Atongers/ScoutLens/pull/38)).
- **Structured Logging, `X-Request-ID` Tracing & `/api/health` Observability**: Added configurable JSON/text logging (`SCOUTLENS_LOG_LEVEL`, `SCOUTLENS_LOG_FORMAT`) with strict secret redaction for `API_KEY`, `API_FOOTBALL_KEY`, `DATABASE_URL`, and `x-apisports-key` across messages and tracebacks; pure-ASGI `RequestTracingMiddleware` propagating `X-Request-ID` and logging request latency; dynamic app version resolution (`0.4.0`) from `backend/pyproject.toml`; and non-sensitive `/api/health` observability counters (`storage_backend`, `cache_hits`, `cache_misses`, `stale_hits`, `latest_ingestion_at`, `seasons_freshness`) ([#31](https://github.com/Atongers/ScoutLens/issues/31), [#42](https://github.com/Atongers/ScoutLens/pull/42)).
- **Public API Rate Limiting & Security Headers**: Added configurable per-client-IP in-memory sliding-window rate limiting middleware returning `429` with `Retry-After` / `X-RateLimit-*` headers, plus baseline security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`) that preserve CORS preflight handling and PNG chart streaming ([#32](https://github.com/Atongers/ScoutLens/issues/32), [#37](https://github.com/Atongers/ScoutLens/pull/37)).
- **API-Football Retry/Backoff, Cache TTL & Stale-Cache Fallback**: Added bounded exponential backoff with jitter and `Retry-After` handling for transient `429`/`5xx`/transport failures, differentiated cache TTLs (`86400s` active / `2592000s` completed seasons), and stale-cache fallback (`reliability.is_stale`) prioritized over static fixtures when cached data exists ([#33](https://github.com/Atongers/ScoutLens/issues/33), [#40](https://github.com/Atongers/ScoutLens/pull/40)).
- **Storage Repository Abstraction & Optional PostgreSQL Adapter**: Extracted `CacheRepositoryProtocol`, hardened `SQLiteCacheRepository` with `WAL` mode, `busy_timeout=5000`, and `foreign_keys=ON`, added `create_cache_repository()` factory, and added optional `PostgresCacheRepository` (`DATABASE_URL`, `scoutlens-backend[postgres]`) ([#34](https://github.com/Atongers/ScoutLens/issues/34), [#41](https://github.com/Atongers/ScoutLens/pull/41)).
- **Docker & Docker Compose Containerization**: Added multi-stage non-root `backend/Dockerfile`, Nginx-served `frontend/Dockerfile` (`frontend/nginx.conf`), and `docker-compose.yml` defaulting to offline `fixture` mode with an optional `--profile postgres` database service ([#35](https://github.com/Atongers/ScoutLens/issues/35), [#39](https://github.com/Atongers/ScoutLens/pull/39)).
- **Phase 5 E2E Reliability Suite, Deployment Guide & Docs Sync**: Added offline `tests/e2e/test_v040_reliability.py`, authored `docs/deployment.md`, and synchronized `docs/architecture.md`, `README.md`, `CONTRIBUTING.md`, and `CHANGELOG.md` ([#36](https://github.com/Atongers/ScoutLens/issues/36)).

## [0.3.0] - 2026-12-06

### Added
- **ML Feature Engineering & Scaling Pipeline**: Added `scikit-learn` feature matrix builder supporting `StandardScaler` and `RobustScaler`, `0`-minute exclusion, and explicit pre-imputation coverage tracking ([#23](https://github.com/Atongers/ScoutLens/issues/23)).
- **Cosine Similarity & KNN Engine**: Added `NearestNeighbors` cosine peer matching within `(league_id, season, position_group)` cohorts with shared traits, key differences, and small-sample caveats ([#24](https://github.com/Atongers/ScoutLens/issues/24)).
- **K-Means Role Archetype Clustering**: Added deterministic `KMeans` role clustering with Silhouette & Davies-Bouldin validation metrics, 2D PCA coordinates, and football archetype labels ([#25](https://github.com/Atongers/ScoutLens/issues/25)).
- **FastAPI Similarity & Cluster Endpoints**: Added `GET /api/players/{player_id}/similar` and `GET /api/players/{player_id}/cluster` with typed Pydantic v2 contracts ([#26](https://github.com/Atongers/ScoutLens/issues/26)).
- **Similar Players & Role Archetype Panel**: Added interactive `SimilarPlayersPanel` to the React dashboard with clickable peer cards and playing-style badges ([#27](https://github.com/Atongers/ScoutLens/issues/27)).
- **Tests, Model Card & Security Policy**: Added offline ML unit/API/E2E tests, `docs/model-card-v0.3.md`, Phase 4 methodology docs ([#28](https://github.com/Atongers/ScoutLens/issues/28)), and `SECURITY.md`.

## [0.2.0] - 2026-12-04

### Added
- **Hidden Gem Score v0.1 (`v0.1-no-market`)**: Transparent, rule-based scouting score combining role-weighted Performance, Efficiency, and Development components without guessed market values ([#16](https://github.com/Atongers/ScoutLens/issues/16), [#22](https://github.com/Atongers/ScoutLens/pull/22)).
- **Sensitivity & Sample-Size Guardrails**: Explicit `0`-minute unavailability, proportional weight re-normalization for missing components, confidence tiers (`high`, `medium`, `low`, `unavailable`), small-sample volatility notes, and `±5%` weight sensitivity analysis ([#17](https://github.com/Atongers/ScoutLens/issues/17)).
- **Hidden Gem API Contracts**: Embedded `hidden_gem` assessment inside `GET /api/players/{player_id}` and added `GET /api/players/{player_id}/hidden-gem` with sensitivity scenarios ([#18](https://github.com/Atongers/ScoutLens/issues/18)).
- **Hidden Gem Assessment Panel**: Added an interactive scouting card to the player profile UI showing overall score, signal tier, confidence level, component bars, key signals, and non-valuation disclaimers ([#19](https://github.com/Atongers/ScoutLens/issues/19)).
- **Tests & Methodology Docs**: Added offline unit, API, and E2E test coverage for Hidden Gem Score v0.1 and documented the scoring formulas in `docs/METHODOLOGY.md` ([#20](https://github.com/Atongers/ScoutLens/issues/20)).

### Fixed
- Updated repository governance E2E assertions to validate simplified Markdown issue templates.

## [0.1.1] - 2026-12-01

### Added
- **Core Technical Documentation**: Added `docs/METHODOLOGY.md`, `docs/data-source.md`, and `docs/architecture.md` covering statistical formulas, API-Football normalization, data dictionary, and system architecture ([#13](https://github.com/Atongers/ScoutLens/issues/13), [#14](https://github.com/Atongers/ScoutLens/issues/14), [#15](https://github.com/Atongers/ScoutLens/issues/15), [#21](https://github.com/Atongers/ScoutLens/pull/21)).
- **Code of Conduct**: Added `CODE_OF_CONDUCT.md` based on Contributor Covenant v2.1.

### Changed
- Simplified GitHub issue templates to Markdown and made the Pull Request template version-agnostic.
- Linked core documentation and `CODE_OF_CONDUCT.md` from `README.md` and `CONTRIBUTING.md`.

## [0.1.0] - 2026-11-29

### Added
- **La Liga Single-Player Search & Profile**: Search players across the `2025/26` and `2026/27` La Liga seasons, filter by position, and switch between separate club stints when a player transfers mid-season.
- **Clean-Room Per-90 & Peer Percentiles**: Pure Python, Pandas, and NumPy analytics comparing players against same-league, same-season position peers (`Attacker`, `Midfielder`, `Defender`, with graceful handling for `Goalkeeper` and `Unknown`).
- **Data Reliability & Sample-Size Transparency**: Strict `0` vs `—` (missing) handling, 0-minute safety without division errors, stat coverage percentages, and sample-size indicators (`0 mins`, `Very Small`, `Small`, `900+ mins`).
- **4 `mplsoccer` Scouting Charts**: Server-rendered PNG visualizations for Percentile Pizza, Per-90 Peer Radar, Multi-Season Trend, and Metric Percentile Bars.
- **Offline-First Fixtures & SQLite Caching**: Curated offline La Liga fixtures for keyless local runs and testing, plus cache-first SQLite storage for live API-Football queries.
- **React + TypeScript Dashboard**: Interactive single-player scouting UI built with React 19, TypeScript, and Vite.
- **Open-Source Scaffolding**: MIT `LICENSE`, `CONTRIBUTING.md`, `.env.example`, GitHub Issue/PR templates, and redesigned `README.md` with sample chart previews.

### Changed
- Streamlined dashboard header, removed footer clutter, and hid visual scrollbars while preserving normal scrolling.
- Replaced developer-facing labels with natural football scouting copy across search, player bio, sample overview, metrics table, and chart views.

### Fixed
- Preserved active button, category pill, and selected player card text contrast on hover.
- Ensured chart cards reset loading/error states when switching between players at the same club and season.

[Unreleased]: https://github.com/Atongers/ScoutLens/compare/v0.4.2...HEAD
[0.4.2]: https://github.com/Atongers/ScoutLens/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/Atongers/ScoutLens/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Atongers/ScoutLens/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Atongers/ScoutLens/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Atongers/ScoutLens/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Atongers/ScoutLens/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Atongers/ScoutLens/releases/tag/v0.1.0
