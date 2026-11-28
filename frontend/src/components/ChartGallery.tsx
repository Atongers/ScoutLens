import { useEffect, useId, useState, type KeyboardEvent } from "react";
import { resolveChartUrl } from "../api/client";
import type {
  ChartDescriptor,
  SampleTier,
  SeasonTeamOption,
} from "../types/scoutlens";
import { formatSeasonLabel } from "../utils/format";

interface ChartGalleryProps {
  charts: ChartDescriptor[];
  playerId: number;
  playerName: string;
  selectedSeason: number;
  selectedTeamId: number;
  selectedTeamName: string;
  sampleTier: SampleTier;
  availableSeasons: SeasonTeamOption[];
}

interface ChartCardProps {
  chart: ChartDescriptor;
  playerName: string;
  selectedSeason: number;
  selectedTeamName: string;
}

function buildChartImageSrc(url: string, retryCount: number): string {
  const resolved = resolveChartUrl(url);
  if (retryCount === 0) {
    return resolved;
  }
  const separator = resolved.includes("?") ? "&" : "?";
  return `${resolved}${separator}_retry=${retryCount}`;
}

function ChartCard({
  chart,
  playerName,
  selectedSeason,
  selectedTeamName,
}: ChartCardProps) {
  const [status, setStatus] = useState<"loading" | "loaded" | "error">("loading");
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    setStatus("loading");
    setRetryCount(0);
  }, [chart.url]);

  const imgSrc = buildChartImageSrc(chart.url, retryCount);
  const altText = `${playerName} (${formatSeasonLabel(selectedSeason)} · ${selectedTeamName}) — ${chart.title}`;

  const handleRetry = () => {
    setStatus("loading");
    setRetryCount((prev) => prev + 1);
  };

  return (
    <article className="chart-card">
      <div className="chart-card__header">
        <div>
          <h4 className="chart-card__title">{chart.title}</h4>
          <p className="chart-card__desc">{chart.description}</p>
        </div>
        <span className="pill pill--neutral">{chart.chart_type}</span>
      </div>

      <div className="chart-card__stage">
        {status === "loading" && (
          <div className="chart-card__overlay" aria-live="polite">
            <span className="spinner" aria-hidden="true" />
            <span>Rendering {chart.chart_type} chart…</span>
          </div>
        )}

        {status === "error" ? (
          <div className="chart-card__error" role="alert">
            <p>Unable to load {chart.title} PNG.</p>
            <button
              type="button"
              className="btn btn--secondary"
              onClick={handleRetry}
            >
              Retry Chart
            </button>
          </div>
        ) : (
          <img
            src={imgSrc}
            alt={altText}
            className={`chart-card__img ${
              status === "loaded" ? "chart-card__img--ready" : ""
            }`}
            onLoad={() => setStatus("loaded")}
            onError={() => setStatus("error")}
          />
        )}
      </div>
    </article>
  );
}

export function ChartGallery({
  charts,
  playerId,
  playerName,
  selectedSeason,
  selectedTeamId,
  selectedTeamName,
  sampleTier,
  availableSeasons,
}: ChartGalleryProps) {
  const [viewMode, setViewMode] = useState<"grid" | "tabs">("grid");
  const [activeIndex, setActiveIndex] = useState(0);
  const tabBaseId = useId();

  const distinctSeasonCount = new Set(
    availableSeasons.map((opt) => opt.season),
  ).size;
  const safeActiveIndex =
    charts.length > 0 ? Math.min(activeIndex, charts.length - 1) : 0;
  const activeChart = charts[safeActiveIndex];
  const stintKey = `${playerId}-${selectedSeason}-${selectedTeamId}`;

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    if (charts.length === 0) {
      return;
    }
    if (event.key === "ArrowRight") {
      event.preventDefault();
      setActiveIndex((index + 1) % charts.length);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      setActiveIndex((index - 1 + charts.length) % charts.length);
    }
  };

  return (
    <section
      className="panel chart-gallery"
      aria-label="Scouting Visualizations"
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">
            mplsoccer Visualizations ({charts.length})
          </h3>
          <p className="panel__caption">
            Server-rendered PNG scouting charts (pizza, radar, trend, bars)
          </p>
        </div>

        <div className="view-toggle" role="group" aria-label="Chart layout view">
          <button
            type="button"
            className={`category-pill ${
              viewMode === "grid" ? "category-pill--active" : ""
            }`}
            aria-pressed={viewMode === "grid"}
            onClick={() => setViewMode("grid")}
          >
            Grid View
          </button>
          <button
            type="button"
            className={`category-pill ${
              viewMode === "tabs" ? "category-pill--active" : ""
            }`}
            aria-pressed={viewMode === "tabs"}
            onClick={() => setViewMode("tabs")}
          >
            Focus Tabs
          </button>
        </div>
      </div>

      {sampleTier === "zero_minutes" && (
        <div className="alert alert--info" role="status">
          <strong>0-Minute Fallback State:</strong> This stint has 0 recorded minutes,
          so charts render a clean fallback PNG notice instead of per-90/percentile
          distributions.
        </div>
      )}

      {sampleTier !== "zero_minutes" && distinctSeasonCount <= 1 && (
        <div className="alert alert--info" role="status">
          <strong>Single-Season Context:</strong> Only 1 season is cached for this
          player; the <code>trend</code> chart uses a single-season comparison
          fallback.
        </div>
      )}

      {charts.length === 0 ? (
        <div className="empty-state">No charts available for this player stint.</div>
      ) : viewMode === "grid" ? (
        <div className="charts-grid">
          {charts.map((chart) => (
            <ChartCard
              key={`${stintKey}-${chart.chart_type}-${chart.url}`}
              chart={chart}
              playerName={playerName}
              selectedSeason={selectedSeason}
              selectedTeamName={selectedTeamName}
            />
          ))}
        </div>
      ) : (
        <div className="charts-tabs">
          <div
            className="chart-tablist"
            role="tablist"
            aria-label="Select chart visualization"
          >
            {charts.map((chart, index) => {
              const isSelected = index === safeActiveIndex;
              return (
                <button
                  key={chart.chart_type}
                  id={`${tabBaseId}-tab-${chart.chart_type}`}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  aria-controls={`${tabBaseId}-panel-${chart.chart_type}`}
                  tabIndex={isSelected ? 0 : -1}
                  className={`chart-tab ${isSelected ? "chart-tab--active" : ""}`}
                  onClick={() => setActiveIndex(index)}
                  onKeyDown={(event) => handleTabKeyDown(event, index)}
                >
                  {chart.title}
                </button>
              );
            })}
          </div>

          {activeChart && (
            <div
              id={`${tabBaseId}-panel-${activeChart.chart_type}`}
              role="tabpanel"
              aria-labelledby={`${tabBaseId}-tab-${activeChart.chart_type}`}
              className="chart-tabpanel"
            >
              <ChartCard
                key={`${stintKey}-${activeChart.chart_type}-${activeChart.url}-focus`}
                chart={activeChart}
                playerName={playerName}
                selectedSeason={selectedSeason}
                selectedTeamName={selectedTeamName}
              />
            </div>
          )}
        </div>
      )}
    </section>
  );
}
