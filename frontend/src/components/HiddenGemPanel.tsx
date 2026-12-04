import type { HiddenGemAssessment } from "../types/scoutlens";
import {
  formatCompleteness,
  formatPercentile,
  formatWeightPercent,
  getConfidenceMeta,
  getPercentileTone,
  getSignalTierMeta,
  isMissingValue,
} from "../utils/format";

interface HiddenGemPanelProps {
  assessment: HiddenGemAssessment;
  leagueName: string;
}

export function HiddenGemPanel({
  assessment,
  leagueName,
}: HiddenGemPanelProps) {
  const signalMeta = getSignalTierMeta(assessment.signal_tier);
  const confidenceMeta = getConfidenceMeta(assessment.confidence);
  const scoreAvailable = !isMissingValue(assessment.score);

  return (
    <section
      className="panel hidden-gem-panel"
      aria-label="Hidden Gem Assessment"
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">Hidden Gem Assessment</h3>
          <p className="panel__caption">
            Rule-based scouting signal across performance, efficiency, and age
            progression
          </p>
        </div>

        <div className="hidden-gem-badges">
          <span className={`pill pill--${signalMeta.tone}`}>
            {assessment.signal_label || signalMeta.label}
          </span>
          <span className={`pill pill--${confidenceMeta.tone}`}>
            {confidenceMeta.label}
          </span>
        </div>
      </div>

      <div className="hidden-gem-hero">
        <div className="hidden-gem-score-box">
          <span className="hidden-gem-score-label">Scouting Score</span>
          <div className="hidden-gem-score-value tabular-nums">
            {scoreAvailable ? formatPercentile(assessment.score) : "—"}
            {scoreAvailable && <span className="hidden-gem-score-max">/100</span>}
          </div>
        </div>

        <div className="hidden-gem-context">
          <span>
            {leagueName} {assessment.position_group}s ·{" "}
            {formatCompleteness(assessment.data_coverage)} stat coverage
          </span>
          <span className="hidden-gem-market-note">
            Market valuation not included — performance, efficiency &amp;
            progression only
          </span>
        </div>
      </div>

      {assessment.warnings.length > 0 && (
        <div
          className={`alert ${
            scoreAvailable ? "alert--warning" : "alert--danger"
          }`}
          role="status"
        >
          <div>
            <strong>Assessment Notes:</strong>
            <ul className="hidden-gem-notes-list">
              {assessment.warnings.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="hidden-gem-components">
        {assessment.components.map((component) => {
          const scoreVal = isMissingValue(component.score)
            ? null
            : component.score;
          const tone = getPercentileTone(scoreVal);
          const barWidth =
            scoreVal !== null ? Math.max(0, Math.min(100, scoreVal)) : 0;

          return (
            <div key={component.key} className="hidden-gem-component-row">
              <div className="hidden-gem-component-top">
                <div className="hidden-gem-component-title">
                  <span className="hidden-gem-component-name">
                    {component.label}
                  </span>
                  <span className="pill pill--subtle">
                    {component.available
                      ? `${formatWeightPercent(component.effective_weight)} weight`
                      : "Not used"}
                  </span>
                </div>
                <span className="hidden-gem-component-score tabular-nums">
                  {scoreVal !== null ? formatPercentile(scoreVal) : "—"}
                </span>
              </div>

              <div className="hidden-gem-bar-track" aria-hidden="true">
                {scoreVal !== null && (
                  <div
                    className={`hidden-gem-bar-fill hidden-gem-bar-fill--${tone}`}
                    style={{ width: `${barWidth}%` }}
                  />
                )}
              </div>

              <p className="hidden-gem-component-summary">{component.summary}</p>
            </div>
          );
        })}
      </div>

      {assessment.highlights.length > 0 && (
        <div className="hidden-gem-highlights">
          <h4 className="reliability-subhead">Key Signals</h4>
          <ul className="hidden-gem-highlights-list">
            {assessment.highlights.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      <p className="hidden-gem-disclaimer">{assessment.disclaimer}</p>
    </section>
  );
}
