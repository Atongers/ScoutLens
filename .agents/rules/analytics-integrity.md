---
trigger: always_on
description: Clean-room analytics math, 0 vs None semantics, (player_id, team_id, league_id, season) grain uniqueness, small-sample safety tiers, and chart guardrails.
---

# ScoutLens Analytics & Data Integrity Rules

## 1. Clean-Room Analytics Implementation
- Implement all core analytics logic — per-90 normalization, peer-group mid-rank percentiles, schema/consistency validation, and reliability metadata — directly in-repo using pure Python, Pandas, and NumPy.
- **NEVER** copy code from existing open-source football analytics projects.
- **NEVER** delegate core per-90, percentile, or validation calculations to external scouting/analytics libraries or frameworks (`mplsoccer` is strictly for visual rendering).

## 2. Strict `0` vs `None` Semantics
- Observed numeric zeros (`0`, `0.0`) represent real observations and **MUST** be preserved as `0` / `0.0`.
- Missing or unreported stats (`null` / absent keys) **MUST** remain `None` in Python/JSON and render as `—` in the frontend UI.
- **PROHIBITED**: `fillna(0)`, `value or 0`, or coercing `None` to `0` anywhere in ingestion, storage, validation, or analytics.

## 3. Unique Grain & Validation Consistency Rules
- Deduplicate and store records strictly at the `(player_id, team_id, league_id, season)` grain. Preserve separate rows when a player transfers mid-season across different teams in the same league and season.
- Enforce non-negativity on count/minute metrics and validate domain consistency invariants, flagging violations in `validation_warnings`:
  - `shots_on <= shots_total`
  - `duels_won <= duels_total`
  - `dribbles_success <= dribbles_attempts`
  - `goals_total >= penalty_scored`
  - `lineups <= appearances`

## 4. Per-90 Math & 0-Minute / Small-Sample Safety Tiers
- Compute `per_90 = (stat / minutes) * 90.0` **ONLY** when `stat is not None` and `minutes is not None and minutes > 0`.
- If `minutes is None or minutes <= 0` or `stat is None`, `per_90` **MUST** be `None` (never raise `ZeroDivisionError`, never emit `NaN` or `Infinity`).
- **Do NOT** filter out `0`-minute or low-minute players during ingestion or search. Instead, classify every record into one of four `sample_tier` values:
  - `zero_minutes`: `minutes is None or minutes <= 0`
  - `very_small_sample`: `1 <= minutes < 450`
  - `small_sample`: `450 <= minutes < 900`
  - `sufficient`: `minutes >= 900`
- Populate `small_sample_warning` whenever `sample_tier != "sufficient"` and emit complete `ReliabilityMetadata` (`fetched_at`, `source`, `is_cached`, `completeness_ratio`, `missing_fields`, `validation_warnings`, `minutes_played`, `sample_tier`, `small_sample_warning`, `peer_group_size`).

## 5. Peer-Group Percentile & Visualization Guardrails
- Partition peer cohorts strictly by `(league_id, season, position_group)` across core MVP groups `Attacker`, `Midfielder`, and `Defender` (handle `Goalkeeper` and `Unknown` gracefully with explicit cohort/warning metadata).
- Exclude `None` values from the peer cohort **before** ranking so missing stats never distort denominators or rank positions.
- Compute deterministic mid-rank percentiles:
  - Base formula: `(count_less + 0.5 * count_equal) / n * 100.0` (yielding `50.0` when `n == 1`).
  - Invert (`100.0 - pct` or reverse comparison) when `lower_is_better=True` (e.g., fouls committed, yellow/red cards, goals conceded).
  - Clamp outputs cleanly within `[0.0, 100.0]`.
- Guard `mplsoccer.Radar` normalization against `min_val == max_val` using a small positive epsilon so constant-value cohorts never divide by zero, and render clean fallback PNG states when a player has `0` minutes or insufficient non-`None` metrics.
