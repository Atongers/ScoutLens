import { useCallback, useEffect, useRef, useState } from "react";
import {
  getCompetitions,
  getHealth,
  getPlayerCluster,
  getPlayerProfile,
  getSeasons,
  getSimilarPlayers,
  isAbortError,
  searchPlayers,
} from "./api/client";
import { ChartGallery } from "./components/ChartGallery";
import { HeaderBar } from "./components/HeaderBar";
import { HiddenGemPanel } from "./components/HiddenGemPanel";
import { PlayerBioHeader } from "./components/PlayerBioHeader";
import { ReliabilityPanel } from "./components/ReliabilityPanel";
import { SearchControls } from "./components/SearchControls";
import { SearchResultsList } from "./components/SearchResultsList";
import { SimilarPlayersPanel } from "./components/SimilarPlayersPanel";
import { StatsBreakdownTable } from "./components/StatsBreakdownTable";
import type {
  CompetitionInfo,
  HealthResponse,
  PlayerClusterResponse,
  PlayerProfileResponse,
  PlayerSearchItem,
  PlayerSearchResponse,
  PositionFilter,
  SeasonSummary,
  SeasonTeamOption,
  SelectedPlayerTarget,
  SimilarPlayerItem,
  SimilarPlayersResponse,
} from "./types/scoutlens";

const DEFAULT_LEAGUE_ID = 140;

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [competitions, setCompetitions] = useState<CompetitionInfo[]>([]);
  const competitionsRef = useRef<CompetitionInfo[]>([]);
  const [seasons, setSeasons] = useState<SeasonSummary[]>([]);

  const [leagueId, setLeagueId] = useState<number>(DEFAULT_LEAGUE_ID);
  const [selectedSeason, setSelectedSeason] = useState<number | null>(null);
  const [selectedPosition, setSelectedPosition] = useState<PositionFilter>("all");
  const [queryInput, setQueryInput] = useState<string>("");
  const [activeQuery, setActiveQuery] = useState<string>("");
  const [searchRevision, setSearchRevision] = useState<number>(0);

  const [searchResponse, setSearchResponse] =
    useState<PlayerSearchResponse | null>(null);
  const [searchLoading, setSearchLoading] = useState<boolean>(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [selectedTarget, setSelectedTarget] =
    useState<SelectedPlayerTarget | null>(null);
  const hasAutoSelectedRef = useRef<boolean>(false);

  const [profile, setProfile] = useState<PlayerProfileResponse | null>(null);
  const [profileLoading, setProfileLoading] = useState<boolean>(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [profileRevision, setProfileRevision] = useState<number>(0);

  const [similarData, setSimilarData] = useState<SimilarPlayersResponse | null>(null);
  const [clusterData, setClusterData] = useState<PlayerClusterResponse | null>(null);
  const [mlLoading, setMlLoading] = useState<boolean>(false);
  const [mlError, setMlError] = useState<string | null>(null);
  const [mlRevision, setMlRevision] = useState<number>(0);

  useEffect(() => {
    const controller = new AbortController();
    setHealthLoading(true);
    setHealthError(null);

    Promise.all([
      getHealth(controller.signal),
      getCompetitions(controller.signal),
    ])
      .then(([healthData, competitionsData]) => {
        setHealth(healthData);
        competitionsRef.current = competitionsData;
        setCompetitions(competitionsData);
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return;
        }
        setHealthError(
          error instanceof Error ? error.message : "Failed to reach API",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setHealthLoading(false);
        }
      });

    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    getSeasons(leagueId, controller.signal)
      .then((data) => {
        setSeasons(data.seasons);
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return;
        }
        const matched = competitionsRef.current.find((c) => c.league_id === leagueId);
        if (matched) {
          setSeasons(matched.seasons);
        }
      });

    return () => controller.abort();
  }, [leagueId]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setActiveQuery(queryInput);
    }, 250);

    return () => window.clearTimeout(timer);
  }, [queryInput]);

  useEffect(() => {
    const controller = new AbortController();
    setSearchLoading(true);
    setSearchError(null);

    searchPlayers({
      query: activeQuery,
      leagueId,
      season: selectedSeason,
      position: selectedPosition,
      signal: controller.signal,
    })
      .then((data) => {
        setSearchResponse(data);
        if (!hasAutoSelectedRef.current && data.results.length > 0) {
          const first = data.results[0];
          if (first) {
            hasAutoSelectedRef.current = true;
            setSelectedTarget({
              playerId: first.player_id,
              leagueId: first.league_id,
              season: first.season,
              teamId: first.team_id,
            });
          }
        }
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return;
        }
        setSearchError(
          error instanceof Error ? error.message : "Player search failed",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setSearchLoading(false);
        }
      });

    return () => controller.abort();
  }, [activeQuery, leagueId, selectedSeason, selectedPosition, searchRevision]);

  useEffect(() => {
    if (!selectedTarget) {
      return;
    }
    const controller = new AbortController();
    setProfileLoading(true);
    setProfileError(null);

    getPlayerProfile({
      playerId: selectedTarget.playerId,
      leagueId: selectedTarget.leagueId,
      season: selectedTarget.season,
      teamId: selectedTarget.teamId,
      signal: controller.signal,
    })
      .then((data) => {
        setProfile(data);
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return;
        }
        setProfileError(
          error instanceof Error ? error.message : "Failed to load player profile",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setProfileLoading(false);
        }
      });

    return () => controller.abort();
  }, [selectedTarget, profileRevision]);

  useEffect(() => {
    if (!selectedTarget) {
      return;
    }
    const controller = new AbortController();
    setMlLoading(true);
    setMlError(null);

    Promise.all([
      getSimilarPlayers({
        playerId: selectedTarget.playerId,
        leagueId: selectedTarget.leagueId,
        season: selectedTarget.season,
        teamId: selectedTarget.teamId,
        signal: controller.signal,
      }),
      getPlayerCluster({
        playerId: selectedTarget.playerId,
        leagueId: selectedTarget.leagueId,
        season: selectedTarget.season,
        teamId: selectedTarget.teamId,
        signal: controller.signal,
      }),
    ])
      .then(([similarResp, clusterResp]) => {
        setSimilarData(similarResp);
        setClusterData(clusterResp);
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return;
        }
        setMlError(
          error instanceof Error
            ? error.message
            : "Failed to load similar player comparisons",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setMlLoading(false);
        }
      });

    return () => controller.abort();
  }, [selectedTarget, mlRevision]);

  const handleLeagueChange = useCallback((nextLeagueId: number) => {
    setLeagueId(nextLeagueId);
    setSelectedSeason(null);
  }, []);

  const handleSubmitSearch = useCallback(() => {
    setActiveQuery(queryInput);
    setSearchRevision((prev) => prev + 1);
  }, [queryInput]);

  const handleClearSearch = useCallback(() => {
    setQueryInput("");
    setActiveQuery("");
    setSearchRevision((prev) => prev + 1);
  }, []);

  const handleSelectPlayer = useCallback((item: PlayerSearchItem) => {
    hasAutoSelectedRef.current = true;
    setSelectedTarget({
      playerId: item.player_id,
      leagueId: item.league_id,
      season: item.season,
      teamId: item.team_id,
    });
  }, []);

  const handleSelectStint = useCallback(
    (option: SeasonTeamOption) => {
      if (!profile) {
        return;
      }
      setSelectedTarget({
        playerId: profile.player.id,
        leagueId: option.league_id,
        season: option.season,
        teamId: option.team_id,
      });
    },
    [profile],
  );

  const handleSelectSimilar = useCallback(
    (match: SimilarPlayerItem) => {
      hasAutoSelectedRef.current = true;
      setSelectedTarget({
        playerId: match.player_id,
        leagueId: similarData?.league_id ?? leagueId,
        season: match.season,
        teamId: match.team_id,
      });
    },
    [similarData, leagueId],
  );

  return (
    <div className="app-shell">
      <HeaderBar
        health={health}
        healthLoading={healthLoading}
        healthError={healthError}
      />

      <main className="workspace-grid">
        <aside className="workspace-sidebar" aria-label="Player Search and Filters">
          <SearchControls
            competitions={competitions}
            seasons={seasons}
            leagueId={leagueId}
            selectedSeason={selectedSeason}
            selectedPosition={selectedPosition}
            query={queryInput}
            apiMode={health?.mode ?? null}
            loading={searchLoading}
            onLeagueChange={handleLeagueChange}
            onSeasonChange={setSelectedSeason}
            onPositionChange={setSelectedPosition}
            onQueryChange={setQueryInput}
            onSubmitSearch={handleSubmitSearch}
            onClearSearch={handleClearSearch}
          />

          <SearchResultsList
            response={searchResponse}
            loading={searchLoading}
            error={searchError}
            selectedTarget={selectedTarget}
            onSelectPlayer={handleSelectPlayer}
            onRetry={() => setSearchRevision((prev) => prev + 1)}
          />
        </aside>

        <section
          className="workspace-detail"
          aria-label="Player Scouting Profile"
          aria-busy={profileLoading}
        >
          {profileError && (
            <div className="alert alert--danger" role="alert">
              <div>
                <strong>Profile error:</strong> {profileError}
              </div>
              {selectedTarget && (
                <button
                  type="button"
                  className="btn btn--secondary"
                  onClick={() => setProfileRevision((prev) => prev + 1)}
                >
                  Retry Profile
                </button>
              )}
            </div>
          )}

          {profileLoading && !profile ? (
            <div className="panel empty-state" aria-live="polite">
              <span className="spinner" aria-hidden="true" />
              <span>Loading scouting profile…</span>
            </div>
          ) : !profile ? (
            <div className="panel empty-state" aria-live="polite">
              Select a player stint from the search list to inspect bio, raw &amp;
              per-90 metrics, peer-group percentiles, reliability metadata, and
              visualizations.
            </div>
          ) : (
            <div className="profile-stack">
              <PlayerBioHeader
                profile={profile}
                loading={profileLoading}
                onSelectStint={handleSelectStint}
              />

              <HiddenGemPanel
                assessment={profile.hidden_gem}
                leagueName={profile.league_name}
              />

              <ReliabilityPanel
                reliability={profile.reliability}
                positionGroup={profile.position_group}
              />

              <StatsBreakdownTable
                metrics={profile.metrics}
                minutesPlayed={profile.reliability.minutes_played}
              />

              <SimilarPlayersPanel
                similar={similarData}
                cluster={clusterData}
                loading={mlLoading}
                error={mlError}
                onSelectSimilar={handleSelectSimilar}
                onRetry={() => setMlRevision((prev) => prev + 1)}
              />

              <ChartGallery
                charts={profile.available_charts}
                playerId={profile.player.id}
                playerName={profile.player.name}
                selectedSeason={profile.selected_season}
                selectedTeamId={profile.selected_team_id}
                selectedTeamName={profile.selected_team_name}
                sampleTier={profile.reliability.sample_tier}
                availableSeasons={profile.available_seasons}
              />
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

export default App;
