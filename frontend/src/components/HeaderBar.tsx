import type { HealthResponse } from "../types/scoutlens";
import { getModeLabel } from "../utils/format";

interface HeaderBarProps {
  health: HealthResponse | null;
  healthLoading: boolean;
  healthError: string | null;
}

export function HeaderBar({
  health,
  healthLoading,
  healthError,
}: HeaderBarProps) {
  return (
    <header className="header-bar">
      <div className="header-bar__inner">
        <div className="header-brand">
          <div className="header-brand__mark" aria-hidden="true">
            SL
          </div>
          <div>
            <div className="header-brand__title-row">
              <h1 className="header-brand__title">ScoutLens v0.1 MVP</h1>
              <span className="pill pill--scope">La Liga · Phases 0–2</span>
            </div>
            <p className="header-brand__subtitle">
              Single-player scouting analytics, peer percentiles &amp; data reliability
            </p>
          </div>
        </div>

        <div className="header-status" aria-live="polite">
          {healthLoading ? (
            <span className="pill pill--neutral">Checking API…</span>
          ) : healthError ? (
            <span className="pill pill--danger" title={healthError}>
              API Unavailable
            </span>
          ) : health ? (
            <>
              <span
                className={`pill ${
                  health.mode === "fixture"
                    ? "pill--info"
                    : health.mode === "live"
                      ? "pill--warning"
                      : "pill--success"
                }`}
              >
                Mode: {getModeLabel(health.mode)}
              </span>
              <span
                className={`pill ${
                  health.cache_ready ? "pill--success" : "pill--warning"
                }`}
              >
                {health.cache_ready ? "SQLite Cache Ready" : "Cache Initializing"}
              </span>
            </>
          ) : null}
        </div>
      </div>
    </header>
  );
}
