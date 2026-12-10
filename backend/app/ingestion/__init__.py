"""Ingestion package exports."""

from app.ingestion.api_football import ApiFootballClient
from app.ingestion.base import FootballDataProvider, ProviderResponse, utc_now_iso
from app.ingestion.exceptions import (
    FixtureNotFoundError,
    IngestionError,
    MissingApiKeyError,
    OptionalDependencyError,
    ProviderAuthError,
    ProviderPlanError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderTransportError,
    redact_secret,
)
from app.ingestion.local_fixture import LocalFixtureProvider
from app.ingestion.service import IngestionResult, IngestionService
from app.ingestion.soccerdata_provider import SoccerDataProvider

__all__ = [
    "ApiFootballClient",
    "FixtureNotFoundError",
    "FootballDataProvider",
    "IngestionError",
    "IngestionResult",
    "IngestionService",
    "LocalFixtureProvider",
    "MissingApiKeyError",
    "OptionalDependencyError",
    "ProviderAuthError",
    "ProviderPlanError",
    "ProviderQueryError",
    "ProviderRateLimitError",
    "ProviderResponse",
    "ProviderTransportError",
    "SoccerDataProvider",
    "redact_secret",
    "utc_now_iso",
]
