## Summary
<!-- Concise description of the change and why it is needed -->

## Related Issue
Closes #

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Documentation
- [ ] Refactor / chore
- [ ] Tests

## Verification & Integrity Checklist
- [ ] Offline `pytest` suite passes using `backend/fixtures/` (`SCOUTLENS_DATA_MODE=fixture`) with zero live API-Football calls (where applicable).
- [ ] Frontend compiles/builds (`npx tsc --noEmit` and `npm run build` in `frontend/`) if frontend files changed.
- [ ] `0` vs `None` integrity preserved (missing values stay `None`, `0` minutes yields `None` per-90 without `ZeroDivisionError`, `(player_id, team_id, league_id, season)` grain uniqueness enforced) where applicable.
- [ ] Clean-room analytics: core scoring, per-90, percentile, and validation logic written directly in-repo (no copied OSS analytics code or external scouting libraries).
- [ ] Secret & artifact hygiene: no `.env`, API keys (`API_KEY` / `x-apisports-key`), SQLite `.db`/`.sqlite` files, `.venv/`, or `dist/` committed.
- [ ] Docs, `CHANGELOG.md`, and contracts (`README.md`, `docs/`, `CONTRIBUTING.md`, `.env.example`, or schemas) updated where applicable.
