# Contributing to ScoutLens

Thank you for your interest in contributing to **ScoutLens**! Please review our active project scope, clean-room analytics rules, and offline verification requirements before opening an issue or pull request.

By participating in this project, you agree to abide by our [Code of Conduct](CODE_OF_CONDUCT.md).

---

## 1. Scope & Issue First

- **Delivered Platform Capabilities (`v0.1.0`–`v0.4.0`, Phases 0–5)**:
  - La Liga (`league_id=140`) `2025` & `2026` single-player search, transfer-stint separation, and full profile view.
  - Clean-room per-90 & peer-group percentiles, strict `0` vs `None` (`—`) handling, `0`-minute safety, and `mplsoccer` visualizations (`pizza`, `radar`, `trend`, `bars`).
  - Rule-based Hidden Gem Score v0.1 (`v0.1-no-market`) with `±5%` sensitivity analysis, plus Cosine/KNN peer similarity and K-Means role archetype clustering.
  - Engineering reliability: ASGI rate limiting & security headers, secret-redacting structured logging & `X-Request-ID` tracing, `/api/health` observability, retry/backoff & differentiated season cache TTL with stale-cache fallback, `CacheRepositoryProtocol` (SQLite WAL / optional PostgreSQL), Docker Compose, and GitHub Actions CI.
- **Deferred Roadmap Features (Post-Phase 5)**: AI narrative assistant (Phase 6), market value prediction, live match center, fantasy/betting tools, and CV/tracking pipelines remain deferred unless scoped under an approved roadmap issue.
- **Open an Issue First**: Use the templates in `.github/ISSUE_TEMPLATE/` (`bug_report.md` or `feature_request.md`) to discuss new features or major changes before writing code.

---

## 2. Local Setup & Offline Development

You do **not** need a live API-Football key to develop or test ScoutLens:

- Set `SCOUTLENS_DATA_MODE=fixture` (or run without `API_KEY` in `auto` mode) to use the local sample fixtures in `backend/fixtures/`.
- If you copy `.env.example` to `.env` for live testing, **never** commit `.env` or expose `API_KEY`, `DATABASE_URL`, or `x-apisports-key` in logs, screenshots, issues, or PRs.
- Document any new non-secret configuration variables in `.env.example` and [`docs/deployment.md`](docs/deployment.md).

---

## 3. Code & Analytics Integrity Standards

1. **Clean-Room Analytics (Strict Requirement)**:
   - Core analytics logic — per-90 math, peer-group mid-rank percentiles, schema/consistency validation, Hidden Gem scoring, and reliability metadata — must be original in-repo implementations using Python, Pandas, NumPy, and `scikit-learn` (for ML similarity/clustering).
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

## 4. Testing & CI Expectations

Every pull request runs automated GitHub Actions CI (`.github/workflows/ci.yml`) across three jobs (`backend-checks`, `frontend-checks`, `e2e-checks`):

- **Lint (`ruff`)**: `ruff check --config backend/pyproject.toml backend/app backend/tests tests/e2e` must pass with zero warnings.
- **Backend (`backend/tests/`)**: All `pytest` unit and integration tests **must pass offline** (`SCOUTLENS_DATA_MODE=fixture`) using `backend/fixtures/` and temporary/in-memory databases, with zero live network requests or API quota usage.
- **E2E (`tests/e2e/`)**: Full offline E2E suite must pass in `fixture` mode.
- **Frontend (`frontend/`)**: Any frontend change must pass `npx tsc --noEmit` and `npm run build` with zero errors.
- Add or update tests whenever you fix a bug or change validation, analytics, ML, caching, middleware, or API behavior.

---

## 5. Pull Request Checklist

Before submitting a PR (see `.github/PULL_REQUEST_TEMPLATE.md`), verify:

- [ ] Changes align with an open roadmap issue or approved Phase 0–5 capability.
- [ ] `ruff check --config backend/pyproject.toml backend/app backend/tests tests/e2e` passes cleanly.
- [ ] Offline `pytest` passes for `backend/tests` and `tests/e2e` with zero live API calls.
- [ ] Frontend `npx tsc --noEmit` and `npm run build` pass (if frontend code or shared contracts changed).
- [ ] `(player_id, team_id, league_id, season)` grain uniqueness and `0` vs `None` semantics are preserved.
- [ ] All core analytics/validation logic is written clean-room in Python/Pandas/NumPy (no copied OSS analytics code).
- [ ] No `.env`, API keys, DB credentials, or SQLite `.db`/`.sqlite` files are staged or committed.
- [ ] `README.md`, `CONTRIBUTING.md`, `docs/deployment.md`, or `.env.example` are updated if configuration or contracts changed.
