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
          <h1 className="header-brand__title">ScoutLens</h1>
        </div>

        <div className="header-status" aria-live="polite">
          {healthLoading ? (
            <span className="pill pill--neutral">Checking…</span>
          ) : healthError ? (
            <span className="pill pill--danger" title={healthError}>
              API Unavailable
            </span>
          ) : health ? (
            <span
              className={`pill ${
                health.mode === "fixture"
                  ? "pill--info"
                  : health.mode === "live"
                    ? "pill--warning"
                    : "pill--success"
              }`}
              title={
                health.cache_ready
                  ? `${getModeLabel(health.mode)} · SQLite cache ready`
                  : `${getModeLabel(health.mode)} · Cache initializing`
              }
            >
              {health.mode === "fixture"
                ? "Fixture"
                : health.mode === "live"
                  ? "Live"
                  : "Auto"}
            </span>
          ) : null}
        </div>
      </div>
    </header>
  );
}
