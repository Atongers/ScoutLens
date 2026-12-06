# Model Card — ScoutLens Phase 4 Similarity & Role Clustering (`v0.3.0`)

## 1. Model Overview
- **Components**:
  1. **Cosine / KNN Similar-Player Retrieval** (`sklearn.neighbors.NearestNeighbors`, `metric="cosine"`)
  2. **Unsupervised Role Archetype Clustering** (`sklearn.cluster.KMeans`, `random_state=42`, `n_init=10`, plus `PCA(n_components=2)` projection)
- **Intended Use**: Exploratory scouting support to surface players with statistically similar role profiles within the same `(league_id, season, position_group)` cohort.
- **Out of Scope**: Cross-league transfer equivalence, market valuation, injury/psychological inference, or deterministic recruitment recommendations.

---

## 2. Data & Feature Pipeline
- **Cohort Partitioning**: Strictly intra-league, intra-season, and intra-position (`Attacker`, `Midfielder`, `Defender`, `Goalkeeper`, `Unknown`) for players with `minutes > 0`.
- **Features**: Role-specific per-90 rates and rate metrics (`passes_accuracy`, `rating`) defined in `backend/app/analytics/metrics.py`.
- **Missing Value Handling**: `0` is preserved as `0.0`. Missing (`None`) metrics are tracked in `feature_coverage` and cohort-median imputed strictly within the temporary ML matrix via `SimpleImputer(strategy="median")` without altering persisted records or UI displays.
- **Scaling**: `StandardScaler` (default) or `RobustScaler` (`scaler=robust`).

---

## 3. Evaluation & Validation
- **Clustering Quality**: Candidate $k \in [2, \min(4, n-1)]$ is selected by maximizing `silhouette_score` and audited alongside `davies_bouldin_score`.
- **Offline Fixture Verification** (La Liga `2025/26` & `2026/27` curated cohorts):
  - `Attacker`, `Midfielder`, and `Defender` cohorts (`n = 6..8`) yield deterministic cluster assignments, finite `silhouette_score` in `[-1, 1]`, and `davies_bouldin_score >= 0`.
  - `Goalkeeper` cohorts (`n = 2`) cleanly report `available = False` because $n < 4$.
  - `0`-minute players cleanly report `available = False` for both similarity and clustering.

---

## 4. Known Limitations, Biases & Guardrails
- **Directional vs. Magnitude Equivalence**: Cosine similarity measures profile shape across standardized features; two players can have high cosine similarity while differing in raw volume or team strength.
- **Small Sample Volatility**: Players with `< 900` minutes (`very_small_sample` or `small_sample`) can exhibit inflated per-90 values, shifting nearest neighbors and cluster centroids; explicit caveats are attached whenever small-sample peers appear.
- **Small Cohort Sensitivity**: When a league-position cohort has `< 15` active players, K-Means boundaries and `StandardScaler` means/variances can shift noticeably as additional players are ingested.
- **Possession & Role Context**: Volume metrics are not adjusted for team possession or tactical system.
