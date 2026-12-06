import type {
  PlayerClusterResponse,
  SimilarPlayerItem,
  SimilarPlayersResponse,
} from "../types/scoutlens";
import {
  formatInteger,
  formatSeasonLabel,
  getInitials,
  getSampleTierMeta,
} from "../utils/format";

interface SimilarPlayersPanelProps {
  similar: SimilarPlayersResponse | null;
  cluster: PlayerClusterResponse | null;
  loading: boolean;
  error: string | null;
  onSelectSimilar: (match: SimilarPlayerItem) => void;
  onRetry: () => void;
}

export function SimilarPlayersPanel({
  similar,
  cluster,
  loading,
  error,
  onSelectSimilar,
  onRetry,
}: SimilarPlayersPanelProps) {
  const activeCluster =
    cluster && cluster.available && cluster.player_cluster_id !== null
      ? cluster.clusters.find((c) => c.cluster_id === cluster.player_cluster_id) ??
        null
      : null;

  return (
    <section
      className="panel similar-panel"
      aria-label="Similar Players and Role Archetype"
      aria-busy={loading}
    >
      <div className="panel__header">
        <div>
          <h3 className="panel__title">Similar Players &amp; Role Archetype</h3>
          <p className="panel__caption">
            Closest statistical profiles and playing-style group within the same
            league and position
          </p>
        </div>

        {cluster?.available && cluster.player_archetype && (
          <span className="pill pill--info">{cluster.player_archetype}</span>
        )}
      </div>

      {error ? (
        <div className="alert alert--danger" role="alert">
          <div>
            <strong>Comparison error:</strong> {error}
          </div>
          <button type="button" className="btn btn--secondary" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : loading && !similar && !cluster ? (
        <div className="empty-state" aria-live="polite">
          <span className="spinner" aria-hidden="true" />
          <span>Finding similar profiles…</span>
        </div>
      ) : (
        <>
          {cluster && (
            <div className="archetype-banner">
              {cluster.available && cluster.player_archetype ? (
                <>
                  <div className="archetype-banner__main">
                    <span className="archetype-banner__label">
                      Playing-Style Group
                    </span>
                    <strong className="archetype-banner__title">
                      {cluster.player_archetype}
                    </strong>
                    {activeCluster && (
                      <span className="archetype-banner__meta">
                        {activeCluster.size} of {cluster.cohort_size}{" "}
                        {cluster.position_group}s in this style group
                      </span>
                    )}
                  </div>
                  {activeCluster && activeCluster.top_traits.length > 0 && (
                    <div className="archetype-traits">
                      {activeCluster.top_traits.map((trait) => (
                        <span key={trait} className="pill pill--subtle">
                          {trait}
                        </span>
                      ))}
                    </div>
                  )}
                </>
              ) : (
                <p className="archetype-banner__unavailable">
                  {cluster.unavailable_reason ??
                    "Playing-style grouping is unavailable for this player."}
                </p>
              )}
            </div>
          )}

          {similar && !similar.available ? (
            <div className="alert alert--info" role="status">
              {similar.unavailable_reason ??
                "Similar player comparisons are unavailable for this season."}
            </div>
          ) : similar && similar.matches.length === 0 ? (
            <div className="empty-state">
              No similar peers found in this league and position.
            </div>
          ) : similar ? (
            <ul className="similar-list">
              {similar.matches.map((match) => {
                const tierMeta = getSampleTierMeta(match.sample_tier);
                return (
                  <li key={`${match.player_id}-${match.team_id}-${match.season}`}>
                    <button
                      type="button"
                      className="similar-card"
                      onClick={() => onSelectSimilar(match)}
                    >
                      <div className="similar-card__top">
                        <div className="similar-card__identity">
                          <span className="result-card__avatar" aria-hidden="true">
                            {getInitials(match.player_name)}
                          </span>
                          <div>
                            <div className="similar-card__name">
                              {match.player_name}
                            </div>
                            <div className="similar-card__club">
                              {match.team_name} · {formatSeasonLabel(match.season)} ·
                              Age {formatInteger(match.age)}
                            </div>
                          </div>
                        </div>

                        <div className="similar-card__right">
                          <span className="pill pill--success tabular-nums">
                            {match.similarity_score.toFixed(1)}% match
                          </span>
                          <span className={`pill pill--${tierMeta.tone}`}>
                            {formatInteger(match.minutes, "'")}
                          </span>
                        </div>
                      </div>

                      {(match.shared_traits.length > 0 ||
                        match.key_differences.length > 0) && (
                        <div className="similar-card__traits">
                          {match.shared_traits.map((trait) => (
                            <span key={trait} className="metric-tag">
                              {trait}
                            </span>
                          ))}
                          {match.key_differences.map((diff) => (
                            <span
                              key={diff}
                              className="metric-tag metric-tag--inverted"
                            >
                              {diff}
                            </span>
                          ))}
                        </div>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : null}

          {similar && similar.caveats.length > 0 && (
            <div className="similar-caveats">
              {similar.caveats.map((note) => (
                <p key={note} className="similar-caveat-line">
                  {note}
                </p>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
