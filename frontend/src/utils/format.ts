import type {
  DataMode,
  DataSourceLiteral,
  HiddenGemConfidence,
  HiddenGemSignalTier,
  SampleTier,
} from "../types/scoutlens";

/**
 * Strict missing check: 0 / 0.0 is valid observed data and NEVER treated as missing.
 */
export function isMissingValue(value: number | null | undefined): value is null | undefined {
  return value === null || value === undefined || !Number.isFinite(value);
}

/**
 * Formats integer counts (minutes, appearances, age). Preserves 0 as "0".
 */
export function formatInteger(value: number | null | undefined, suffix = ""): string {
  if (isMissingValue(value)) {
    return "—";
  }
  return `${Math.trunc(value)}${suffix}`;
}

/**
 * Formats raw statistic values according to metric unit.
 * Preserves observed 0 / 0.0 as "0" / "0.00" / "0%", and renders null/NaN as "—".
 */
export function formatRawStat(value: number | null | undefined, unit = ""): string {
  if (isMissingValue(value)) {
    return "—";
  }
  if (unit === "rating") {
    return value.toFixed(2);
  }
  if (unit === "%") {
    return Number.isInteger(value) ? `${value}%` : `${value.toFixed(1)}%`;
  }
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}

/**
 * Formats per-90 rates and peer medians to 2 decimal places. Preserves 0.0 as "0.00".
 */
export function formatPer90(value: number | null | undefined): string {
  if (isMissingValue(value)) {
    return "—";
  }
  return value.toFixed(2);
}

/**
 * Formats peer-group percentiles [0.0, 100.0] to 1 decimal place. Preserves 0.0 as "0.0".
 */
export function formatPercentile(value: number | null | undefined): string {
  if (isMissingValue(value)) {
    return "—";
  }
  return value.toFixed(1);
}

export function formatCompleteness(ratio: number | null | undefined): string {
  if (isMissingValue(ratio)) {
    return "—";
  }
  return `${Math.round(ratio * 100)}%`;
}

export function formatSeasonLabel(year: number): string {
  const nextYearShort = String(year + 1).slice(-2);
  return `${year}/${nextYearShort}`;
}

export function formatTimestampUtc(isoString: string): string {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return isoString;
  }
  return parsed.toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
}

export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) {
    return "SL";
  }
  if (parts.length === 1) {
    return (parts[0] ?? "SL").slice(0, 2).toUpperCase();
  }
  const first = parts[0]?.[0] ?? "";
  const last = parts[parts.length - 1]?.[0] ?? "";
  return `${first}${last}`.toUpperCase() || "SL";
}

export function getSampleTierMeta(tier: SampleTier): {
  label: string;
  tone: "danger" | "warning" | "caution" | "success";
} {
  switch (tier) {
    case "zero_minutes":
      return { label: "0 mins", tone: "danger" };
    case "very_small_sample":
      return { label: "Very Small (<450')", tone: "warning" };
    case "small_sample":
      return { label: "Small (450–899')", tone: "caution" };
    case "sufficient":
      return { label: "900+ mins", tone: "success" };
  }
}

export function getSourceLabel(source: DataSourceLiteral): string {
  switch (source) {
    case "local-fixture":
      return "Sample Dataset";
    case "sqlite-cache":
      return "La Liga Stats";
    case "api-football":
      return "La Liga Stats";
    case "soccerdata":
      return "SoccerData (FBref/Understat)";
  }
}

const FIELD_LABELS: Record<string, string> = {
  appearances: "Appearances",
  lineups: "Starts",
  minutes: "Minutes",
  rating: "Match Rating",
  shots_total: "Shots",
  shots_on: "Shots on Target",
  goals_total: "Goals",
  goals_conceded: "Goals Conceded",
  assists: "Assists",
  saves: "Saves",
  passes_total: "Total Passes",
  passes_key: "Key Passes",
  passes_accuracy: "Pass Accuracy",
  tackles_total: "Tackles",
  tackles_blocks: "Blocks",
  tackles_interceptions: "Interceptions",
  duels_total: "Total Duels",
  duels_won: "Duels Won",
  dribbles_attempts: "Dribble Attempts",
  dribbles_success: "Successful Dribbles",
  dribbles_past: "Dribbled Past",
  fouls_drawn: "Fouls Drawn",
  fouls_committed: "Fouls Committed",
  cards_yellow: "Yellow Cards",
  cards_yellowred: "Second Yellows",
  cards_red: "Red Cards",
  penalty_won: "Penalties Won",
  penalty_committed: "Penalties Conceded",
  penalty_scored: "Penalties Scored",
  penalty_missed: "Penalties Missed",
  penalty_saved: "Penalties Saved",
  xg: "Expected Goals (xG)",
  npxg: "Non-Penalty xG (npxG)",
  xa: "Expected Assists (xA)",
};

export function formatFieldName(field: string): string {
  const mapped = FIELD_LABELS[field];
  if (mapped) {
    return mapped;
  }
  return field
    .split("_")
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function getModeLabel(mode: DataMode): string {
  switch (mode) {
    case "fixture":
      return "Sample Data";
    case "live":
      return "Live Data";
    case "auto":
      return "Auto";
    case "soccerdata":
      return "SoccerData";
  }
}

export function describeValidationWarning(code: string): string {
  if (code === "peer_group_single_player") {
    return "Only 1 active player in this league, season, and position group.";
  }
  if (code === "small_peer_group") {
    return "Small comparison group (<5 active players); percentiles may be less granular.";
  }
  if (code === "unknown_position_cohort" || code.startsWith("unknown_position:")) {
    return "Player position is unmapped; peer comparison is limited.";
  }
  if (code === "zero_minutes_with_appearances") {
    return "Appearances recorded with 0 minutes played.";
  }
  if (code === "activity_with_zero_minutes") {
    return "Match actions recorded while minutes are 0 or unreported.";
  }
  if (code.startsWith("inconsistent_")) {
    return "A reported sub-stat exceeds its parent total in the source data.";
  }
  if (code.startsWith("negative_value:")) {
    return "A negative stat value was flagged in the source data.";
  }
  if (code.startsWith("out_of_range:")) {
    return "A percentage or rating value fell outside expected bounds.";
  }
  if (code.startsWith("duplicate_grain:")) {
    return "Duplicate season entries were merged automatically.";
  }
  if (code.startsWith("stale_cache_fallback:")) {
    return "Live stats refresh was temporarily unavailable; displaying cached season data.";
  }
  if (code.startsWith("fallback_to_fixture:")) {
    return "Live stats provider was unavailable; displaying offline sample dataset.";
  }
  return "Minor data consistency note on this season record.";
}

export function getPercentileTone(percentile: number | null | undefined): string {
  if (isMissingValue(percentile)) {
    return "muted";
  }
  if (percentile >= 75) {
    return "high";
  }
  if (percentile >= 40) {
    return "mid";
  }
  return "low";
}

export function getSignalTierMeta(tier: HiddenGemSignalTier): {
  label: string;
  tone: "success" | "info" | "neutral" | "danger";
} {
  switch (tier) {
    case "strong_signal":
      return { label: "Strong Scouting Signal", tone: "success" };
    case "watch_list":
      return { label: "Worth Monitoring", tone: "info" };
    case "neutral":
      return { label: "Baseline / Developing", tone: "neutral" };
    case "unavailable":
      return { label: "Unavailable", tone: "danger" };
  }
}

export function getConfidenceMeta(confidence: HiddenGemConfidence): {
  label: string;
  tone: "success" | "caution" | "warning" | "neutral";
} {
  switch (confidence) {
    case "high":
      return { label: "High Confidence", tone: "success" };
    case "medium":
      return { label: "Moderate Confidence", tone: "caution" };
    case "low":
      return { label: "Low Confidence", tone: "warning" };
    case "unavailable":
      return { label: "No Score", tone: "neutral" };
  }
}

export function formatWeightPercent(weight: number): string {
  return `${Math.round(weight * 100)}%`;
}
