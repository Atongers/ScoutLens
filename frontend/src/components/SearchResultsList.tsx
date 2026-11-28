import type {
  PlayerSearchItem,
  PlayerSearchResponse,
  SelectedPlayerTarget,
} from "../types/scoutlens";
import {
  formatInteger,
  formatSeasonLabel,
  getInitials,
  getSampleTierMeta,
  getSourceLabel,
} from "../utils/format";

interface SearchResultsListProps {
  response: PlayerSearchResponse | null;
  loading: boolean;
  error: string | null;
  selectedTarget: SelectedPlayerTarget | null;
  onSelectPlayer: (item: PlayerSearchItem) => void;
  onRetry: () => void;
}

export function SearchResultsList({
  response,
  loading,
  error,
  selectedTarget,
  onSelectPlayer,
  onRetry,
}: SearchResultsListProps) {
  return (
    <section
      className="panel search-results"
      aria-label="Player Search Results"
      aria-busy={loading}
    >
      <div className="panel__header">
        <h2 className="panel__title">Matching Stints</h2>
        {response && (
          <div className="search-results__meta">
            <span className="pill pill--neutral tabular-nums">
              {response.total} {response.total === 1 ? "result" : "results"}
            </span>
            <span className="pill pill--info">
              {getSourceLabel(response.source)}
            </span>
            <span
              className={`pill ${
                response.is_cached ? "pill--success" : "pill--neutral"
              }`}
            >
              {response.is_cached ? "Cached" : "Fresh"}
            </span>
          </div>
        )}
      </div>

      {error ? (
        <div className="alert alert--danger" role="alert">
          <div>
            <strong>Search failed:</strong> {error}
          </div>
          <button type="button" className="btn btn--secondary" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : loading && !response ? (
        <div className="empty-state" aria-live="polite">
          Loading La Liga players…
        </div>
      ) : response && response.results.length === 0 ? (
        <div className="empty-state" aria-live="polite">
          No players matched your filters. Try clearing the search query or switching to
          All Seasons.
        </div>
      ) : response ? (
        <ul className="results-list">
          {response.results.map((item) => {
            const rowKey = `${item.player_id}-${item.team_id}-${item.league_id}-${item.season}`;
            const isSelected =
              selectedTarget !== null &&
              selectedTarget.playerId === item.player_id &&
              selectedTarget.teamId === item.team_id &&
              selectedTarget.leagueId === item.league_id &&
              selectedTarget.season === item.season;
            const tierMeta = getSampleTierMeta(item.sample_tier);

            return (
              <li key={rowKey}>
                <button
                  type="button"
                  className={`result-card ${
                    isSelected ? "result-card--selected" : ""
                  }`}
                  aria-pressed={isSelected}
                  onClick={() => onSelectPlayer(item)}
                >
                  <div className="result-card__top">
                    <span className="result-card__avatar" aria-hidden="true">
                      {getInitials(item.name)}
                    </span>
                    <div className="result-card__identity">
                      <span className="result-card__name">{item.name}</span>
                      <span className="result-card__club">
                        {item.team_name} · {formatSeasonLabel(item.season)}
                      </span>
                    </div>
                    <span className="pill pill--neutral">{item.position_group}</span>
                  </div>

                  <div className="result-card__bottom">
                    <span className="result-card__stat tabular-nums">
                      Mins: <strong>{formatInteger(item.minutes, "'")}</strong>
                    </span>
                    <span className="result-card__stat tabular-nums">
                      Apps: <strong>{formatInteger(item.appearances)}</strong>
                    </span>
                    <span className={`pill pill--${tierMeta.tone}`}>
                      {tierMeta.label}
                    </span>
                    <span className="pill pill--subtle">
                      {getSourceLabel(item.source)}
                    </span>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
