import type { PositionGroup, ReliabilityMetadata } from "../types/scoutlens";
import {
  describeValidationWarning,
  formatCompleteness,
  formatFieldName,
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
      aria-label="Sample and Data Overview"
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">Sample &amp; Data Overview</h3>
          <p className="panel__caption">
            Minutes played, stat coverage, and peer comparison context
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
          <strong>Sample Size Note:</strong> {reliability.small_sample_warning}
        </div>
      )}

      <dl className="reliability-grid">
        <div className="reliability-stat">
          <dt>Data Source</dt>
          <dd>
            <span className="pill pill--info">
              {getSourceLabel(reliability.source)}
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
          <dt>Stat Coverage</dt>
          <dd className="tabular-nums">
            {formatCompleteness(reliability.completeness_ratio)}
          </dd>
        </div>

        <div className="reliability-stat">
          <dt>Compared Against</dt>
          <dd className="tabular-nums">
            {reliability.peer_group_size} {positionGroup}
            {reliability.peer_group_size === 1 ? "" : "s"}
          </dd>
        </div>

        <div className="reliability-stat reliability-stat--wide">
          <dt>Last Updated</dt>
          <dd className="tabular-nums" title={reliability.fetched_at}>
            {formatTimestampUtc(reliability.fetched_at)}
          </dd>
        </div>
      </dl>

      {reliability.validation_warnings.length > 0 && (
        <div className="reliability-warnings">
          <h4 className="reliability-subhead">
            Data Notes ({reliability.validation_warnings.length})
          </h4>
          <ul className="warning-list">
            {reliability.validation_warnings.map((code) => (
              <li key={code} className="warning-list__item">
                <span>{describeValidationWarning(code)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <details className="missing-fields-details">
        <summary className="missing-fields-summary">
          Unavailable Stats ({reliability.missing_fields.length})
        </summary>
        {reliability.missing_fields.length === 0 ? (
          <p className="missing-fields-empty">
            All tracked stats are available for this season.
          </p>
        ) : (
          <ul className="missing-fields-chips">
            {reliability.missing_fields.map((field) => (
              <li key={field} className="chip">
                {formatFieldName(field)}
              </li>
            ))}
          </ul>
        )}
      </details>
    </section>
  );
}
