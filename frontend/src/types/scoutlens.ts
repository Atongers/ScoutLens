/**
 * 1:1 TypeScript contracts mirroring backend/app/schemas/{api,player,provider}.py.
 */

export type DataMode = "fixture" | "live" | "auto" | "soccerdata";

export type ProviderSourceLiteral = "api-football" | "local-fixture" | "soccerdata";

export type DataSourceLiteral = "api-football" | "local-fixture" | "sqlite-cache" | "soccerdata";

export type PositionGroup =
  | "Attacker"
  | "Midfielder"
  | "Defender"
  | "Goalkeeper"
  | "Unknown";

export type PositionFilter =
  | "all"
  | "Attacker"
  | "Midfielder"
  | "Defender"
  | "Goalkeeper";

export type SampleTier =
  | "zero_minutes"
  | "very_small_sample"
  | "small_sample"
  | "sufficient";

export type ChartType = "pizza" | "radar" | "trend" | "bars";

export type ExpectedMetricKey = "xg" | "npxg" | "xa";

export type HiddenGemSignalTier =
  | "strong_signal"
  | "watch_list"
  | "neutral"
  | "unavailable";

export type HiddenGemConfidence = "high" | "medium" | "low" | "unavailable";

export type ScalerKind = "standard" | "robust";

export interface HealthObservability {
  storage_backend: string;
  cache_hits: number;
  cache_misses: number;
  stale_hits: number;
  latest_ingestion_at: string | null;
  seasons_freshness: Record<string, string | null>;
}

export interface HealthResponse {
  status: "ok";
  mode: DataMode;
  cache_ready: boolean;
  version?: string;
  observability?: HealthObservability;
}

export interface SeasonSummary {
  year: number;
  label: string;
  is_current: boolean;
  cached_players: number;
}

export interface CompetitionInfo {
  league_id: number;
  league_name: string;
  country: string;
  logo: string | null;
  seasons: SeasonSummary[];
}

export interface SeasonsResponse {
  league_id: number;
  league_name: string;
  seasons: SeasonSummary[];
}

export interface PlayerSearchItem {
  player_id: number;
  name: string;
  age: number | null;
  nationality: string | null;
  photo: string | null;
  team_id: number;
  team_name: string;
  league_id: number;
  season: number;
  position_group: PositionGroup;
  minutes: number | null;
  appearances: number | null;
  sample_tier: SampleTier;
  source: DataSourceLiteral;
}

export interface PlayerSearchResponse {
  query: string;
  total: number;
  source: DataSourceLiteral;
  is_cached: boolean;
  results: PlayerSearchItem[];
}

export interface PlayerBio {
  id: number;
  name: string;
  firstname: string | null;
  lastname: string | null;
  age: number | null;
  nationality: string | null;
  height_cm: number | null;
  weight_kg: number | null;
  photo: string | null;
  injured: boolean | null;
}

export interface SeasonTeamOption {
  season: number;
  team_id: number;
  team_name: string;
  league_id: number;
  position_group: PositionGroup;
  minutes: number | null;
}

export interface ReliabilityMetadata {
  fetched_at: string;
  source: DataSourceLiteral;
  is_cached: boolean;
  is_stale?: boolean;
  completeness_ratio: number;
  missing_fields: string[];
  validation_warnings: string[];
  minutes_played: number | null;
  sample_tier: SampleTier;
  small_sample_warning: string | null;
  peer_group_size: number;
}

export interface MetricBreakdown {
  key: string;
  label: string;
  category: string;
  raw_value: number | null;
  per_90: number | null;
  percentile: number | null;
  peer_median_per_90: number | null;
  lower_is_better: boolean;
  unit: string;
}

export interface ChartDescriptor {
  chart_type: ChartType;
  title: string;
  description: string;
  url: string;
}

export interface HiddenGemComponent {
  key: "performance" | "efficiency" | "development";
  label: string;
  score: number | null;
  base_weight: number;
  effective_weight: number;
  available: boolean;
  summary: string;
}

export interface HiddenGemSensitivityScenario {
  name: string;
  weights: Record<string, number>;
  score: number;
  delta_from_baseline: number;
  signal_tier: HiddenGemSignalTier;
}

export interface HiddenGemSensitivity {
  perturbation_delta: number;
  baseline_score: number | null;
  min_score: number | null;
  max_score: number | null;
  max_abs_delta: number | null;
  tier_stable: boolean;
  scenarios: HiddenGemSensitivityScenario[];
}

export interface HiddenGemAssessment {
  version: string;
  score: number | null;
  signal_tier: HiddenGemSignalTier;
  signal_label: string;
  confidence: HiddenGemConfidence;
  market_value_included: boolean;
  position_group: PositionGroup;
  data_coverage: number;
  sample_tier: SampleTier;
  components: HiddenGemComponent[];
  highlights: string[];
  warnings: string[];
  disclaimer: string;
}

export interface HiddenGemDetailResponse {
  player_id: number;
  player_name: string;
  selected_season: number;
  selected_team_id: number;
  selected_team_name: string;
  league_id: number;
  league_name: string;
  reliability: ReliabilityMetadata;
  assessment: HiddenGemAssessment;
  sensitivity: HiddenGemSensitivity;
}

export interface PlayerProfileResponse {
  player: PlayerBio;
  selected_season: number;
  selected_team_id: number;
  selected_team_name: string;
  league_id: number;
  league_name: string;
  available_seasons: SeasonTeamOption[];
  position_group: PositionGroup;
  reliability: ReliabilityMetadata;
  hidden_gem: HiddenGemAssessment;
  metrics: MetricBreakdown[];
  available_charts: ChartDescriptor[];
}

export interface SelectedPlayerTarget {
  playerId: number;
  leagueId: number;
  season: number;
  teamId: number;
}

export interface SimilarPlayerItem {
  player_id: number;
  player_name: string;
  team_id: number;
  team_name: string;
  age: number | null;
  season: number;
  position_group: PositionGroup;
  minutes: number | null;
  sample_tier: SampleTier;
  similarity_score: number;
  cosine_similarity: number;
  shared_traits: string[];
  key_differences: string[];
}

export interface SimilarPlayersResponse {
  player_id: number;
  player_name: string;
  selected_season: number;
  selected_team_id: number;
  selected_team_name: string;
  league_id: number;
  league_name: string;
  position_group: PositionGroup;
  available: boolean;
  method: "cosine_knn";
  scaler: ScalerKind;
  cohort_size: number;
  feature_count: number;
  feature_coverage: number;
  matches: SimilarPlayerItem[];
  caveats: string[];
  unavailable_reason: string | null;
}

export interface ClusterArchetype {
  cluster_id: number;
  label: string;
  size: number;
  top_traits: string[];
  member_player_ids: number[];
}

export interface ClusterValidationSummary {
  selected_k: number;
  silhouette_score: number | null;
  davies_bouldin_score: number | null;
  candidate_scores: Record<number, number>;
}

export interface PlayerClusterResponse {
  player_id: number;
  player_name: string;
  selected_season: number;
  selected_team_id: number;
  selected_team_name: string;
  league_id: number;
  league_name: string;
  position_group: PositionGroup;
  available: boolean;
  method: "kmeans";
  scaler: ScalerKind;
  cohort_size: number;
  player_cluster_id: number | null;
  player_archetype: string | null;
  player_pca_coords: [number, number] | null;
  validation: ClusterValidationSummary | null;
  clusters: ClusterArchetype[];
  caveats: string[];
  unavailable_reason: string | null;
}
