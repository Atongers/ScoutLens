"""API-Football v3 HTTP client adapter."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.ingestion.base import ProviderResponse, utc_now_iso
from app.ingestion.exceptions import (
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
    redact_secret,
)


class ApiFootballClient:
    """HTTP client for API-Football v3 (https://v3.football.api-sports.io)."""

    DEFAULT_BASE_URL = "https://v3.football.api-sports.io"
    _MAX_RETRY_AFTER_SECONDS = 60.0

    def __init__(
        self,
        api_key: str | None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 15.0,
        max_pages: int = 10,
        page_delay: float = 0.0,
        max_retries: int = 3,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 8.0,
        sleep_fn: Callable[[float], None] | None = None,
        jitter_fn: Callable[[float, float], float] | None = None,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.base_url = base_url.strip().rstrip("/") or self.DEFAULT_BASE_URL
        self.timeout = timeout
        self.max_pages = max(1, max_pages)
        self.page_delay = max(0.0, float(page_delay))
        self.max_retries = max(0, max_retries)
        self.retry_base_delay = max(0.01, float(retry_base_delay))
        self.retry_max_delay = max(self.retry_base_delay, float(retry_max_delay))
        self._sleep = sleep_fn or time.sleep
        self._jitter = jitter_fn or random.uniform
        self._owns_client = client is None
        self._client = (
            client
            if client is not None
            else httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=transport,
            )
        )

    def __repr__(self) -> str:
        key_state = "'***'" if self._api_key else "None"
        return (
            f"ApiFootballClient(api_key={key_state}, base_url={self.base_url!r}, "
            f"timeout={self.timeout!r}, max_pages={self.max_pages!r})"
        )

    def __enter__(self) -> ApiFootballClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying httpx.Client if owned by this instance."""
        if self._owns_client:
            self._client.close()

    def _require_api_key(self, endpoint: str) -> str:
        if not self._api_key:
            raise MissingApiKeyError(
                "API-Football key is missing or empty; configure API_KEY or use fixture mode.",
                source="api-football",
                endpoint=endpoint,
            )
        return self._api_key

    def _safe_message(self, message: str) -> str:
        return redact_secret(message, self._api_key)

    @staticmethod
    def _is_daily_quota_error(text: str) -> bool:
        """Return True for non-retryable daily request-limit exhaustion messages."""
        lowered = text.lower()
        return any(
            marker in lowered
            for marker in (
                "limit for the day",
                "daily limit",
                "daily request",
                "requests per day",
                "per day",
            )
        )

    @classmethod
    def _classify_api_errors(
        cls,
        errors: Any,
        endpoint: str,
        api_key: str | None,
    ) -> None:
        """Inspect API-Football v3 HTTP 200 'errors' field (list or dict)."""
        if not errors:
            return

        if isinstance(errors, dict):
            lowered_keys = {str(k).strip().lower(): str(v) for k, v in errors.items()}
            detail = redact_secret(
                "; ".join(f"{k}: {v}" for k, v in errors.items()),
                api_key,
            )
            joined_keys = " ".join(lowered_keys.keys())
            joined_values = " ".join(val.strip().lower() for val in lowered_keys.values())
            # Classify rate limits first (daily quota errors often mention "upgrade your plan"),
            # then plan restrictions before generic "access" auth checks.
            if any(tok in joined_keys for tok in ("ratelimit", "rate_limit", "requests")) or any(
                tok in joined_values
                for tok in (
                    "rate limit",
                    "ratelimit",
                    "rate_limit",
                    "too many requests",
                    "request limit",
                )
            ):
                raise ProviderRateLimitError(
                    f"API-Football rate limit exceeded: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                    retryable=not cls._is_daily_quota_error(detail),
                )
            if "plan" in joined_keys or "plan" in joined_values:
                raise ProviderPlanError(
                    f"API-Football plan restriction: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                )
            if any(tok in joined_keys for tok in ("token", "key", "access")) or any(
                tok in joined_values
                for tok in ("token", "api key", "access denied", "unauthorized", "invalid key")
            ):
                raise ProviderAuthError(
                    f"API-Football authentication error: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                )
            raise ProviderQueryError(
                f"API-Football query error: {detail}",
                source="api-football",
                endpoint=endpoint,
            )

        if isinstance(errors, list):
            detail = redact_secret("; ".join(str(item) for item in errors), api_key)
            lowered = detail.lower()
            if any(
                tok in lowered
                for tok in (
                    "rate limit",
                    "ratelimit",
                    "rate_limit",
                    "too many requests",
                    "request limit",
                )
            ):
                raise ProviderRateLimitError(
                    f"API-Football rate limit exceeded: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                    retryable=not cls._is_daily_quota_error(detail),
                )
            if "plan" in lowered:
                raise ProviderPlanError(
                    f"API-Football plan restriction: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                )
            if any(
                tok in lowered
                for tok in ("token", "api key", "access denied", "unauthorized", "invalid key")
            ):
                raise ProviderAuthError(
                    f"API-Football authentication error: {detail}",
                    source="api-football",
                    endpoint=endpoint,
                )
            raise ProviderQueryError(
                f"API-Football query error: {detail}",
                source="api-football",
                endpoint=endpoint,
            )

        detail = redact_secret(str(errors), api_key)
        raise ProviderQueryError(
            f"API-Football error: {detail}",
            source="api-football",
            endpoint=endpoint,
        )

    @staticmethod
    def _extract_rate_limit_remaining(headers: httpx.Headers) -> int | None:
        for header_name in ("x-ratelimit-requests-remaining", "x-ratelimit-remaining"):
            raw = headers.get(header_name)
            if raw is not None:
                try:
                    return int(raw.strip())
                except ValueError:
                    return None
        return None

    @classmethod
    def _parse_retry_after(cls, headers: httpx.Headers) -> float | None:
        raw = headers.get("retry-after")
        if raw is None or not raw.strip():
            return None
        cleaned = raw.strip()
        try:
            seconds = float(cleaned)
        except ValueError:
            try:
                parsed_dt = parsedate_to_datetime(cleaned)
            except (TypeError, ValueError):
                return None
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=UTC)
            seconds = (parsed_dt - datetime.now(UTC)).total_seconds()
        if seconds <= 0:
            return None
        return min(seconds, cls._MAX_RETRY_AFTER_SECONDS)

    def _compute_retry_delay(self, attempt: int, retry_after: float | None = None) -> float:
        """Compute bounded exponential backoff with jitter, respecting Retry-After."""
        exp_delay = min(self.retry_max_delay, self.retry_base_delay * (2**attempt))
        jitter = float(self._jitter(0.0, exp_delay * 0.5))
        backoff = min(self.retry_max_delay, exp_delay + max(0.0, jitter))
        if retry_after is not None:
            return min(self._MAX_RETRY_AFTER_SECONDS, max(backoff, retry_after))
        return backoff

    def _request_once(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], int | None]:
        api_key = self._require_api_key(endpoint)
        url = f"{self.base_url}{endpoint}"
        headers = {
            "x-apisports-key": api_key,
            "Accept": "application/json",
        }
        try:
            response = self._client.get(url, params=params or {}, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderTransportError(
                self._safe_message(f"Transport error requesting {endpoint}: {exc}"),
                source="api-football",
                endpoint=endpoint,
            ) from exc

        status = response.status_code
        if status in (401, 403):
            raise ProviderAuthError(
                self._safe_message(f"HTTP {status} authentication failure on {endpoint}"),
                source="api-football",
                endpoint=endpoint,
            )
        if status == 429:
            retry_after = self._parse_retry_after(response.headers)
            exc = ProviderRateLimitError(
                self._safe_message(f"HTTP 429 rate limit exceeded on {endpoint}"),
                source="api-football",
                endpoint=endpoint,
            )
            exc._retry_after = retry_after  # type: ignore[attr-defined]
            raise exc
        if status in (400, 404, 422):
            raise ProviderQueryError(
                self._safe_message(f"HTTP {status} invalid query on {endpoint}"),
                source="api-football",
                endpoint=endpoint,
            )
        if status >= 500:
            raise ProviderTransportError(
                self._safe_message(f"HTTP {status} upstream server error on {endpoint}"),
                source="api-football",
                endpoint=endpoint,
            )
        if status >= 400:
            raise ProviderQueryError(
                self._safe_message(f"HTTP {status} unexpected client error on {endpoint}"),
                source="api-football",
                endpoint=endpoint,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderQueryError(
                self._safe_message(f"Invalid JSON returned by {endpoint}: {exc}"),
                source="api-football",
                endpoint=endpoint,
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderTransportError(
                f"Expected JSON object payload from {endpoint}, got {type(payload).__name__}",
                source="api-football",
                endpoint=endpoint,
            )

        self._classify_api_errors(payload.get("errors"), endpoint, self._api_key)
        rate_limit_remaining = self._extract_rate_limit_remaining(response.headers)
        return payload, rate_limit_remaining

    def _request(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], int | None]:
        """Execute a GET request with bounded retries on transient transport/5xx/429 failures."""
        logger = logging.getLogger(__name__)
        for attempt in range(self.max_retries + 1):
            try:
                return self._request_once(endpoint, params=params)
            except (ProviderTransportError, ProviderRateLimitError) as exc:
                if isinstance(exc, ProviderRateLimitError) and not getattr(exc, "retryable", True):
                    raise
                if attempt >= self.max_retries:
                    raise
                retry_after = getattr(exc, "_retry_after", None)
                delay = self._compute_retry_delay(attempt, retry_after=retry_after)
                logger.warning(
                    "Transient API-Football failure on %s (attempt %d/%d): %s; retrying in %.2fs",
                    endpoint,
                    attempt + 1,
                    self.max_retries + 1,
                    self._safe_message(str(exc)),
                    delay,
                )
                self._sleep(delay)
        raise AssertionError("Unreachable retry exit")

    def fetch_leagues(
        self,
        league_id: int = 140,
        season: int | None = None,
    ) -> ProviderResponse:
        """Fetch competition and season metadata from /leagues."""
        endpoint = "/leagues"
        if league_id <= 0:
            raise ProviderQueryError(
                f"league_id must be positive, got {league_id}",
                source="api-football",
                endpoint=endpoint,
            )
        params: dict[str, Any] = {"id": league_id}
        if season is not None:
            if season < 1900:
                raise ProviderQueryError(
                    f"season must be >= 1900, got {season}",
                    source="api-football",
                    endpoint=endpoint,
                )
            params["season"] = season

        payload, remaining = self._request(endpoint, params=params)
        return ProviderResponse(
            payload=payload,
            source="api-football",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
            pages_fetched=1,
            rate_limit_remaining=remaining,
        )

    def fetch_player_seasons(
        self,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Fetch available player statistics seasons from /players/seasons."""
        endpoint = "/players/seasons"
        params: dict[str, Any] = {}
        if player_id is not None:
            if player_id <= 0:
                raise ProviderQueryError(
                    f"player_id must be positive, got {player_id}",
                    source="api-football",
                    endpoint=endpoint,
                )
            params["player"] = player_id

        payload, remaining = self._request(endpoint, params=params)
        return ProviderResponse(
            payload=payload,
            source="api-football",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=params,
            pages_fetched=1,
            rate_limit_remaining=remaining,
        )

    def fetch_players(
        self,
        league_id: int,
        season: int,
        search: str | None = None,
        player_id: int | None = None,
    ) -> ProviderResponse:
        """Fetch player statistics from /players with pagination and search guards."""
        endpoint = "/players"
        self._require_api_key(endpoint)

        if league_id <= 0:
            raise ProviderQueryError(
                f"league_id must be positive, got {league_id}",
                source="api-football",
                endpoint=endpoint,
            )
        if season < 1900:
            raise ProviderQueryError(
                f"season must be >= 1900, got {season}",
                source="api-football",
                endpoint=endpoint,
            )

        normalized_search = search.strip() if search is not None else None
        if normalized_search == "":
            normalized_search = None
        if normalized_search is not None and len(normalized_search) < 4:
            raise ProviderQueryError(
                "Live /players search requires at least 4 characters.",
                source="api-football",
                endpoint=endpoint,
            )

        if player_id is not None and player_id <= 0:
            raise ProviderQueryError(
                f"player_id must be positive, got {player_id}",
                source="api-football",
                endpoint=endpoint,
            )

        base_params: dict[str, Any] = {"league": league_id, "season": season}
        if normalized_search is not None:
            base_params["search"] = normalized_search
        if player_id is not None:
            base_params["id"] = player_id

        page_1_params = {**base_params, "page": 1}
        first_payload, remaining = self._request(endpoint, params=page_1_params)

        paging = first_payload.get("paging") or {}
        current = int(paging.get("current", 1) or 1)
        total = int(paging.get("total", 1) or 1)
        all_items = list(first_payload.get("response") or [])
        pages_fetched = 1
        partial_error: str | None = None
        logger = logging.getLogger(__name__)

        while current < total and pages_fetched < self.max_pages:
            next_page = current + 1
            if self.page_delay > 0:
                self._sleep(self.page_delay)
            try:
                next_payload, next_remaining = self._request(
                    endpoint,
                    params={**base_params, "page": next_page},
                )
            except (ProviderRateLimitError, ProviderTransportError) as exc:
                logger.warning(
                    "Pagination interrupted at page %d/%d (%s); preserving %d records from %d page(s).",
                    next_page,
                    total,
                    self._safe_message(str(exc)),
                    len(all_items),
                    pages_fetched,
                )
                partial_error = type(exc).__name__
                break
            if next_remaining is not None:
                remaining = next_remaining
            all_items.extend(next_payload.get("response") or [])
            pages_fetched += 1

            next_paging = next_payload.get("paging") or {}
            next_current = int(next_paging.get("current", next_page) or next_page)
            if next_current <= current:
                break
            current = next_current

        paging_meta: dict[str, Any] = {
            "current": 1,
            "total": 1,
            "pages_fetched": pages_fetched,
            "pages_total": total,
            "truncated": (current < total) or (partial_error is not None),
        }
        if partial_error is not None:
            paging_meta["partial_error"] = partial_error

        merged_payload = {
            "get": first_payload.get("get", "players"),
            "parameters": first_payload.get("parameters", base_params),
            "errors": [],
            "results": len(all_items),
            "paging": paging_meta,
            "response": all_items,
        }
        return ProviderResponse(
            payload=merged_payload,
            source="api-football",
            fetched_at=utc_now_iso(),
            endpoint=endpoint,
            params=base_params,
            pages_fetched=pages_fetched,
            rate_limit_remaining=remaining,
        )
