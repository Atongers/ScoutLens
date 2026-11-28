import type { HealthResponse } from "../types/scoutlens";

interface HeaderBarProps {
  health: HealthResponse | null;
  healthLoading: boolean;
  healthError: string | null;
}

export function HeaderBar({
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

        {healthError && (
          <div className="header-status" aria-live="polite">
            <span className="pill pill--danger" title={healthError}>
              Service Unavailable
            </span>
          </div>
        )}
      </div>
    </header>
  );
}
