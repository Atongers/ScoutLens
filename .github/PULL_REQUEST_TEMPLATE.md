## Summary
<!-- Concise description of the change and why it is needed -->

## Related Issue
Closes #

## Scope Alignment
- [ ] v0.1 MVP (Phases 0–2: La Liga `2025`/`2026`, single-player search/profile, raw/per-90/percentiles, reliability metadata, `mplsoccer` charts)
- [ ] Approved Post-Phase 2 / Tooling / Documentation change

## Verification & Integrity Checklist
- [ ] Offline `pytest` suite passes using `backend/fixtures/` (`SCOUTLENS_DATA_MODE=fixture`) with zero live API-Football calls.
- [ ] Frontend compiles/builds (`npx tsc --noEmit` and `npm run build` in `frontend/`) if frontend files changed.
- [ ] `0` vs `None` integrity preserved (missing values stay `None`, `0` minutes yields `None` per-90 without `ZeroDivisionError`, `(player_id, team_id, league_id, season)` grain uniqueness enforced).
- [ ] Clean-room analytics: core per-90, percentile, and validation logic written directly in-repo (no copied OSS analytics code or external scouting libraries).
- [ ] Secret & artifact hygiene: no `.env`, API keys (`API_KEY` / `x-apisports-key`), SQLite `.db`/`.sqlite` files, `.venv/`, or `dist/` committed.
- [ ] Docs and contracts updated (`README.md`, `CONTRIBUTING.md`, `.env.example`, or schemas) where applicable.
