import { useId, type FormEvent, type KeyboardEvent } from "react";
import type {
  CompetitionInfo,
  DataMode,
  PositionFilter,
  SeasonSummary,
} from "../types/scoutlens";

const POSITION_OPTIONS: ReadonlyArray<{ value: PositionFilter; label: string }> = [
  { value: "all", label: "All Positions" },
  { value: "Attacker", label: "Attacker" },
  { value: "Midfielder", label: "Midfielder" },
  { value: "Defender", label: "Defender" },
  { value: "Goalkeeper", label: "Goalkeeper" },
];

interface SearchControlsProps {
  competitions: CompetitionInfo[];
  seasons: SeasonSummary[];
  leagueId: number;
  selectedSeason: number | null;
  selectedPosition: PositionFilter;
  query: string;
  apiMode: DataMode | null;
  loading: boolean;
  onLeagueChange: (leagueId: number) => void;
  onSeasonChange: (season: number | null) => void;
  onPositionChange: (position: PositionFilter) => void;
  onQueryChange: (query: string) => void;
  onSubmitSearch: () => void;
  onClearSearch: () => void;
}

export function SearchControls({
  competitions,
  seasons,
  leagueId,
  selectedSeason,
  selectedPosition,
  query,
  apiMode,
  loading,
  onLeagueChange,
  onSeasonChange,
  onPositionChange,
  onQueryChange,
  onSubmitSearch,
  onClearSearch,
}: SearchControlsProps) {
  const competitionSelectId = useId();
  const seasonSelectId = useId();
  const positionSelectId = useId();
  const searchInputId = useId();

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    onSubmitSearch();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && event.nativeEvent.isComposing) {
      event.preventDefault();
    }
  };

  const allSeasonsLabel =
    seasons.length > 0
      ? `All Seasons (${seasons.map((season) => season.label).join(" & ")})`
      : "All Seasons";

  return (
    <section className="panel search-controls" aria-label="Search and Filters">
      <div className="panel__header">
        <h2 className="panel__title">Player Discovery</h2>
        <span className="panel__caption">Filter cohort &amp; search stints</span>
      </div>

      <form className="search-form" onSubmit={handleSubmit}>
        <div className="field">
          <label className="field__label" htmlFor={competitionSelectId}>
            Competition
          </label>
          <select
            id={competitionSelectId}
            className="field__control"
            value={leagueId}
            onChange={(event) => onLeagueChange(Number(event.target.value))}
          >
            {competitions.length === 0 ? (
              <option value={140}>La Liga (Spain)</option>
            ) : (
              competitions.map((comp) => (
                <option key={comp.league_id} value={comp.league_id}>
                  {comp.league_name} ({comp.country})
                </option>
              ))
            )}
          </select>
        </div>

        <div className="field-row">
          <div className="field">
            <label className="field__label" htmlFor={seasonSelectId}>
              Season
            </label>
            <select
              id={seasonSelectId}
              className="field__control"
              value={selectedSeason === null ? "all" : String(selectedSeason)}
              onChange={(event) => {
                const raw = event.target.value;
                onSeasonChange(raw === "all" ? null : Number(raw));
              }}
            >
              <option value="all">{allSeasonsLabel}</option>
              {seasons.map((season) => {
                const roleTag = season.is_current ? "Current" : "Previous";
                return (
                  <option key={season.year} value={String(season.year)}>
                    {season.label} ({roleTag} · {season.cached_players} cached)
                  </option>
                );
              })}
            </select>
          </div>

          <div className="field">
            <label className="field__label" htmlFor={positionSelectId}>
              Position Group
            </label>
            <select
              id={positionSelectId}
              className="field__control"
              value={selectedPosition}
              onChange={(event) =>
                onPositionChange(event.target.value as PositionFilter)
              }
            >
              {POSITION_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="field">
          <label className="field__label" htmlFor={searchInputId}>
            Player Name
          </label>
          <div className="search-input-group">
            <input
              id={searchInputId}
              className="field__control"
              type="search"
              value={query}
              placeholder="e.g. Yamal, Gil, Álvarez (blank lists all)"
              onChange={(event) => onQueryChange(event.target.value)}
              onKeyDown={handleKeyDown}
              autoComplete="off"
            />
            {query.length > 0 && (
              <button
                type="button"
                className="btn btn--ghost"
                onClick={onClearSearch}
                aria-label="Clear search query"
              >
                Clear
              </button>
            )}
            <button type="submit" className="btn btn--primary" disabled={loading}>
              {loading ? "Searching…" : "Search"}
            </button>
          </div>
          {apiMode === "live" && (
            <p className="field__hint">
              Live mode tip: uncached API-Football searches require at least 4 characters;
              shorter queries use cached season data.
            </p>
          )}
        </div>
      </form>
    </section>
  );
}
