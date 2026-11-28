import { useMemo, useState } from "react";
import type { MetricBreakdown } from "../types/scoutlens";
import {
  formatPer90,
  formatPercentile,
  formatRawStat,
  getPercentileTone,
  isMissingValue,
} from "../utils/format";

const CATEGORY_ORDER = [
  "Attacking",
  "Creation",
  "Passing",
  "Progression",
  "Defending",
  "Discipline",
  "Goalkeeping",
  "Overall",
];

interface StatsBreakdownTableProps {
  metrics: MetricBreakdown[];
  minutesPlayed: number | null;
}

export function StatsBreakdownTable({
  metrics,
  minutesPlayed,
}: StatsBreakdownTableProps) {
  const [selectedCategory, setSelectedCategory] = useState<string>("All");

  const categories = useMemo(() => {
    const present = new Set(metrics.map((m) => m.category));
    const ordered = CATEGORY_ORDER.filter((cat) => present.has(cat));
    const extras = Array.from(present)
      .filter((cat) => !CATEGORY_ORDER.includes(cat))
      .sort();
    return ["All", ...ordered, ...extras];
  }, [metrics]);

  const activeCategory = categories.includes(selectedCategory)
    ? selectedCategory
    : "All";

  const visibleMetrics = useMemo(() => {
    if (activeCategory === "All") {
      return metrics;
    }
    return metrics.filter((m) => m.category === activeCategory);
  }, [metrics, activeCategory]);

  const isZeroMinuteStint = isMissingValue(minutesPlayed) || minutesPlayed <= 0;

  return (
    <section
      className="panel stats-panel"
      aria-label="Raw, Per-90 and Percentile Statistics"
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">Performance Metrics Breakdown</h3>
          <p className="panel__caption">
            Observed zeros render as <code>0</code> / <code>0.00</code>; missing or
            unavailable values render as <code>—</code>.
          </p>
        </div>
        {isZeroMinuteStint && (
          <span className="pill pill--danger">
            0 mins: Per-90 &amp; Percentiles Unavailable
          </span>
        )}
      </div>

      <div
        className="category-pills"
        role="group"
        aria-label="Filter metrics by category"
      >
        {categories.map((category) => (
          <button
            key={category}
            type="button"
            className={`category-pill ${
              activeCategory === category ? "category-pill--active" : ""
            }`}
            aria-pressed={activeCategory === category}
            onClick={() => setSelectedCategory(category)}
          >
            {category}
          </button>
        ))}
      </div>

      <div className="table-scroll">
        <table className="stats-table">
          <thead>
            <tr>
              <th scope="col">Metric</th>
              <th scope="col">Category</th>
              <th scope="col" className="num-col">
                Raw Value
              </th>
              <th scope="col" className="num-col">
                Per 90
              </th>
              <th scope="col" className="num-col">
                Peer Median /90
              </th>
              <th scope="col" className="pct-col">
                Peer Percentile
              </th>
            </tr>
          </thead>
          <tbody>
            {visibleMetrics.map((metric) => {
              const isRateMetric = metric.unit === "%" || metric.unit === "rating";
              const pctTone = getPercentileTone(metric.percentile);
              const pctWidth = isMissingValue(metric.percentile)
                ? 0
                : Math.max(0, Math.min(100, metric.percentile));

              return (
                <tr key={metric.key}>
                  <td>
                    <div className="metric-name-cell">
                      <span className="metric-label">{metric.label}</span>
                      <div className="metric-tags">
                        {isRateMetric && (
                          <span
                            className="metric-tag"
                            title="Rate metric compared directly across peers; per-90 is intentionally omitted."
                          >
                            Rate ({metric.unit}) · no /90
                          </span>
                        )}
                        {metric.lower_is_better && (
                          <span
                            className="metric-tag metric-tag--inverted"
                            title="Lower raw values are better; percentile is inverted so higher percentile = better."
                          >
                            Lower raw is better
                          </span>
                        )}
                      </div>
                    </div>
                  </td>
                  <td>
                    <span className="category-badge">{metric.category}</span>
                  </td>
                  <td className="num-col tabular-nums">
                    {formatRawStat(metric.raw_value, metric.unit)}
                  </td>
                  <td className="num-col tabular-nums">
                    {formatPer90(metric.per_90)}
                  </td>
                  <td className="num-col tabular-nums">
                    {formatPer90(metric.peer_median_per_90)}
                  </td>
                  <td className="pct-col">
                    <div className="pct-cell">
                      <span className="pct-value tabular-nums">
                        {formatPercentile(metric.percentile)}
                      </span>
                      <div className="pct-bar-track" aria-hidden="true">
                        {!isMissingValue(metric.percentile) && (
                          <div
                            className={`pct-bar-fill pct-bar-fill--${pctTone}`}
                            style={{ width: `${pctWidth}%` }}
                          />
                        )}
                      </div>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
