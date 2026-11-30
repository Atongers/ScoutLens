# Contributing to ScoutLens

Thank you for your interest in contributing to **ScoutLens**! Please review our project scope, clean-room analytics rules, and verification requirements before opening an issue or pull request.

By participating in this project, you agree to abide by our [Code of Conduct](CODE_OF_CONDUCT.md).

---

## 1. Scope & Issue First

- **v0.1 MVP Scope (Phases 0–2)**: Contributions should currently target single-player search, La Liga (`league_id=140`) `2025` & `2026` seasons, ingestion/SQLite caching, validation & reliability metadata, pure per-90 & peer-group percentile analytics, `mplsoccer` visualizations (`pizza`, `radar`, `trend`, `bars`), FastAPI endpoints, and the React/TypeScript frontend.
- **Deferred Features (Post-Phase 2)**: Hidden Gem Score, ML similarity/clustering, AI narrative assistant, market value prediction, live match center, fantasy/betting tools, and CV/tracking are deferred.
- **Open an Issue First**: Use the templates in `.github/ISSUE_TEMPLATE/` (`bug_report.md` or `feature_request.md`) to discuss new features or major changes before writing code.

---

## 2. Local Setup & Offline Development

You do **not** need a live API-Football key to develop or test ScoutLens:

- Set `SCOUTLENS_DATA_MODE=fixture` (or run without `API_KEY` in `auto` mode) to use the local sample fixtures in `backend/fixtures/`.
- If you copy `.env.example` to `.env` for live testing, **never** commit `.env` or expose `API_KEY` / `x-apisports-key` in logs, screenshots, issues, or PRs.
- Document any new non-secret configuration variables in `.env.example`.

---

## 3. Code & Analytics Integrity Standards

1. **Clean-Room Analytics (Strict Requirement)**:
   - Core analytics logic — per-90 math, peer-group mid-rank percentiles, schema/consistency validation, and reliability metadata — must be original in-repo implementations using Python, Pandas, and NumPy.
   - Do **not** copy code from existing open-source football analytics projects.
   - Do **not** delegate core analytics calculations or validation rules to external scouting/analytics libraries (`mplsoccer` is strictly for rendering charts).
2. **Grain Uniqueness & `0` vs `None` Semantics**:
   - Store and deduplicate player season stats strictly at `(player_id, team_id, league_id, season)` grain (preserving separate rows for mid-season transfers across clubs).
   - Never coerce missing/`null` values to `0` (`fillna(0)` or `val or 0` is prohibited for stats). Preserve `0`/`0.0` as observed zeros and `None` as missing (`—` in UI).
3. **`0`-Minute & Small-Sample Handling**:
   - Do not silently drop `0`-minute or low-minute players during ingestion or search.
   - Return `None` for per-90 values when `minutes <= 0` or `minutes is None` (never divide by zero or emit `NaN`/`Infinity`).
   - Surface accurate `sample_tier` (`zero_minutes`, `very_small_sample`, `small_sample`, `sufficient`) and `small_sample_warning` metadata.
4. **Secret & Artifact Hygiene**:
   - Never commit `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, SQLite databases (`*.db`, `*.sqlite*`, `backend/data/`), `.venv/`, `__pycache__/`, `node_modules/`, or `frontend/dist/`.

---

## 4. Testing Expectations

- **Backend (`backend/`)**: All `pytest` unit and integration tests **must pass offline** using `backend/fixtures/` and temporary/in-memory SQLite databases, with zero live network requests or API quota usage.
- **Frontend (`frontend/`)**: Any frontend change must pass `npx tsc --noEmit` and `npm run build` with zero errors.
- Add or update tests whenever you fix a bug or change validation, analytics, caching, or API behavior.

---

## 5. Pull Request Checklist

Before submitting a PR (see `.github/PULL_REQUEST_TEMPLATE.md`), verify:

- [ ] Changes align with v0.1 MVP scope (or an approved roadmap issue).
- [ ] Offline `pytest` passes in `backend/` with zero live API calls.
- [ ] Frontend `npx tsc --noEmit` and `npm run build` pass (if frontend code was touched).
- [ ] `(player_id, team_id, league_id, season)` grain uniqueness and `0` vs `None` semantics are preserved.
- [ ] All core analytics/validation logic is written clean-room in Python/Pandas/NumPy (no copied OSS analytics code).
- [ ] No `.env`, API keys, or SQLite `.db`/`.sqlite` files are staged or committed.
- [ ] `README.md`, `CONTRIBUTING.md`, or `.env.example` are updated if configuration or contracts changed.
