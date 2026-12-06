# ScoutLens Analytical Methodology

This document defines the exact statistical formulas, peer-group rules, data-quality invariants, and methodological limitations implemented in ScoutLens (`backend/app/analytics/` and `backend/app/validation/`).

All core calculations are implemented directly in-repo using pure Python, Pandas, and NumPy. `mplsoccer` is used strictly for visual rendering.

---

## 1. Strict `0` vs `None` Semantics

ScoutLens never conflates an observed zero with an unreported statistic:

| Value               | Meaning                                | Per-90 Behavior                       | Percentile Behavior                                           | UI Rendering     |
| :------------------ | :------------------------------------- | :------------------------------------ | :------------------------------------------------------------ | :--------------- |
| `0` / `0.0`     | Observed zero event count or rate      | Computes `0.0` when `minutes > 0` | Included in peer cohort distribution                          | `0` / `0.00` |
| `None` / `null` | Missing or unreported by data provider | Returns `None`                      | Excluded from cohort denominator (`n`) and returns `None` | `—`           |

Coercing `None` to `0` (e.g., `fillna(0)` or `value or 0`) is prohibited across ingestion, storage, validation, and analytics.

---

## 2. Per-90 Normalization

Count metrics are normalized to a 90-minute match equivalent (`backend/app/analytics/per90.py`):

$$
\text{per\_90} = \text{round}\!\left(\frac{\text{stat}}{\text{minutes}} \times 90.0,\; 4\right)
$$

### Guardrails

- Computed **only** when `stat` and `minutes` are finite real numbers (`bool`, `NaN`, and `±Inf` are rejected) and `minutes > 0`.
- If `minutes is None`, `minutes <= 0`, or `stat is None`, `per_90` returns `None` (never raises `ZeroDivisionError` and never emits `NaN` or `Infinity`).
- **Rate metrics** (`is_rate = True`, namely `passes_accuracy` in `%` and `rating`) are **not** divided by minutes; their comparable value is the raw reported rate (still returning `None` when `minutes <= 0` so zero-minute players never enter active peer distributions).

### Examples

- `4` assists in `1200` minutes: `round((4 / 1200) * 90.0, 4) = 0.3` (`0.30` in UI).
- `0` goals in `900` minutes: `round((0 / 900) * 90.0, 4) = 0.0` (`0.00` in UI).
- `0` minutes played: `per_90 = None`, `percentile = None` (`—` in UI).

---

## 3. Sample-Size Tiers & Warnings

ScoutLens does **not** filter out low-minute or 0-minute players from search. Instead, every `(player_id, team_id, league_id, season)` record is assigned a `sample_tier` (`backend/app/validation/rules.py`):

| `sample_tier`       | Condition (Default Thresholds)          | Per-90 & Percentiles   | Warning Behavior                                     |
| :-------------------- | :-------------------------------------- | :--------------------- | :--------------------------------------------------- |
| `zero_minutes`      | `minutes is None` or `minutes <= 0` | Unavailable (`None`) | Explicit 0-minute warning + fallback chart cards     |
| `very_small_sample` | `1 <= minutes < 450`                  | Computed               | High-volatility warning surfaced in profile & charts |
| `small_sample`      | `450 <= minutes < 900`                | Computed               | Caution warning surfaced in profile & charts         |
| `sufficient`        | `minutes >= 900`                      | Computed               | No small-sample warning (`None`)                   |

Thresholds are configurable via `SCOUTLENS_VERY_SMALL_SAMPLE_MINUTES` (default `450`) and `SCOUTLENS_SMALL_SAMPLE_MINUTES` (default `900`), validated so that `very_small_sample_minutes < small_sample_minutes`.

---

## 4. Peer-Group Partitioning & Mid-Rank Percentiles

### Cohort Partitioning

Peer cohorts are strictly partitioned by:

```text
(league_id, season, position_group)  WHERE  minutes > 0
```

- Core MVP outfield cohorts: `Attacker`, `Midfielder`, `Defender`.
- `Goalkeeper` and `Unknown` roles are isolated into their own cohorts with explicit warning metadata (`unknown_position_cohort` for unmapped positions).
- Records from other leagues, other seasons, other position groups, or with `minutes <= 0` are excluded before ranking.

### Mid-Rank Percentile Formula

For a valid target value $v$ and the finite, non-`None` cohort values $C$ of size $n = |C|$ (`backend/app/analytics/percentiles.py`):

$$
\text{base\_pct} = \frac{|\{x \in C : x < v\}| + 0.5 \cdot |\{x \in C : x = v\}|}{n} \times 100.0
$$

- **Inversion (`lower_is_better = True`)**: For discipline and defensive-concession metrics (`fouls_committed`, `cards_yellow`, `dribbles_past`, `goals_conceded`), higher percentiles still represent better performance:

$$
\text{percentile} = 100.0 - \text{base\_pct}
$$

- **Edge cases**:
  - $n = 0$ or $v$ is `None` $\rightarrow$ `None`.
  - $n = 1$ (single-player cohort) $\rightarrow$ `50.0` (flagged via `peer_group_single_player` warning).
  - Small cohort ($1 < n < 5$) $\rightarrow$ computed normally and flagged via `small_peer_group` warning.
  - All outputs are clamped to $[0.0, 100.0]$ and rounded to 2 decimal places.
- **Peer Median**: `np.median(C)` over non-`None` cohort values, rounded to 4 decimal places (`None` for rate metrics in `peer_median_per_90`).

---

## 5. Role-Specific Metric Catalog

Each `position_group` evaluates a curated set of metrics (`backend/app/analytics/metrics.py`), where `in_wheel = True` selects the primary metrics rendered on the Pizza and Radar charts:

| Position Group       | Primary Wheel Metrics (`in_wheel = True`)                                                                                            | Additional Breakdown Metrics                                                         |
| :------------------- | :------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------- |
| **Attacker**   | Goals, Assists, Shots, Shots on Target, Key Passes, Successful Dribbles, Pass Accuracy (`%`), Fouls Committed *(low=good)*         | Fouls Drawn, Duels Won, Yellow Cards *(low=good)*, Match Rating                    |
| **Midfielder** | Goals, Assists, Key Passes, Passes, Pass Accuracy (`%`), Successful Dribbles, Tackles, Interceptions                                 | Duels Won, Fouls Committed *(low=good)*, Yellow Cards *(low=good)*, Match Rating |
| **Defender**   | Tackles, Interceptions, Blocks, Duels Won, Dribbled Past *(low=good)*, Passes, Pass Accuracy (`%`), Fouls Committed *(low=good)* | Key Passes, Assists, Yellow Cards *(low=good)*, Match Rating                       |
| **Goalkeeper** | Saves, Goals Conceded *(low=good)*, Penalties Saved, Passes, Pass Accuracy (`%`), Duels Won, Match Rating                          | Fouls Drawn, Yellow Cards *(low=good)*                                             |
| **Unknown**    | Goals, Assists, Shots, Passes, Pass Accuracy (`%`), Tackles, Duels Won, Fouls Committed *(low=good)*                               | Yellow Cards *(low=good)*, Match Rating                                            |

---

## 6. Data Validation & Consistency Invariants

During ingestion (`backend/app/validation/rules.py`), every record is checked against domain invariants:

1. **Non-negativity**: Any negative value on the 34 tracked stat fields emits `negative_value:<field>` and nullifies the invalid field so per-90 rates are never negative.
2. **Domain bounds**: `passes_accuracy` must be in `[0, 100]` (`out_of_range:passes_accuracy`); `rating` must be in `[0, 10]` (`out_of_range:rating`). Out-of-range values are nullified.
3. **Relational consistency** (flagged in `validation_warnings`):
   - `shots_on <= shots_total`
   - `duels_won <= duels_total`
   - `dribbles_success <= dribbles_attempts`
   - `penalty_scored <= goals_total`
   - `lineups <= appearances`
   - `zero_minutes_with_appearances` (`appearances > 0` when `minutes` is `0` or `None`)
   - `activity_with_zero_minutes` (positive goals, assists, or shots when `minutes` is `0` or `None`)
4. **Completeness Ratio**: Computed across all 34 `TRACKED_STAT_FIELDS` as `(34 - len(missing_fields)) / 34`, counting only `None` as missing.

---

## 7. Known Limitations & Ethical Use

- **Small-sample volatility**: Per-90 rates for players with few minutes can spike dramatically; always read percentiles alongside `minutes_played` and `sample_tier`.
- **Possession & tactical bias**: Defensive volume stats (tackles, interceptions) are influenced by team possession and tactical role; ScoutLens v0.1 does not apply possession adjustment.
- **League & role context**: Peer percentiles are strictly intra-league and intra-season (La Liga `2025/26` and `2026/27`). Cross-league equivalence is not claimed.
- **Decision-support only**: ScoutLens outputs descriptive statistical comparisons—never deterministic career predictions, psychological inferences, or automated transfer recommendations.

---

## 8. Hidden Gem Score v0.1 (`v0.1-no-market`)

Implemented in `backend/app/analytics/hidden_gem.py` using pure Python and NumPy without external scoring libraries or guessed market values.

### Component Structure & Role Weights
Because validated market valuation data is not ingested in v0.2.0 (`market_value_included = False`), the composite score blends three transparent components:

| Position Group | Performance | Efficiency | Development |
| :--- | :---: | :---: | :---: |
| **Attacker / Midfielder / Defender / Unknown** | `55%` | `25%` | `20%` |
| **Goalkeeper** | `60%` | `25%` | `15%` |

1. **Performance**: Weighted average of position-relevant peer-group percentiles (e.g., goals, shots on target, key passes, and dribbles for Attackers; tackles, interceptions, blocks, duels won, and dribbled-past for Defenders). Requires at least 2 non-`None` metrics.
2. **Efficiency**: Peer-group percentile average across derived conversion/accuracy ratios (`goal_conversion`, `shot_accuracy`, `dribble_success_rate`, `duel_win_rate`, `passes_accuracy`) and `rating`, preserving `0` numerators as `0.0%` and returning `None` when denominators are `0` or missing.
3. **Development**: Combines an age-upside curve (shifted `+2` years for Goalkeepers) with cross-season performance progression (`50.0 + (perf_current - perf_prior) * 1.5`, clamped to `[0, 100]`) at `60%` age / `40%` trend when a prior active season is cached, or falls back to age-only with an explicit notice.

If one component is unavailable, remaining active component weights are proportionally re-normalized to `100%`. Players with `0` minutes or fewer than 2 available components return `score = None` (`signal_tier = "unavailable"`).

### Signal Bands, Confidence & Sensitivity Checks
- **Signal Tiers**: `strong_signal` (`80.0–100.0`), `watch_list` (`65.0–79.9`), `neutral` (`0.0–64.9`), `unavailable` (`None`).
- **Confidence Tiers**: `low` when `minutes < 450`, `peer_group_size < 5`, or `completeness_ratio < 0.55`; `medium` when `450 <= minutes < 900`, `completeness_ratio < 0.75`, or `< 3` active components; `high` otherwise.
- **Weight Sensitivity**: `GET /api/players/{player_id}/hidden-gem` perturbs each active component weight by `±5%` (configurable via `delta`) and reports `min_score`, `max_score`, `max_abs_delta`, and `tier_stable`.

---

## 9. Player Similarity & Role Clustering (`v0.3.0`)

Implemented in `backend/app/ml/` using `scikit-learn` (`SimpleImputer`, `StandardScaler`, `RobustScaler`, `NearestNeighbors`, `KMeans`, and `PCA`), strictly partitioned by `(league_id, season, position_group)` across active players (`minutes > 0`).

### Feature Matrix & Null Handling
1. Extracts comparable values (`per_90` for count metrics, raw rate for `passes_accuracy` and `rating`) across all role metrics (`backend/app/ml/features.py`), preserving `0` vs `None`.
2. Excludes `0`-minute players and drops any metric that is `None` for all active cohort members.
3. Records each player's pre-imputation `feature_coverage` and `imputed_fields` explicitly before applying cohort-median imputation (`SimpleImputer(strategy="median")`) strictly inside the ML matrix (raw database records and UI tables remain `None` / `—`).
4. Scales features using `StandardScaler` by default (or `RobustScaler` when `scaler=robust`), guarding zero-variance columns cleanly to `0.0`.

### Cosine Similarity & KNN (`backend/app/ml/similarity.py`)
- Uses `NearestNeighbors(metric="cosine", algorithm="brute")` on scaled vectors, excluding the target player stint itself.
- Similarity score is mapped from cosine similarity $s \in [-1, 1]$ to $[0, 100]$:

$$\text{similarity\_score} = \frac{s + 1.0}{2.0} \times 100.0$$

- Surfaces up to 3 shared traits (smallest $|z_{\text{target}} - z_{\text{peer}}|$) and up to 2 key differences ($|z_{\text{target}} - z_{\text{peer}}| \ge 0.35$).

### K-Means Role Archetypes (`backend/app/ml/clustering.py`)
- Requires at least `4` active players and `3` distinct feature profiles in the cohort (`available = False` for smaller cohorts such as `Goalkeeper` fixtures with $n=2$).
- Evaluates $k \in [2, \min(4, n-1)]$ with `KMeans(random_state=42, n_init=10)` and selects $k$ maximizing `silhouette_score` alongside `davies_bouldin_score`.
- Derives football-domain archetype labels from positive centroid z-scores and computes optional 2D `PCA` coordinates.
- **Caveats**: Cosine similarity measures directional style alignment rather than equal quality or market value; small-sample players (`< 900` mins) and small cohorts (`< 15` peers) carry explicit caveats. See [Model Card v0.3](model-card-v0.3.md).
