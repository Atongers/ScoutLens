"""Ingestion exceptions and secret-redaction helpers."""

from __future__ import annotations


def redact_secret(text: str, secret: str | None) -> str:
    """Replace any occurrence of a non-empty secret with '***'."""
    if not text or not secret:
        return text
    stripped = secret.strip()
    if not stripped:
        return text
    return text.replace(secret, "***").replace(stripped, "***")


class IngestionError(Exception):
    """Base exception for data ingestion failures."""

    def __init__(
        self,
        message: str,
        *,
        source: str = "unknown",
        endpoint: str = "",
    ) -> None:
        self.message = message
        self.source = source
        self.endpoint = endpoint
        super().__init__(message)


class MissingApiKeyError(IngestionError):
    """Raised when a live provider request is attempted without an API key."""


class ProviderAuthError(IngestionError):
    """Raised on HTTP 401/403 or API-Football token/key authentication errors."""


class ProviderRateLimitError(IngestionError):
    """Raised when API-Football rate limits or daily quotas are exceeded."""

    def __init__(
        self,
        message: str,
        *,
        source: str = "unknown",
        endpoint: str = "",
        retryable: bool = True,
    ) -> None:
        self.retryable = retryable
        super().__init__(message, source=source, endpoint=endpoint)


class ProviderPlanError(IngestionError):
    """Raised when the configured API-Football plan cannot access a requested resource."""


class ProviderQueryError(IngestionError):
    """Raised on invalid query parameters or API-Football parameter validation errors."""


class ProviderTransportError(IngestionError):
    """Raised on network errors, timeouts, HTTP >= 500, or invalid JSON payloads."""


class FixtureNotFoundError(IngestionError):
    """Raised when local fixture directory or fixture JSON files are missing/corrupt."""


class OptionalDependencyError(IngestionError, ImportError):
    """Raised when an optional ingestion extra (e.g. [soccerdata]) is not installed."""

    def __init__(
        self,
        message: str,
        *,
        package: str,
        source: str = "unknown",
        endpoint: str = "",
    ) -> None:
        self.package = package
        self.message = message
        self.source = source
        self.endpoint = endpoint
        ImportError.__init__(self, message, name=package)
