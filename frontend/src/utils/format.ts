import type { DataMode, DataSourceLiteral, SampleTier } from "../types/scoutlens";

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
      return { label: "0 mins (No Per-90)", tone: "danger" };
    case "very_small_sample":
      return { label: "Very Small (<450')", tone: "warning" };
    case "small_sample":
      return { label: "Small (450–899')", tone: "caution" };
    case "sufficient":
      return { label: "Sufficient (>=900')", tone: "success" };
  }
}

export function getSourceLabel(source: DataSourceLiteral): string {
  switch (source) {
    case "local-fixture":
      return "Local Fixture";
    case "sqlite-cache":
      return "SQLite Cache";
    case "api-football":
      return "API-Football";
  }
}

export function getModeLabel(mode: DataMode): string {
  switch (mode) {
    case "fixture":
      return "Offline Fixture";
    case "live":
      return "Live API";
    case "auto":
      return "Auto (Cache-First)";
  }
}

export function describeValidationWarning(code: string): string {
  if (code === "peer_group_single_player") {
    return "Only 1 active player in this league/season/position peer cohort.";
  }
  if (code === "small_peer_group") {
    return "Small peer cohort (<5 active players); percentiles have coarse granularity.";
  }
  if (code === "unknown_position_cohort" || code.startsWith("unknown_position:")) {
    return "Player position is unmapped; cohort percentile reliability is limited.";
  }
  if (code === "zero_minutes_with_appearances") {
    return "Appearances recorded with 0 minutes played.";
  }
  if (code === "activity_with_zero_minutes") {
    return "Match actions recorded while minutes are 0 or unreported.";
  }
  if (code.startsWith("inconsistent_")) {
    return "Reported sub-stat exceeds parent total in provider payload.";
  }
  if (code.startsWith("negative_value:")) {
    return "Negative numeric value flagged in provider payload.";
  }
  if (code.startsWith("out_of_range:")) {
    return "Rate/rating value outside expected domain bounds.";
  }
  if (code.startsWith("duplicate_grain:")) {
    return "Duplicate (player, team, league, season) record merged deterministically.";
  }
  return "Data quality check flagged on provider record.";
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
