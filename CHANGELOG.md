# Changelog

All notable changes to **ScoutLens** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Released]

## [0.1.1] - 2026-12-01

### Added
- **`docs/METHODOLOGY.md`**: Documented per-90 formulas, strict `0` vs `None` rules, sample-size tiers, peer-group mid-rank percentile math, role metric catalogs, validation invariants, and known limitations.
- **`docs/data-source.md`**: Documented API-Football v3 integration, data modes (`fixture` / `auto` / `live`), offline fixtures, unique record grain, provider quirk normalizations, and the full `NormalizedPlayerSeason` data dictionary.
- **`docs/architecture.md`**: Documented end-to-end data flow (with Mermaid diagram), backend/frontend module boundaries, SQLite schema and indexes, and headless `mplsoccer` rendering safeguards.

### Changed
- Linked `docs/METHODOLOGY.md`, `docs/data-source.md`, and `docs/architecture.md` from `README.md`.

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

[Unreleased]: https://github.com/Atongers/ScoutLens/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/Atongers/ScoutLens/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Atongers/ScoutLens/releases/tag/v0.1.0
