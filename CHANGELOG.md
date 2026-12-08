# Changelog

All notable changes to **ScoutLens** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Public API Rate Limiting & Security Headers**: Added configurable per-client-IP in-memory sliding-window rate limiting middleware returning `429` with `Retry-After` / `X-RateLimit-*` headers, plus baseline security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`) that preserve CORS preflight handling and PNG chart streaming ([#32](https://github.com/Atongers/ScoutLens/issues/32))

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

[Unreleased]: https://github.com/Atongers/ScoutLens/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Atongers/ScoutLens/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Atongers/ScoutLens/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Atongers/ScoutLens/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Atongers/ScoutLens/releases/tag/v0.1.0
