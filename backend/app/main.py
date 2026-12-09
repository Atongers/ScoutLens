"""FastAPI application factory and lifespan management for ScoutLens."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as api_router
from app.config import Settings, get_settings
from app.ingestion.service import IngestionService
from app.middleware import (
    RateLimitMiddleware,
    RequestTracingMiddleware,
    SecurityHeadersMiddleware,
)
from app.observability import configure_logging
from app.services.scout_service import ScoutService
from app.storage.factory import create_cache_repository
from app.version import get_app_version


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the ScoutLens FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cache = create_cache_repository(resolved_settings)
        cache.initialize()
        ingestion = IngestionService(resolved_settings, cache)
        scout_service = ScoutService(resolved_settings, cache, ingestion)
        scout_service.warm_default_seasons()

        app.state.settings = resolved_settings
        app.state.cache = cache
        app.state.ingestion = ingestion
        app.state.scout_service = scout_service
        try:
            yield
        finally:
            if ingestion.live_client is not None:
                ingestion.live_client.close()
            cache.close()

    app = FastAPI(
        title="ScoutLens API",
        version=get_app_version(),
        description="Football Player Intelligence Platform API.",
        lifespan=lifespan,
    )

    cors_origins = list(resolved_settings.cors_origins)
    if "http://localhost:3000" in cors_origins and "http://127.0.0.1:3000" not in cors_origins:
        cors_origins.append("http://127.0.0.1:3000")

    # Starlette puts each newly added middleware outside earlier entries.
    # Register these first so CORS wraps them and handles preflight itself.
    app.add_middleware(
        RateLimitMiddleware,
        enabled=resolved_settings.rate_limit_enabled,
        requests_per_window=resolved_settings.rate_limit_per_minute,
        window_seconds=resolved_settings.rate_limit_window_seconds,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
    )
    # Register RequestTracingMiddleware last so it sits outermost around CORS and rate limits.
    app.add_middleware(RequestTracingMiddleware)

    app.include_router(api_router)
    return app


app = create_app()
