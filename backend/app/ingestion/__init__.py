"""Ingestion package exports."""

from app.ingestion.api_football import ApiFootballClient
from app.ingestion.base import FootballDataProvider, ProviderResponse, utc_now_iso
from app.ingestion.exceptions import (
    FixtureNotFoundError,
    IngestionError,
    MissingApiKeyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
    redact_secret,
)
from app.ingestion.local_fixture import LocalFixtureProvider
from app.ingestion.service import IngestionResult, IngestionService

__all__ = [
    "ApiFootballClient",
    "FixtureNotFoundError",
    "FootballDataProvider",
    "IngestionError",
    "IngestionResult",
    "IngestionService",
    "LocalFixtureProvider",
    "MissingApiKeyError",
    "ProviderAuthError",
    "ProviderPlanError",
    "ProviderQueryError",
    "ProviderRateLimitError",
    "ProviderResponse",
    "ProviderTransportError",
    "redact_secret",
    "utc_now_iso",
]
