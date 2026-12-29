"""Cache-first ingestion coordinator routing between SQLite, live API, and local fixtures."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import Settings
from app.ingestion.api_football import ApiFootballClient
from app.ingestion.base import ProviderResponse, utc_now_iso
from app.ingestion.exceptions import (
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderRateLimitError,
    ProviderTransportError,
    redact_secret,
)
from app.ingestion.local_fixture import LocalFixtureProvider
from app.ingestion.soccerdata_provider import SoccerDataProvider
from app.schemas.player import NormalizedPlayerSeason
from app.schemas.provider import DataSourceLiteral, ProviderSourceLiteral, RawSnapshot
from app.storage.protocol import CacheRepositoryProtocol
from app.storage.repository import compute_params_hash
from app.validation.pipeline import validate_and_normalize_response

logger = logging.getLogger(__name__)


class IngestionResult(BaseModel):
    """Structured outcome returned by IngestionService operations."""

    records: list[NormalizedPlayerSeason] = Field(default_factory=list)
    source: DataSourceLiteral
    data_source: ProviderSourceLiteral | None = None
    is_cached: bool
    fetched_at: str
    fallback_used: bool = False
    is_stale: bool = False
    cache_status: Literal["fresh", "stale", "live", "fixture"] = "fresh"
    rejected_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class IngestionService:
    """Coordinates SQLite cache-first lookup, mode routing, validation, and audit logging."""

    def __init__(
        self,
        settings: Settings,
        cache: CacheRepositoryProtocol,
        live_client: ApiFootballClient | None = None,
        fixture_provider: LocalFixtureProvider | None = None,
        soccerdata_provider: SoccerDataProvider | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.fixture_provider = fixture_provider or LocalFixtureProvider(settings.fixtures_dir)
        self.soccerdata_provider = soccerdata_provider or SoccerDataProvider(settings)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._metrics_lock = threading.Lock()
        self._inflight_registry_lock = threading.Lock()
        self._inflight_locks: dict[tuple[int, int, str, str], threading.Lock] = {}
        self._cache_hits = 0
        self._cache_misses = 0
        self._stale_hits = 0
        self._auto_fallback_until: dict[tuple[int, int], datetime] = {}
        self.live_client = live_client
        if self.live_client is None and settings.has_api_key:
            self.live_client = ApiFootballClient(
                api_key=settings.get_api_key_value(),
                base_url=settings.api_football_base_url,
                timeout=settings.request_timeout_seconds,
                max_pages=settings.max_pages_per_query,
                page_delay=settings.api_page_delay_seconds,
                max_retries=settings.api_max_retries,
                retry_base_delay=settings.api_retry_base_delay_seconds,
                retry_max_delay=settings.api_retry_max_delay_seconds,
            )

    def _get_inflight_lock(self, key: tuple[int, int, str, str]) -> threading.Lock:
        with self._inflight_registry_lock:
            lock = self._inflight_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._inflight_locks[key] = lock
            return lock

    def record_cache_hit(self, *, stale: bool = False) -> None:
        """Record a fresh or stale cache hit thread-safely."""
        with self._metrics_lock:
            if stale:
                self._stale_hits += 1
            else:
                self._cache_hits += 1

    def record_cache_miss(self) -> None:
        """Record a cache miss triggering provider fetch thread-safely."""
        with self._metrics_lock:
            self._cache_misses += 1

    def get_cache_metrics(self) -> dict[str, int]:
        """Return a snapshot of in-process cache hit/miss counters."""
        with self._metrics_lock:
            return {
                "cache_hits": self._cache_hits,
                "cache_misses": self._cache_misses,
                "stale_hits": self._stale_hits,
            }

    @staticmethod
    def _canonical_players_params(
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "league": int(league_id),
            "season": int(season),
        }
        if search is not None and search.strip():
            params["search"] = search.strip().lower()
        if player_id is not None:
            params["id"] = int(player_id)
        return params

    def _query_matching_records(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
        source: str | None = None,
    ) -> list[NormalizedPlayerSeason]:
        if player_id is not None:
            return self.cache.get_player_records(
                player_id=player_id,
                league_id=league_id,
                season=season,
                source=source,
            )
        return self.cache.query_players(
            league_id=league_id,
            season=season,
            search=search,
            source=source,
        )

    def _uses_live_provider(self) -> bool:
        return self.settings.data_mode == "live" or (
            self.settings.data_mode == "auto"
            and self.live_client is not None
            and self.settings.has_api_key
        )

    def _uses_soccerdata_provider(self) -> bool:
        return self.settings.data_mode == "soccerdata"

    def _uses_remote_provider(self) -> bool:
        return self._uses_live_provider() or self._uses_soccerdata_provider()

    def primary_source(self) -> ProviderSourceLiteral:
        """Return canonical provider source identifier for the active runtime mode."""
        if self._uses_soccerdata_provider():
            return "soccerdata"
        if self._uses_live_provider():
            return "api-football"
        return "local-fixture"

    def _now_utc(self) -> datetime:
        now_dt = self._clock()
        if now_dt.tzinfo is None:
            return now_dt.replace(tzinfo=UTC)
        return now_dt.astimezone(UTC)

    def _is_in_auto_fallback_cooldown(self, league_id: int, season: int) -> bool:
        key = (int(league_id), int(season))
        with self._metrics_lock:
            until = self._auto_fallback_until.get(key)
            if until is None:
                return False
            if self._now_utc() >= until:
                self._auto_fallback_until.pop(key, None)
                return False
            return True

    def _set_auto_fallback_cooldown(self, league_id: int, season: int) -> None:
        cooldown_seconds = self.settings.auto_fallback_cooldown_seconds
        key = (int(league_id), int(season))
        with self._metrics_lock:
            if cooldown_seconds <= 0:
                self._auto_fallback_until.pop(key, None)
            else:
                self._auto_fallback_until[key] = self._now_utc() + timedelta(
                    seconds=cooldown_seconds
                )

    def _clear_auto_fallback_cooldown(self, league_id: int, season: int) -> None:
        key = (int(league_id), int(season))
        with self._metrics_lock:
            self._auto_fallback_until.pop(key, None)

    def _get_ttl_seconds_for_season(self, season: int) -> int:
        if not self.settings.default_seasons:
            return self.settings.cache_ttl_active_season_seconds
        active_season = max(self.settings.default_seasons)
        if season >= active_season:
            return self.settings.cache_ttl_active_season_seconds
        return self.settings.cache_ttl_completed_season_seconds

    @staticmethod
    def _parse_iso_utc(raw: str) -> datetime | None:
        cleaned = raw.strip()
        if not cleaned:
            return None
        if cleaned.endswith("Z"):
            cleaned = f"{cleaned[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(cleaned)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    def is_timestamp_expired(
        self,
        fetched_at: str,
        season: int,
        *,
        source: str | None = None,
    ) -> bool:
        """Return True when a fetched_at timestamp exceeded its season-specific TTL."""
        if not self._uses_remote_provider() and source == "local-fixture":
            return False
        ttl_seconds = self._get_ttl_seconds_for_season(season)
        if ttl_seconds <= 0:
            return False
        fetched_dt = self._parse_iso_utc(fetched_at)
        if fetched_dt is None:
            return False
        return (self._now_utc() - fetched_dt).total_seconds() >= ttl_seconds

    def _is_snapshot_expired(self, snapshot: RawSnapshot, season: int) -> bool:
        """Return True when a live/stale snapshot exceeded its season-specific TTL."""
        return self.is_timestamp_expired(snapshot.fetched_at, season, source=snapshot.source)

    def _materialize_snapshot_records(
        self,
        snapshot: RawSnapshot,
        *,
        league_id: int,
        season: int,
        search: str | None,
        player_id: int | None,
        reused_full_snapshot: bool,
    ) -> list[NormalizedPlayerSeason]:
        records = self._query_matching_records(
            league_id=league_id,
            season=season,
            search=search,
            player_id=player_id,
            source=snapshot.source,
        )
        # Avoid re-validating and upserting an already-materialized full-season
        # snapshot when a filtered query legitimately matches 0 rows.
        should_materialize = (
            not self.cache.has_cached_season(league_id, season, source=snapshot.source)
            if reused_full_snapshot
            else True
        )
        if not records and snapshot.payload.get("response") and should_materialize:
            validation = validate_and_normalize_response(
                snapshot.payload,
                source=snapshot.source,
                fetched_at=snapshot.fetched_at,
                very_small_threshold=self.settings.very_small_sample_minutes,
                small_threshold=self.settings.small_sample_minutes,
            )
            if validation.records:
                self.cache.upsert_player_season_stats(validation.records)
            records = self._query_matching_records(
                league_id=league_id,
                season=season,
                search=search,
                player_id=player_id,
                source=snapshot.source,
            )
        return records

    def _fetch_from_provider(
        self,
        *,
        league_id: int,
        season: int,
        search: str | None,
        player_id: int | None,
        allow_fixture_fallback: bool = True,
    ) -> tuple[ProviderResponse, bool, list[str]]:
        """Execute provider selection and fallback according to settings.data_mode."""
        mode = self.settings.data_mode
        warnings: list[str] = []

        if mode == "fixture":
            response = self.fixture_provider.fetch_players(
                league_id=league_id,
                season=season,
                search=search,
                player_id=player_id,
            )
            return response, False, warnings

        if mode == "soccerdata":
            response = self.soccerdata_provider.fetch_players(
                league_id=league_id,
                season=season,
                search=None,
                player_id=None,
            )
            return response, False, warnings

        # Live API-Football /players rejects search strings < 4 chars, so fetch full league
        # roster when search is short and let SQLite cache satisfy the short query locally.
        live_search = search
        if live_search is not None and len(live_search.strip()) < 4:
            live_search = None

        if mode == "live":
            if self.live_client is None:
                raise MissingApiKeyError(
                    "Live mode requires an API_KEY; none is configured.",
                    source="api-football",
                    endpoint="/players",
                )
            response = self.live_client.fetch_players(
                league_id=league_id,
                season=season,
                search=live_search,
                player_id=player_id,
            )
            return response, False, warnings

        # mode == "auto"
        if self.live_client is None or not self.settings.has_api_key:
            response = self.fixture_provider.fetch_players(
                league_id=league_id,
                season=season,
                search=search,
                player_id=player_id,
            )
            return response, False, warnings

        try:
            response = self.live_client.fetch_players(
                league_id=league_id,
                season=season,
                search=live_search,
                player_id=player_id,
            )
            return response, False, warnings
        except (
            MissingApiKeyError,
            ProviderAuthError,
            ProviderPlanError,
            ProviderRateLimitError,
            ProviderTransportError,
        ) as exc:
            if not allow_fixture_fallback:
                raise
            safe_reason = redact_secret(str(exc), self.settings.get_api_key_value())
            logger.warning(
                "Live API-Football fetch failed (%s); falling back to local fixtures.",
                safe_reason,
            )
            warnings.append(f"fallback_to_fixture:{type(exc).__name__}")
            response = self.fixture_provider.fetch_players(
                league_id=league_id,
                season=season,
                search=None if (search is not None and len(search.strip()) < 4) else search,
                player_id=player_id,
            )
            return response, True, warnings

    def ingest_players(
        self,
        league_id: int = 140,
        season: int = 2026,
        search: str | None = None,
        player_id: int | None = None,
        force_refresh: bool = False,
    ) -> IngestionResult:
        """Fetch, validate, and cache player-season statistics with single-flight locking."""
        cleaned_search = search.strip() if search is not None and search.strip() else None
        uses_live_provider = self._uses_live_provider()
        uses_soccerdata = self._uses_soccerdata_provider()
        target_source = self.primary_source()
        is_short_live_search = (
            cleaned_search is not None
            and len(cleaned_search) < 4
            and uses_live_provider
        )
        fetch_full_league_snapshot = is_short_live_search or uses_soccerdata

        # In live/auto mode with <4-char search or soccerdata full-league scrapes, cache
        # at the full league-season grain and filter locally against SQLite/Postgres.
        snapshot_params = self._canonical_players_params(
            league_id=league_id,
            season=season,
            search=None if fetch_full_league_snapshot else cleaned_search,
            player_id=None if uses_soccerdata else player_id,
        )
        params_hash = compute_params_hash(snapshot_params)

        # Coalesce concurrent cache misses for the same key so parallel requests hit upstream once.
        inflight_key = (int(league_id), int(season), params_hash, target_source)
        with self._get_inflight_lock(inflight_key):
            return self._ingest_players_locked(
                league_id=league_id,
                season=season,
                cleaned_search=cleaned_search,
                player_id=player_id,
                force_refresh=force_refresh,
                uses_live_provider=uses_live_provider,
                uses_soccerdata=uses_soccerdata,
                target_source=target_source,
                fetch_full_league_snapshot=fetch_full_league_snapshot,
                snapshot_params=snapshot_params,
                params_hash=params_hash,
            )

    def _ingest_players_locked(
        self,
        *,
        league_id: int,
        season: int,
        cleaned_search: str | None,
        player_id: int | None,
        force_refresh: bool,
        uses_live_provider: bool,
        uses_soccerdata: bool,
        target_source: ProviderSourceLiteral,
        fetch_full_league_snapshot: bool,
        snapshot_params: dict[str, Any],
        params_hash: str,
    ) -> IngestionResult:
        cached_snapshot = self.cache.get_raw_snapshot(
            "/players", params_hash, source=target_source
        )
        reused_full_snapshot = uses_soccerdata and (
            cleaned_search is not None or player_id is not None
        )
        if cached_snapshot is None and (cleaned_search is not None or player_id is not None):
            full_season_hash = compute_params_hash(
                self._canonical_players_params(league_id=league_id, season=season)
            )
            full_snapshot = self.cache.get_raw_snapshot(
                "/players", full_season_hash, source=target_source
            )
            if full_snapshot is not None:
                is_truncated = bool(
                    (full_snapshot.payload.get("paging") or {}).get("truncated", False)
                )
                if player_id is None:
                    cached_snapshot = full_snapshot
                    reused_full_snapshot = True
                elif not is_truncated or self.cache.get_player_records(
                    player_id=player_id,
                    league_id=league_id,
                    season=season,
                    source=target_source,
                ):
                    cached_snapshot = full_snapshot
                    reused_full_snapshot = True

        stale_candidate: RawSnapshot | None = None
        if cached_snapshot is not None:
            if not force_refresh and not self._is_snapshot_expired(cached_snapshot, season):
                self.record_cache_hit(stale=False)
                records = self._materialize_snapshot_records(
                    cached_snapshot,
                    league_id=league_id,
                    season=season,
                    search=cleaned_search,
                    player_id=player_id,
                    reused_full_snapshot=reused_full_snapshot,
                )
                return IngestionResult(
                    records=records,
                    source="sqlite-cache",
                    data_source=cached_snapshot.source,
                    is_cached=True,
                    fetched_at=cached_snapshot.fetched_at,
                    fallback_used=False,
                    is_stale=False,
                    cache_status="fresh",
                )
            stale_candidate = cached_snapshot

        # Avoid hammering live API-Football repeatedly during auto-fallback cooldown.
        if (
            self.settings.data_mode == "auto"
            and target_source == "api-football"
            and cached_snapshot is None
            and not force_refresh
            and self._is_in_auto_fallback_cooldown(league_id, season)
        ):
            fixture_snapshot = self.cache.get_raw_snapshot(
                "/players", params_hash, source="local-fixture"
            )
            fixture_reused_full = False
            if fixture_snapshot is None and (cleaned_search is not None or player_id is not None):
                full_fixture_hash = compute_params_hash(
                    self._canonical_players_params(league_id=league_id, season=season)
                )
                fixture_snapshot = self.cache.get_raw_snapshot(
                    "/players", full_fixture_hash, source="local-fixture"
                )
                fixture_reused_full = fixture_snapshot is not None
            if fixture_snapshot is not None:
                self.record_cache_hit(stale=False)
                fixture_records = self._materialize_snapshot_records(
                    fixture_snapshot,
                    league_id=league_id,
                    season=season,
                    search=cleaned_search,
                    player_id=player_id,
                    reused_full_snapshot=fixture_reused_full,
                )
                return IngestionResult(
                    records=fixture_records,
                    source="local-fixture",
                    data_source="local-fixture",
                    is_cached=True,
                    fetched_at=fixture_snapshot.fetched_at,
                    fallback_used=True,
                    is_stale=False,
                    cache_status="fixture",
                    warnings=["auto_fallback_cooldown_active"],
                )
            fixture_resp = self.fixture_provider.fetch_players(
                league_id=league_id,
                season=season,
                search=None if fetch_full_league_snapshot else cleaned_search,
                player_id=player_id,
            )
            fixture_val = validate_and_normalize_response(
                fixture_resp.payload,
                source="local-fixture",
                fetched_at=fixture_resp.fetched_at,
                very_small_threshold=self.settings.very_small_sample_minutes,
                small_threshold=self.settings.small_sample_minutes,
            )
            self.cache.save_raw_snapshot(
                endpoint="/players",
                params_hash=params_hash,
                payload=fixture_resp.payload,
                source="local-fixture",
                fetched_at=fixture_resp.fetched_at,
                params=snapshot_params,
            )
            if fetch_full_league_snapshot or (cleaned_search is None and player_id is None):
                self.cache.replace_season_source_stats(
                    league_id, season, "local-fixture", fixture_val.records
                )
            else:
                self.cache.upsert_player_season_stats(fixture_val.records)
            return IngestionResult(
                records=(
                    self._query_matching_records(
                        league_id=league_id,
                        season=season,
                        search=cleaned_search,
                        player_id=player_id,
                        source="local-fixture",
                    )
                    if fetch_full_league_snapshot and (cleaned_search is not None or player_id is not None)
                    else fixture_val.records
                ),
                source="local-fixture",
                data_source="local-fixture",
                is_cached=False,
                fetched_at=fixture_resp.fetched_at,
                fallback_used=True,
                is_stale=False,
                cache_status="fixture",
                rejected_count=fixture_val.rejected_count,
                warnings=["auto_fallback_cooldown_active", *fixture_val.warnings],
            )

        self.record_cache_miss()
        run_id = str(uuid.uuid4())
        started_at = utc_now_iso()
        secret = self.settings.get_api_key_value()

        try:
            response, fallback_used, provider_warnings = self._fetch_from_provider(
                league_id=league_id,
                season=season,
                search=cleaned_search,
                player_id=player_id,
                allow_fixture_fallback=stale_candidate is None,
            )
        except Exception as exc:
            safe_error = redact_secret(str(exc), secret)
            if stale_candidate is not None and isinstance(
                exc, (ProviderRateLimitError, ProviderTransportError)
            ):
                self.record_cache_hit(stale=True)
                warning_msg = f"stale_cache_fallback:{type(exc).__name__}"
                logger.warning(
                    "Live refresh failed for league=%s season=%s (%s); serving stale cache from %s.",
                    league_id,
                    season,
                    safe_error,
                    stale_candidate.fetched_at,
                )
                self.cache.record_ingestion_run(
                    run_id=run_id,
                    league_id=league_id,
                    season=season,
                    source=stale_candidate.source,
                    status="fallback",
                    records_fetched=0,
                    records_upserted=0,
                    warnings_count=1,
                    error_message=safe_error,
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                )
                stale_records = self._materialize_snapshot_records(
                    stale_candidate,
                    league_id=league_id,
                    season=season,
                    search=cleaned_search,
                    player_id=player_id,
                    reused_full_snapshot=reused_full_snapshot,
                )
                return IngestionResult(
                    records=stale_records,
                    source="sqlite-cache",
                    data_source=stale_candidate.source,
                    is_cached=True,
                    fetched_at=stale_candidate.fetched_at,
                    fallback_used=True,
                    is_stale=True,
                    cache_status="stale",
                    warnings=[warning_msg],
                )

            failed_source = getattr(exc, "source", None)
            if failed_source not in ("api-football", "local-fixture", "soccerdata"):
                if uses_soccerdata:
                    failed_source = "soccerdata"
                else:
                    failed_source = "api-football" if uses_live_provider else "local-fixture"
            self.cache.record_ingestion_run(
                run_id=run_id,
                league_id=league_id,
                season=season,
                source=failed_source,
                status="failed",
                records_fetched=0,
                records_upserted=0,
                warnings_count=0,
                error_message=safe_error,
                started_at=started_at,
                finished_at=utc_now_iso(),
            )
            raise

        validation = validate_and_normalize_response(
            response.payload,
            source=response.source,
            fetched_at=response.fetched_at,
            very_small_threshold=self.settings.very_small_sample_minutes,
            small_threshold=self.settings.small_sample_minutes,
        )

        # Store snapshot under the canonical params actually fetched (full league for short live search or soccerdata).
        effective_params = self._canonical_players_params(
            league_id=league_id,
            season=season,
            search=None if fetch_full_league_snapshot else cleaned_search,
            player_id=None if uses_soccerdata else player_id,
        )
        effective_hash = compute_params_hash(effective_params)

        self.cache.save_raw_snapshot(
            endpoint="/players",
            params_hash=effective_hash,
            payload=response.payload,
            source=response.source,
            fetched_at=response.fetched_at,
            params=effective_params,
        )
        paging_meta = response.payload.get("paging") or {}
        is_truncated = bool(paging_meta.get("truncated", False))
        partial_error = paging_meta.get("partial_error")
        is_full_season_fetch = fetch_full_league_snapshot or (
            cleaned_search is None and player_id is None
        )
        if is_full_season_fetch and not is_truncated and validation.records:
            upserted_count = self.cache.replace_season_source_stats(
                league_id,
                season,
                response.source,
                validation.records,
            )
        else:
            upserted_count = self.cache.upsert_player_season_stats(validation.records)

        if self.settings.data_mode == "auto" and target_source == "api-football":
            if fallback_used and response.source == "local-fixture":
                self._set_auto_fallback_cooldown(league_id, season)
            elif response.source == "api-football":
                self._clear_auto_fallback_cooldown(league_id, season)

        all_warnings = [*provider_warnings, *validation.warnings]
        if partial_error:
            all_warnings.append(f"partial_pagination:{partial_error}")
        if fallback_used:
            status = "fallback"
        elif validation.rejected_count > 0 or partial_error:
            status = "partial"
        else:
            status = "success"

        raw_count = len(response.payload.get("response") or [])
        self.cache.record_ingestion_run(
            run_id=run_id,
            league_id=league_id,
            season=season,
            source=response.source,
            status=status,
            records_fetched=raw_count,
            records_upserted=upserted_count,
            warnings_count=len(all_warnings),
            error_message="; ".join(provider_warnings) if provider_warnings else None,
            started_at=started_at,
            finished_at=utc_now_iso(),
        )

        # Filter to requested query (e.g. <4-char search or full-league soccerdata fetch).
        if fetch_full_league_snapshot and (cleaned_search is not None or player_id is not None):
            result_records = self._query_matching_records(
                league_id=league_id,
                season=season,
                search=cleaned_search,
                player_id=player_id,
                source=response.source,
            )
        else:
            result_records = validation.records

        cache_status: Literal["fresh", "stale", "live", "fixture"] = (
            "fixture" if fallback_used or response.source == "local-fixture" else "live"
        )
        return IngestionResult(
            records=result_records,
            source=response.source,
            data_source=response.source,
            is_cached=False,
            fetched_at=response.fetched_at,
            fallback_used=fallback_used,
            is_stale=False,
            cache_status=cache_status,
            rejected_count=validation.rejected_count,
            warnings=all_warnings,
        )

    def ensure_season_cached(
        self,
        league_id: int = 140,
        season: int = 2026,
        force_refresh: bool = False,
    ) -> IngestionResult:
        """Ensure the complete (league_id, season) dataset is ingested and cached."""
        return self.ingest_players(
            league_id=league_id,
            season=season,
            search=None,
            player_id=None,
            force_refresh=force_refresh,
        )
