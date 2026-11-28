import type { PositionGroup, ReliabilityMetadata } from "../types/scoutlens";
import {
  describeValidationWarning,
  formatCompleteness,
  formatInteger,
  formatTimestampUtc,
  getSampleTierMeta,
  getSourceLabel,
} from "../utils/format";

interface ReliabilityPanelProps {
  reliability: ReliabilityMetadata;
  positionGroup: PositionGroup;
}

export function ReliabilityPanel({
  reliability,
  positionGroup,
}: ReliabilityPanelProps) {
  const tierMeta = getSampleTierMeta(reliability.sample_tier);

  return (
    <section
      className="panel reliability-panel"
      aria-label="Data Reliability & Provenance"
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">Data Reliability &amp; Sample Quality</h3>
          <p className="panel__caption">
            Provenance, completeness coverage, and cohort checks
          </p>
        </div>
        <span className={`pill pill--${tierMeta.tone}`}>{tierMeta.label}</span>
      </div>

      {reliability.small_sample_warning && (
        <div
          className={`alert ${
            reliability.sample_tier === "zero_minutes"
              ? "alert--danger"
              : "alert--warning"
          }`}
          role="status"
        >
          <strong>Sample Size Notice:</strong> {reliability.small_sample_warning}
        </div>
      )}

      <dl className="reliability-grid">
        <div className="reliability-stat">
          <dt>Data Source</dt>
          <dd>
            <span className="pill pill--info">
              {getSourceLabel(reliability.source)}
            </span>{" "}
            <span
              className={`pill ${
                reliability.is_cached ? "pill--success" : "pill--neutral"
              }`}
            >
              {reliability.is_cached ? "Cached" : "Fresh"}
            </span>
          </dd>
        </div>

        <div className="reliability-stat">
          <dt>Minutes Played</dt>
          <dd className="tabular-nums">
            {formatInteger(reliability.minutes_played, " mins")}
          </dd>
        </div>

        <div className="reliability-stat">
          <dt>Completeness Ratio</dt>
          <dd className="tabular-nums">
            {formatCompleteness(reliability.completeness_ratio)}
          </dd>
        </div>

        <div className="reliability-stat">
          <dt>Peer Cohort Size</dt>
          <dd className="tabular-nums">
            {reliability.peer_group_size} active {positionGroup}
            {reliability.peer_group_size === 1 ? "" : "s"}
          </dd>
        </div>

        <div className="reliability-stat reliability-stat--wide">
          <dt>Fetched At (UTC)</dt>
          <dd className="tabular-nums" title={reliability.fetched_at}>
            {formatTimestampUtc(reliability.fetched_at)}
          </dd>
        </div>
      </dl>

      {reliability.validation_warnings.length > 0 && (
        <div className="reliability-warnings">
          <h4 className="reliability-subhead">
            Validation Warnings ({reliability.validation_warnings.length})
          </h4>
          <ul className="warning-list">
            {reliability.validation_warnings.map((code) => (
              <li key={code} className="warning-list__item">
                <code className="warning-code">{code}</code>
                <span>{describeValidationWarning(code)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <details className="missing-fields-details">
        <summary className="missing-fields-summary">
          Missing Fields ({reliability.missing_fields.length})
        </summary>
        {reliability.missing_fields.length === 0 ? (
          <p className="missing-fields-empty">
            All tracked provider fields are reported (observed zeros preserved as 0).
          </p>
        ) : (
          <ul className="missing-fields-chips">
            {reliability.missing_fields.map((field) => (
              <li key={field} className="chip">
                <code>{field}</code>
              </li>
            ))}
          </ul>
        )}
      </details>
    </section>
  );
}
