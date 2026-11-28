import { useState } from "react";
import type {
  PlayerProfileResponse,
  SeasonTeamOption,
} from "../types/scoutlens";
import {
  formatInteger,
  formatSeasonLabel,
  getInitials,
} from "../utils/format";

interface PlayerBioHeaderProps {
  profile: PlayerProfileResponse;
  loading: boolean;
  onSelectStint: (option: SeasonTeamOption) => void;
}

export function PlayerBioHeader({
  profile,
  loading,
  onSelectStint,
}: PlayerBioHeaderProps) {
  const { player } = profile;
  const [failedPhotoUrl, setFailedPhotoUrl] = useState<string | null>(null);

  const showPhoto =
    player.photo !== null &&
    player.photo.trim().length > 0 &&
    failedPhotoUrl !== player.photo;

  const fullLegalName = [player.firstname, player.lastname]
    .filter((part): part is string => Boolean(part && part.trim().length > 0))
    .join(" ");

  return (
    <section className="panel bio-header" aria-label="Player Profile Header">
      <div className="bio-header__main">
        <div className="bio-avatar">
          {showPhoto ? (
            <img
              src={player.photo ?? undefined}
              alt={`${player.name} portrait`}
              className="bio-avatar__img"
              onError={() => setFailedPhotoUrl(player.photo)}
            />
          ) : (
            <div className="bio-avatar__fallback" aria-hidden="true">
              {getInitials(player.name)}
            </div>
          )}
        </div>

        <div className="bio-details">
          <div className="bio-details__title-row">
            <div>
              <h2 className="bio-details__name">{player.name}</h2>
              {fullLegalName && fullLegalName !== player.name && (
                <p className="bio-details__legal-name">{fullLegalName}</p>
              )}
            </div>

            <div className="bio-details__badges">
              <span className="pill pill--info">{profile.position_group}</span>
              <span className="pill pill--neutral">
                {profile.selected_team_name}
              </span>
              <span className="pill pill--neutral">
                {profile.league_name} · {formatSeasonLabel(profile.selected_season)}
              </span>
              {player.injured === true && (
                <span className="pill pill--danger">Injured</span>
              )}
              {player.injured === false && (
                <span className="pill pill--success">Fit</span>
              )}
              {player.injured === null && (
                <span className="pill pill--neutral">Injury Status: —</span>
              )}
            </div>
          </div>

          <dl className="bio-meta-grid">
            <div className="bio-meta-item">
              <dt>Nationality</dt>
              <dd>{player.nationality ?? "—"}</dd>
            </div>
            <div className="bio-meta-item">
              <dt>Age</dt>
              <dd className="tabular-nums">{formatInteger(player.age)}</dd>
            </div>
            <div className="bio-meta-item">
              <dt>Height</dt>
              <dd className="tabular-nums">
                {formatInteger(player.height_cm, " cm")}
              </dd>
            </div>
            <div className="bio-meta-item">
              <dt>Weight</dt>
              <dd className="tabular-nums">
                {formatInteger(player.weight_kg, " kg")}
              </dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="stint-switcher">
        <div className="stint-switcher__label">
          Season &amp; Club Stints ({profile.available_seasons.length})
        </div>
        <div
          className="stint-switcher__list"
          role="group"
          aria-label="Switch season and club stint"
        >
          {profile.available_seasons.map((opt) => {
            const stintKey = `${opt.season}-${opt.team_id}-${opt.league_id}`;
            const isActive =
              opt.season === profile.selected_season &&
              opt.team_id === profile.selected_team_id &&
              opt.league_id === profile.league_id;

            return (
              <button
                key={stintKey}
                type="button"
                className={`stint-pill ${isActive ? "stint-pill--active" : ""}`}
                aria-pressed={isActive}
                disabled={loading}
                onClick={() => onSelectStint(opt)}
              >
                <span className="stint-pill__season">
                  {formatSeasonLabel(opt.season)}
                </span>
                <span className="stint-pill__team">{opt.team_name}</span>
                <span className="stint-pill__meta tabular-nums">
                  {opt.position_group} · {formatInteger(opt.minutes, "'")}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
