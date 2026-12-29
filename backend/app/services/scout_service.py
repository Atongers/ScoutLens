"""Application service orchestrating SQLite cache, ingestion, analytics, and charts."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any

from app.analytics.hidden_gem import (
    HiddenGemResult,
    compute_performance_component_score,
    evaluate_hidden_gem,
    run_sensitivity_analysis,
)
from app.analytics.percentiles import PlayerAnalyticsResult, analyze_player_against_cohort
from app.config import Settings
from app.ingestion.base import ProviderResponse
from app.ingestion.exceptions import (
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderRateLimitError,
    ProviderTransportError,
    redact_secret,
)
from app.ingestion.service import IngestionService
from app.ml.clustering import cluster_player_cohort
from app.ml.features import ScalerKind
from app.ml.similarity import find_similar_players
from app.schemas.api import (
    ChartDescriptor,
    ChartType,
    ClusterArchetype,
    ClusterValidationSummary,
    CompetitionInfo,
    HealthObservability,
    HealthResponse,
    HiddenGemAssessment,
    HiddenGemComponent,
    HiddenGemDetailResponse,
    HiddenGemSensitivity,
    HiddenGemSensitivityScenario,
    PlayerBio,
    PlayerClusterResponse,
    PlayerProfileResponse,
    PlayerSearchItem,
    PlayerSearchResponse,
    SeasonsResponse,
    SeasonSummary,
    SeasonTeamOption,
    SimilarPlayerItem,
    SimilarPlayersResponse,
)
from app.schemas.player import NormalizedPlayerSeason, PositionGroup
from app.schemas.provider import DataSourceLiteral, ProviderSourceLiteral
from app.storage.protocol import CacheRepositoryProtocol
from app.storage.repository import compute_params_hash
from app.validation.pipeline import build_reliability_metadata
from app.version import get_app_version
from app.viz import PlayerAnalyticsBundle, SeasonTrendPoint

logger = logging.getLogger(__name__)

_POSITION_MAP: dict[str, PositionGroup] = {
    "attacker": "Attacker",
    "midfielder": "Midfielder",
    "defender": "Defender",
    "goalkeeper": "Goalkeeper",
    "unknown": "Unknown",
}

_CHART_CATALOG: tuple[tuple[ChartType, str, str], ...] = (
    (
        "pizza",
        "Percentile Pizza Wheel",
        "Role-specific percentile breakdown across La Liga position peers.",
    ),
    (
        "radar",
        "Per-90 Peer Radar",
        "Player per-90 profile compared against the La Liga position-group median.",
    ),
    (
        "trend",
        "Season Percentile Trend",
        "Season-to-season percentile trajectory across La Liga campaigns.",
    ),
    (
        "bars",
        "Metric Percentile Bars",
        "Horizontal percentile and per-90 breakdown across all tracked role metrics.",
    ),
)


class ScoutServiceError(Exception):
    """Base domain error raised by ScoutService."""


class PlayerNotFoundError(ScoutServiceError):
    """Raised when a requested player or (season, team) stint does not exist."""


class SeasonNotFoundError(ScoutServiceError):
    """Raised when a requested season is unavailable for the player or league."""


class CompetitionNotFoundError(ScoutServiceError):
    """Raised when a requested competition ID is unknown."""


class InvalidFilterError(ScoutServiceError):
    """Raised when a query filter such as position is invalid."""


def _normalize_position_filter(position: str | None) -> PositionGroup | None:
    if position is None:
        return None
    cleaned = position.strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    mapped = _POSITION_MAP.get(cleaned.lower())
    if mapped is None:
        allowed = ", ".join(["all", *_POSITION_MAP.values()])
        raise InvalidFilterError(
            f"Invalid position filter {position!r}; expected one of: {allowed}"
        )
    return mapped


def _format_season_label(year: int) -> str:
    return f"{year}/{str(year + 1)[-2:]}"


class ScoutService:
    """Thread-safe coordinator between cache, ingestion, analytics, and visualizations."""

    def __init__(
        self,
        settings: Settings,
        cache: CacheRepositoryProtocol,
        ingestion: IngestionService,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.ingestion = ingestion
        self._warm_lock = threading.Lock()

    def _uses_live_provider(self) -> bool:
        return self.settings.data_mode == "live" or (
            self.settings.data_mode == "auto"
            and self.ingestion.live_client is not None
            and self.settings.has_api_key
        )

    def _uses_remote_provider(self) -> bool:
        return self._uses_live_provider() or self.settings.data_mode == "soccerdata"

    def _active_db_source(self) -> ProviderSourceLiteral:
        return self.ingestion.primary_source()

    def _has_full_season_snapshot(
        self,
        league_id: int,
        season: int,
        source: ProviderSourceLiteral | None = None,
    ) -> bool:
        resolved_source = source or self._active_db_source()
        full_hash = compute_params_hash({"league": int(league_id), "season": int(season)})
        return (
            self.cache.get_raw_snapshot("/players", full_hash, source=resolved_source) is not None
            and self.cache.has_cached_season(league_id, season, source=resolved_source)
        )

    def _ensure_season_loaded(
        self,
        league_id: int,
        season: int,
    ) -> tuple[bool, DataSourceLiteral, ProviderSourceLiteral, bool, list[str]]:
        """Ensure full-season cohort data is cached, respecting live TTL & stale fallback."""
        active_source = self._active_db_source()
        with self._warm_lock:
            if not self._uses_remote_provider() and self._has_full_season_snapshot(
                league_id, season, source=active_source
            ):
                self.ingestion.record_cache_hit(stale=False)
                return True, "sqlite-cache", active_source, False, []

            result = self.ingestion.ensure_season_cached(
                league_id=league_id,
                season=season,
                force_refresh=False,
            )
            resolved_db_source: ProviderSourceLiteral = (
                result.data_source if result.data_source is not None else active_source
            )
            return (
                result.is_cached,
                result.source,
                resolved_db_source,
                result.is_stale,
                list(result.warnings),
            )

    def warm_default_seasons(self) -> None:
        """Pre-warm default La Liga seasons in fixture or keyless auto mode."""
        if self._uses_remote_provider():
            return
        for season in self.settings.default_seasons:
            self._ensure_season_loaded(self.settings.default_league_id, season)

    def _fetch_league_metadata(self, league_id: int) -> tuple[dict[str, Any], ProviderSourceLiteral]:
        """Fetch /leagues metadata with source-scoped caching, TTL expiry, and stale fallback."""
        params = {"id": int(league_id)}
        params_hash = compute_params_hash(params)
        target_source = self._active_db_source()
        cached = self.cache.get_raw_snapshot("/leagues", params_hash, source=target_source)
        active_season = (
            max(self.settings.default_seasons)
            if self.settings.default_seasons
            else 2026
        )
        if cached is not None and not self.ingestion._is_snapshot_expired(cached, active_season):
            self.ingestion.record_cache_hit(stale=False)
            return cached.payload, cached.source

        self.ingestion.record_cache_miss()

        response: ProviderResponse
        mode = self.settings.data_mode
        try:
            if mode == "fixture":
                response = self.ingestion.fixture_provider.fetch_leagues(league_id=league_id)
            elif mode == "soccerdata":
                response = self.ingestion.soccerdata_provider.fetch_leagues(league_id=league_id)
            elif mode == "live":
                if self.ingestion.live_client is None:
                    raise MissingApiKeyError(
                        "Live mode requires an API_KEY; none is configured.",
                        source="api-football",
                        endpoint="/leagues",
                    )
                response = self.ingestion.live_client.fetch_leagues(league_id=league_id)
            else:
                if self.ingestion.live_client is None or not self.settings.has_api_key:
                    response = self.ingestion.fixture_provider.fetch_leagues(league_id=league_id)
                else:
                    response = self.ingestion.live_client.fetch_leagues(league_id=league_id)
        except (
            MissingApiKeyError,
            ProviderAuthError,
            ProviderPlanError,
            ProviderRateLimitError,
            ProviderTransportError,
        ) as exc:
            safe = redact_secret(str(exc), self.settings.get_api_key_value())
            if cached is not None and isinstance(exc, (ProviderRateLimitError, ProviderTransportError)):
                self.ingestion.record_cache_hit(stale=True)
                logger.warning(
                    "Remote /leagues refresh failed (%s); serving stale cached metadata from %s.",
                    safe,
                    cached.fetched_at,
                )
                return cached.payload, cached.source
            if mode == "auto":
                logger.warning(
                    "Live /leagues fetch failed (%s); falling back to fixture metadata.",
                    safe,
                )
                response = self.ingestion.fixture_provider.fetch_leagues(league_id=league_id)
            else:
                raise

        self.cache.save_raw_snapshot(
            endpoint="/leagues",
            params_hash=params_hash,
            payload=response.payload,
            source=response.source,
            fetched_at=response.fetched_at,
            params=params,
        )
        return response.payload, response.source

    def _build_competition_info(self, league_id: int) -> CompetitionInfo:
        payload, metadata_source = self._fetch_league_metadata(league_id)
        items = payload.get("response") or []
        if not items:
            if league_id != self.settings.default_league_id:
                raise CompetitionNotFoundError(f"Competition {league_id} not found.")
            league_name = self.settings.default_league_name
            country = "Spain"
            logo = None
            raw_seasons: list[dict[str, Any]] = []
        else:
            entry = items[0] if isinstance(items[0], dict) else {}
            league_obj = entry.get("league") or {}
            country_obj = entry.get("country") or {}
            league_name = str(league_obj.get("name") or self.settings.default_league_name)
            country = str(country_obj.get("name") or "Spain")
            logo = league_obj.get("logo")
            raw_seasons = [s for s in (entry.get("seasons") or []) if isinstance(s, dict)]

        active_source = self._active_db_source()
        counts = self.cache.get_season_player_counts(league_id=league_id, source=active_source)
        if not counts and metadata_source != active_source:
            counts = self.cache.get_season_player_counts(league_id=league_id, source=metadata_source)
        allowed_years = set(self.settings.default_seasons)
        current_by_year: dict[int, bool] = {}
        for season_entry in raw_seasons:
            year = season_entry.get("year")
            if isinstance(year, int) and (not allowed_years or year in allowed_years):
                current_by_year[year] = bool(season_entry.get("current", False))

        target_years = sorted(allowed_years or current_by_year.keys())
        max_year = max(target_years) if target_years else None
        summaries = [
            SeasonSummary(
                year=year,
                label=_format_season_label(year),
                is_current=current_by_year.get(year, year == max_year),
                cached_players=counts.get(year, 0),
            )
            for year in target_years
        ]

        return CompetitionInfo(
            league_id=league_id,
            league_name=league_name,
            country=country,
            logo=str(logo) if logo else None,
            seasons=summaries,
        )

    @staticmethod
    def _parse_iso_utc(raw: str | None) -> datetime | None:
        if not raw or not raw.strip():
            return None
        cleaned = raw.strip()
        if cleaned.endswith("Z"):
            cleaned = f"{cleaned[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(cleaned)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    def get_health(self) -> HealthResponse:
        """Return API health status, dynamic version, and non-sensitive cache observability."""
        cache_ready = self.cache.is_ready()
        seasons_freshness: dict[str, str | None] = {}
        latest_ingestion_at: str | None = None
        latest_dt: datetime | None = None

        if cache_ready:
            league_id = self.settings.default_league_id
            for season in sorted(self.settings.default_seasons):
                latest_run = self.cache.get_latest_ingestion_run(league_id, season)
                timestamp: str | None = None
                if latest_run is not None:
                    raw_finished = latest_run.get("finished_at")
                    raw_started = latest_run.get("started_at")
                    timestamp = (
                        str(raw_finished)
                        if raw_finished
                        else (str(raw_started) if raw_started else None)
                    )
                if timestamp is None:
                    snapshot_hash = compute_params_hash({"league": int(league_id), "season": int(season)})
                    snapshot = self.cache.get_raw_snapshot(
                        "/players", snapshot_hash, source=self._active_db_source()
                    )
                    if snapshot is not None:
                        timestamp = snapshot.fetched_at

                seasons_freshness[str(season)] = timestamp
                parsed = self._parse_iso_utc(timestamp)
                if timestamp is not None and (
                    latest_dt is None or (parsed is not None and parsed > latest_dt)
                ):
                    latest_dt = parsed
                    latest_ingestion_at = timestamp

        cache_metrics = self.ingestion.get_cache_metrics()
        return HealthResponse(
            status="ok",
            mode=self.settings.data_mode,
            cache_ready=cache_ready,
            version=get_app_version(),
            observability=HealthObservability(
                storage_backend=self.cache.backend_name,
                cache_hits=cache_metrics["cache_hits"],
                cache_misses=cache_metrics["cache_misses"],
                stale_hits=cache_metrics["stale_hits"],
                latest_ingestion_at=latest_ingestion_at,
                seasons_freshness=seasons_freshness,
            ),
        )

    def get_competitions(self) -> list[CompetitionInfo]:
        """List supported MVP competitions (La Liga default)."""
        return [self._build_competition_info(self.settings.default_league_id)]

    def get_seasons(self, league_id: int) -> SeasonsResponse:
        """Return available seasons and cache counts for a supported competition."""
        comp = self._build_competition_info(league_id)
        return SeasonsResponse(
            league_id=comp.league_id,
            league_name=comp.league_name,
            seasons=comp.seasons,
        )

    def search_players(
        self,
        *,
        q: str = "",
        league_id: int | None = None,
        season: int | None = None,
        position: str | None = None,
    ) -> PlayerSearchResponse:
        """Search players across cached/fixture/live datasets with position filtering."""
        target_league = league_id or self.settings.default_league_id
        normalized_pos = _normalize_position_filter(position)
        cleaned_query = q.strip()

        seasons_to_ensure = (
            (season,) if season is not None else tuple(self.settings.default_seasons)
        )

        cached_flags: list[bool] = []
        sources: list[DataSourceLiteral] = []
        db_source_by_season: dict[int, ProviderSourceLiteral] = {}
        active_source = self._active_db_source()
        if self._uses_live_provider():
            for target_season in seasons_to_ensure:
                if self._has_full_season_snapshot(target_league, target_season, source=active_source):
                    res = self.ingestion.ingest_players(
                        league_id=target_league,
                        season=target_season,
                    )
                    cached_flags.append(res.is_cached)
                    sources.append(res.source)
                    db_source_by_season[target_season] = res.data_source or active_source
                elif len(cleaned_query) >= 4:
                    res = self.ingestion.ingest_players(
                        league_id=target_league,
                        season=target_season,
                        search=cleaned_query,
                    )
                    cached_flags.append(res.is_cached)
                    sources.append(res.source)
                    db_source_by_season[target_season] = res.data_source or active_source
                else:
                    is_cached, src, db_src, _, _ = self._ensure_season_loaded(
                        target_league, target_season
                    )
                    cached_flags.append(is_cached)
                    sources.append(src)
                    db_source_by_season[target_season] = db_src
        else:
            for target_season in seasons_to_ensure:
                is_cached, src, db_src, _, _ = self._ensure_season_loaded(
                    target_league, target_season
                )
                cached_flags.append(is_cached)
                sources.append(src)
                db_source_by_season[target_season] = db_src

        # Query each season scoped to its own resolved source so mixed-source fallbacks never duplicate rows.
        records: list[NormalizedPlayerSeason] = []
        for target_season in seasons_to_ensure:
            records.extend(
                self.cache.query_players(
                    league_id=target_league,
                    season=target_season,
                    search=cleaned_query or None,
                    position_group=normalized_pos,
                    source=db_source_by_season.get(target_season, active_source),
                )
            )
        records.sort(
            key=lambda rec: (
                -(rec.minutes if rec.minutes is not None else -1),
                rec.player_name,
                rec.team_id,
            )
        )

        is_cached = bool(cached_flags) and all(cached_flags)
        response_source: DataSourceLiteral = (
            "sqlite-cache" if is_cached else (sources[-1] if sources else "sqlite-cache")
        )

        items = [
            PlayerSearchItem(
                player_id=rec.player_id,
                name=rec.player_name,
                age=rec.age,
                nationality=rec.nationality,
                photo=rec.photo,
                team_id=rec.team_id,
                team_name=rec.team_name,
                league_id=rec.league_id,
                season=rec.season,
                position_group=rec.position_group,
                minutes=rec.minutes,
                appearances=rec.appearances,
                sample_tier=rec.sample_tier,
                source="sqlite-cache" if is_cached else rec.source,
            )
            for rec in records
        ]

        return PlayerSearchResponse(
            query=q,
            total=len(items),
            source=response_source,
            is_cached=is_cached,
            results=items,
        )

    def _resolve_player_context(
        self,
        *,
        player_id: int,
        league_id: int,
        season: int | None,
        team_id: int | None,
    ) -> tuple[
        NormalizedPlayerSeason,
        list[NormalizedPlayerSeason],
        list[NormalizedPlayerSeason],
        PlayerAnalyticsResult,
        bool,
        DataSourceLiteral,
        bool,
        list[str],
    ]:
        """Load player records, resolve selected stint, and evaluate cohort analytics."""
        seasons_to_ensure: tuple[int, ...] = tuple(self.settings.default_seasons)
        if season is not None and season not in seasons_to_ensure:
            seasons_to_ensure = (*seasons_to_ensure, season)

        season_cache_status: dict[int, tuple[bool, DataSourceLiteral, ProviderSourceLiteral, bool, list[str]]] = {}
        active_source = self._active_db_source()

        if self._uses_live_provider():
            for target_season in seasons_to_ensure:
                player_hash = compute_params_hash(
                    {"league": int(league_id), "season": int(target_season), "id": int(player_id)}
                )
                if self._has_full_season_snapshot(league_id, target_season, source=active_source):
                    res = self.ingestion.ingest_players(
                        league_id=league_id,
                        season=target_season,
                    )
                    season_cache_status[target_season] = (
                        res.is_cached,
                        res.source,
                        res.data_source or active_source,
                        res.is_stale,
                        list(res.warnings),
                    )
                elif (
                    self.cache.get_raw_snapshot("/players", player_hash, source=active_source)
                    is not None
                ):
                    res = self.ingestion.ingest_players(
                        league_id=league_id,
                        season=target_season,
                        player_id=player_id,
                    )
                    season_cache_status[target_season] = (
                        res.is_cached,
                        res.source,
                        res.data_source or active_source,
                        res.is_stale,
                        list(res.warnings),
                    )
                elif (
                    existing_records := self.cache.get_player_records(
                        player_id=player_id,
                        league_id=league_id,
                        season=target_season,
                        source=active_source,
                    )
                ):
                    if not self.ingestion.is_timestamp_expired(
                        existing_records[0].fetched_at,
                        target_season,
                        source=active_source,
                    ):
                        self.ingestion.record_cache_hit(stale=False)
                        season_cache_status[target_season] = (
                            True,
                            "sqlite-cache",
                            active_source,
                            False,
                            [],
                        )
                    else:
                        try:
                            res = self.ingestion.ingest_players(
                                league_id=league_id,
                                season=target_season,
                                player_id=player_id,
                            )
                            season_cache_status[target_season] = (
                                res.is_cached,
                                res.source,
                                res.data_source or active_source,
                                res.is_stale,
                                list(res.warnings),
                            )
                        except (ProviderRateLimitError, ProviderTransportError) as exc:
                            self.ingestion.record_cache_hit(stale=True)
                            season_cache_status[target_season] = (
                                True,
                                "sqlite-cache",
                                active_source,
                                True,
                                [f"stale_cache_fallback:{type(exc).__name__}"],
                            )
                else:
                    res = self.ingestion.ingest_players(
                        league_id=league_id,
                        season=target_season,
                        player_id=player_id,
                    )
                    season_cache_status[target_season] = (
                        res.is_cached,
                        res.source,
                        res.data_source or active_source,
                        res.is_stale,
                        list(res.warnings),
                    )
        else:
            for target_season in seasons_to_ensure:
                season_cache_status[target_season] = self._ensure_season_loaded(
                    league_id, target_season
                )

        all_records: list[NormalizedPlayerSeason] = []
        for target_season in seasons_to_ensure:
            resolved_db_source = season_cache_status[target_season][2]
            all_records.extend(
                self.cache.get_player_records(
                    player_id=player_id,
                    league_id=league_id,
                    season=target_season,
                    source=resolved_db_source,
                )
            )
        all_records.sort(
            key=lambda rec: (
                -rec.season,
                -(rec.minutes if rec.minutes is not None else -1),
                rec.team_id,
            )
        )
        if not all_records:
            raise PlayerNotFoundError(
                f"Player {player_id} not found in league {league_id}."
            )

        candidates = all_records
        if season is not None:
            candidates = [rec for rec in candidates if rec.season == season]
            if not candidates:
                raise SeasonNotFoundError(
                    f"No records for player {player_id} in league {league_id} season {season}."
                )
        if team_id is not None:
            candidates = [rec for rec in candidates if rec.team_id == team_id]
            if not candidates:
                raise PlayerNotFoundError(
                    f"No record for player {player_id} with team_id={team_id} in league {league_id}"
                    + (f" season {season}." if season is not None else ".")
                )

        selected = candidates[0]
        cohort = self.cache.get_peer_group(
            league_id=selected.league_id,
            season=selected.season,
            position_group=selected.position_group,
            source=selected.source,
        )
        analytics = analyze_player_against_cohort(selected, cohort)

        selected_cached, selected_source, _, is_stale, ingestion_warnings = season_cache_status.get(
            selected.season, (True, selected.source, selected.source, False, [])
        )
        ingestion_warnings = list(ingestion_warnings)
        if (
            self._uses_live_provider()
            and selected.source == "api-football"
            and not self._has_full_season_snapshot(
                selected.league_id, selected.season, source=selected.source
            )
            and "partial_cohort_from_search" not in ingestion_warnings
        ):
            ingestion_warnings.append("partial_cohort_from_search")
        is_cached = selected_cached
        effective_source: DataSourceLiteral = (
            "sqlite-cache" if is_cached else selected_source
        )
        return (
            selected,
            all_records,
            cohort,
            analytics,
            is_cached,
            effective_source,
            is_stale,
            ingestion_warnings,
        )

    def _build_reliability(
        self,
        selected: NormalizedPlayerSeason,
        *,
        peer_group_size: int,
        is_cached: bool,
        effective_source: DataSourceLiteral,
        is_stale: bool = False,
        ingestion_warnings: list[str] | None = None,
    ):
        extra_warnings: list[str] = []
        if selected.position_group == "Unknown":
            extra_warnings.append("unknown_position_cohort")
        if ingestion_warnings:
            for warn in ingestion_warnings:
                if warn == "partial_cohort_from_search" or warn.startswith(
                    ("stale_cache_fallback:", "fallback_to_fixture:", "partial_pagination:")
                ):
                    extra_warnings.append(warn)
        return build_reliability_metadata(
            selected,
            is_cached=is_cached,
            is_stale=is_stale,
            peer_group_size=peer_group_size,
            source_override="sqlite-cache" if is_cached else effective_source,
            extra_warnings=extra_warnings,
            very_small_threshold=self.settings.very_small_sample_minutes,
            small_threshold=self.settings.small_sample_minutes,
        )

    def _compute_hidden_gem_for_context(
        self,
        *,
        selected: NormalizedPlayerSeason,
        all_records: list[NormalizedPlayerSeason],
        cohort: list[NormalizedPlayerSeason],
        analytics: PlayerAnalyticsResult,
        reliability: Any,
    ) -> tuple[HiddenGemResult, HiddenGemAssessment]:
        """Compute Hidden Gem assessment, incorporating prior active season trend if available."""
        prior_candidates = [
            rec
            for rec in all_records
            if rec.season < selected.season and rec.minutes is not None and rec.minutes > 0
        ]
        prior_perf_score: float | None = None
        if prior_candidates:
            # Prefer immediately preceding season, then highest minutes.
            prior_rec = max(
                prior_candidates,
                key=lambda r: (r.season, r.minutes or 0),
            )
            prior_cohort = self.cache.get_peer_group(
                league_id=prior_rec.league_id,
                season=prior_rec.season,
                position_group=prior_rec.position_group,
                source=prior_rec.source,
            )
            prior_analytics = analyze_player_against_cohort(prior_rec, prior_cohort)
            prior_perf_score, _, _ = compute_performance_component_score(prior_analytics)

        result = evaluate_hidden_gem(
            selected,
            analytics,
            cohort,
            reliability,
            prior_performance_score=prior_perf_score,
        )
        assessment = HiddenGemAssessment(
            version=result.version,
            score=result.score,
            signal_tier=result.signal_tier,
            signal_label=result.signal_label,
            confidence=result.confidence,
            market_value_included=result.market_value_included,
            position_group=result.position_group,
            data_coverage=result.data_coverage,
            sample_tier=result.sample_tier,  # type: ignore[arg-type]
            components=[
                HiddenGemComponent(
                    key=c.key,
                    label=c.label,
                    score=c.score,
                    base_weight=c.base_weight,
                    effective_weight=c.effective_weight,
                    available=c.available,
                    summary=c.summary,
                )
                for c in result.components
            ],
            highlights=list(result.highlights),
            warnings=list(result.warnings),
            disclaimer=result.disclaimer,
        )
        return result, assessment

    def get_player_profile(
        self,
        *,
        player_id: int,
        league_id: int | None = None,
        season: int | None = None,
        team_id: int | None = None,
    ) -> PlayerProfileResponse:
        """Assemble full single-player profile with metrics, reliability, Hidden Gem, and chart URLs."""
        target_league = league_id or self.settings.default_league_id
        selected, all_records, cohort, analytics, is_cached, effective_source, is_stale, ingestion_warnings = (
            self._resolve_player_context(
                player_id=player_id,
                league_id=target_league,
                season=season,
                team_id=team_id,
            )
        )

        reliability = self._build_reliability(
            selected,
            peer_group_size=analytics.peer_group_size,
            is_cached=is_cached,
            effective_source=effective_source,
            is_stale=is_stale,
            ingestion_warnings=ingestion_warnings,
        )
        _, hidden_gem = self._compute_hidden_gem_for_context(
            selected=selected,
            all_records=all_records,
            cohort=cohort,
            analytics=analytics,
            reliability=reliability,
        )

        available_seasons = [
            SeasonTeamOption(
                season=rec.season,
                team_id=rec.team_id,
                team_name=rec.team_name,
                league_id=rec.league_id,
                position_group=rec.position_group,
                minutes=rec.minutes,
            )
            for rec in all_records
        ]

        query_suffix = (
            f"?league_id={selected.league_id}"
            f"&season={selected.season}"
            f"&team_id={selected.team_id}"
        )
        available_charts = [
            ChartDescriptor(
                chart_type=chart_type,
                title=title,
                description=description,
                url=f"/api/players/{selected.player_id}/charts/{chart_type}{query_suffix}",
            )
            for chart_type, title, description in _CHART_CATALOG
        ]

        return PlayerProfileResponse(
            player=PlayerBio(
                id=selected.player_id,
                name=selected.player_name,
                firstname=selected.firstname,
                lastname=selected.lastname,
                age=selected.age,
                nationality=selected.nationality,
                height_cm=selected.height_cm,
                weight_kg=selected.weight_kg,
                photo=selected.photo,
                injured=selected.injured,
            ),
            selected_season=selected.season,
            selected_team_id=selected.team_id,
            selected_team_name=selected.team_name,
            league_id=selected.league_id,
            league_name=selected.league_name,
            available_seasons=available_seasons,
            position_group=selected.position_group,
            reliability=reliability,
            hidden_gem=hidden_gem,
            metrics=analytics.to_breakdowns(),
            available_charts=available_charts,
        )

    def get_player_hidden_gem(
        self,
        *,
        player_id: int,
        league_id: int | None = None,
        season: int | None = None,
        team_id: int | None = None,
        perturbation_delta: float = 0.05,
    ) -> HiddenGemDetailResponse:
        """Compute Hidden Gem Score v0.1 assessment plus +/- delta weight sensitivity analysis."""
        target_league = league_id or self.settings.default_league_id
        selected, all_records, cohort, analytics, is_cached, effective_source, is_stale, ingestion_warnings = (
            self._resolve_player_context(
                player_id=player_id,
                league_id=target_league,
                season=season,
                team_id=team_id,
            )
        )
        reliability = self._build_reliability(
            selected,
            peer_group_size=analytics.peer_group_size,
            is_cached=is_cached,
            effective_source=effective_source,
            is_stale=is_stale,
            ingestion_warnings=ingestion_warnings,
        )
        result, assessment = self._compute_hidden_gem_for_context(
            selected=selected,
            all_records=all_records,
            cohort=cohort,
            analytics=analytics,
            reliability=reliability,
        )
        sens_result = run_sensitivity_analysis(result, delta=perturbation_delta)
        sensitivity = HiddenGemSensitivity(
            perturbation_delta=sens_result.perturbation_delta,
            baseline_score=sens_result.baseline_score,
            min_score=sens_result.min_score,
            max_score=sens_result.max_score,
            max_abs_delta=sens_result.max_abs_delta,
            tier_stable=sens_result.tier_stable,
            scenarios=[
                HiddenGemSensitivityScenario(
                    name=s.name,
                    weights=s.weights,
                    score=s.score,
                    delta_from_baseline=s.delta_from_baseline,
                    signal_tier=s.signal_tier,
                )
                for s in sens_result.scenarios
            ],
        )
        return HiddenGemDetailResponse(
            player_id=selected.player_id,
            player_name=selected.player_name,
            selected_season=selected.season,
            selected_team_id=selected.team_id,
            selected_team_name=selected.team_name,
            league_id=selected.league_id,
            league_name=selected.league_name,
            reliability=reliability,
            assessment=assessment,
            sensitivity=sensitivity,
        )

    def get_player_chart(
        self,
        *,
        player_id: int,
        chart_type: ChartType,
        league_id: int | None = None,
        season: int | None = None,
        team_id: int | None = None,
    ) -> bytes:
        """Render a headless PNG chart for a player-team-season record."""
        from app.viz.charts import render_player_chart

        target_league = league_id or self.settings.default_league_id
        selected, all_records, _, analytics, is_cached, effective_source, is_stale, ingestion_warnings = (
            self._resolve_player_context(
                player_id=player_id,
                league_id=target_league,
                season=season,
                team_id=team_id,
            )
        )

        reliability = self._build_reliability(
            selected,
            peer_group_size=analytics.peer_group_size,
            is_cached=is_cached,
            effective_source=effective_source,
            is_stale=is_stale,
            ingestion_warnings=ingestion_warnings,
        )
        bundle = PlayerAnalyticsBundle(analytics=analytics, reliability=reliability)

        season_histories: list[SeasonTrendPoint] = []
        if chart_type == "trend":
            # Pick selected stint for selected.season, and primary (highest-minute) stint for other seasons.
            by_season: dict[int, NormalizedPlayerSeason] = {}
            for rec in all_records:
                if rec.season == selected.season:
                    by_season[rec.season] = selected
                elif rec.season not in by_season:
                    by_season[rec.season] = rec

            for season_year in sorted(by_season.keys()):
                rec = by_season[season_year]
                if rec.season == selected.season and rec.team_id == selected.team_id:
                    season_analytics = analytics
                else:
                    cohort = self.cache.get_peer_group(
                        league_id=rec.league_id,
                        season=rec.season,
                        position_group=rec.position_group,
                        source=rec.source,
                    )
                    season_analytics = analyze_player_against_cohort(rec, cohort)
                season_histories.append(
                    SeasonTrendPoint(
                        season=rec.season,
                        team_name=rec.team_name,
                        minutes=rec.minutes,
                        sample_tier=rec.sample_tier,
                        analytics=season_analytics,
                    )
                )

        return render_player_chart(
            chart_type,
            bundle,
            season_histories=season_histories,
        )

    def get_similar_players(
        self,
        *,
        player_id: int,
        league_id: int | None = None,
        season: int | None = None,
        team_id: int | None = None,
        top_k: int = 5,
        scaler: ScalerKind = "standard",
    ) -> SimilarPlayersResponse:
        """Find top-K stylistically similar players in the same (league, season, position) cohort."""
        target_league = league_id or self.settings.default_league_id
        selected, _, cohort, _, _, _, _, _ = self._resolve_player_context(
            player_id=player_id,
            league_id=target_league,
            season=season,
            team_id=team_id,
        )
        result = find_similar_players(selected, cohort, top_k=top_k, scaler=scaler)
        return SimilarPlayersResponse(
            player_id=selected.player_id,
            player_name=selected.player_name,
            selected_season=selected.season,
            selected_team_id=selected.team_id,
            selected_team_name=selected.team_name,
            league_id=selected.league_id,
            league_name=selected.league_name,
            position_group=selected.position_group,
            available=result.available,
            method=result.method,
            scaler=result.scaler,
            cohort_size=result.cohort_size,
            feature_count=result.feature_count,
            feature_coverage=result.feature_coverage,
            matches=[
                SimilarPlayerItem(
                    player_id=m.player_id,
                    player_name=m.player_name,
                    team_id=m.team_id,
                    team_name=m.team_name,
                    age=m.age,
                    season=m.season,
                    position_group=m.position_group,
                    minutes=m.minutes,
                    sample_tier=m.sample_tier,
                    similarity_score=m.similarity_score,
                    cosine_similarity=m.cosine_similarity,
                    shared_traits=list(m.shared_traits),
                    key_differences=list(m.key_differences),
                )
                for m in result.matches
            ],
            caveats=list(result.caveats),
            unavailable_reason=result.unavailable_reason,
        )

    def get_player_cluster(
        self,
        *,
        player_id: int,
        league_id: int | None = None,
        season: int | None = None,
        team_id: int | None = None,
        scaler: ScalerKind = "standard",
    ) -> PlayerClusterResponse:
        """Compute K-Means role archetype clustering for the player's active cohort."""
        target_league = league_id or self.settings.default_league_id
        selected, _, cohort, _, _, _, _, _ = self._resolve_player_context(
            player_id=player_id,
            league_id=target_league,
            season=season,
            team_id=team_id,
        )
        result = cluster_player_cohort(selected, cohort, scaler=scaler)
        validation = (
            ClusterValidationSummary(
                selected_k=result.validation.selected_k,
                silhouette_score=result.validation.silhouette_score,
                davies_bouldin_score=result.validation.davies_bouldin_score,
                candidate_scores=result.validation.candidate_scores,
            )
            if result.validation is not None
            else None
        )
        return PlayerClusterResponse(
            player_id=selected.player_id,
            player_name=selected.player_name,
            selected_season=selected.season,
            selected_team_id=selected.team_id,
            selected_team_name=selected.team_name,
            league_id=selected.league_id,
            league_name=selected.league_name,
            position_group=selected.position_group,
            available=result.available,
            method=result.method,
            scaler=result.scaler,
            cohort_size=result.cohort_size,
            player_cluster_id=result.player_cluster_id,
            player_archetype=result.player_archetype,
            player_pca_coords=result.player_pca_coords,
            validation=validation,
            clusters=[
                ClusterArchetype(
                    cluster_id=c.cluster_id,
                    label=c.label,
                    size=c.size,
                    top_traits=list(c.top_traits),
                    member_player_ids=list(c.member_player_ids),
                )
                for c in result.clusters
            ],
            caveats=list(result.caveats),
            unavailable_reason=result.unavailable_reason,
        )
