"""FastAPI REST endpoints for ScoutLens v0.1 MVP."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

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
from app.ml.features import ScalerKind
from app.schemas.api import (
    ChartType,
    CompetitionInfo,
    HealthResponse,
    HiddenGemDetailResponse,
    PlayerClusterResponse,
    PlayerProfileResponse,
    PlayerSearchResponse,
    SeasonsResponse,
    SimilarPlayersResponse,
)
from app.services.scout_service import (
    CompetitionNotFoundError,
    InvalidFilterError,
    PlayerNotFoundError,
    ScoutService,
    SeasonNotFoundError,
)

router = APIRouter(prefix="/api", tags=["scoutlens"])

_T = TypeVar("_T")


def get_scout_service(request: Request) -> ScoutService:
    """Resolve the application-scoped ScoutService from FastAPI state."""
    service: ScoutService | None = getattr(request.app.state, "scout_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="ScoutService is not initialized.")
    return service


def _execute_service_call(service: ScoutService, fn: Callable[[], _T]) -> _T:
    """Translate domain and ingestion exceptions into clean, secret-safe HTTP errors."""
    secret = service.settings.get_api_key_value()
    try:
        return fn()
    except (PlayerNotFoundError, SeasonNotFoundError, CompetitionNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidFilterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderQueryError as exc:
        raise HTTPException(status_code=400, detail=redact_secret(str(exc), secret)) from exc
    except ProviderRateLimitError as exc:
        raise HTTPException(status_code=429, detail=redact_secret(str(exc), secret)) from exc
    except ProviderPlanError as exc:
        raise HTTPException(status_code=403, detail=redact_secret(str(exc), secret)) from exc
    except (MissingApiKeyError, ProviderAuthError) as exc:
        raise HTTPException(status_code=503, detail=redact_secret(str(exc), secret)) from exc
    except (ProviderTransportError, FixtureNotFoundError, IngestionError) as exc:
        raise HTTPException(status_code=502, detail=redact_secret(str(exc), secret)) from exc


@router.get("/health", response_model=HealthResponse)
def health(service: ScoutService = Depends(get_scout_service)) -> HealthResponse:
    """Return service health, configured data mode, and SQLite cache readiness."""
    return service.get_health()


@router.get("/competitions", response_model=list[CompetitionInfo])
def list_competitions(
    service: ScoutService = Depends(get_scout_service),
) -> list[CompetitionInfo]:
    """List supported competitions and season cache counts."""
    return _execute_service_call(service, service.get_competitions)


@router.get("/seasons", response_model=SeasonsResponse)
def list_seasons(
    league_id: int = Query(default=140, gt=0),
    service: ScoutService = Depends(get_scout_service),
) -> SeasonsResponse:
    """List available seasons for a competition."""
    return _execute_service_call(service, lambda: service.get_seasons(league_id=league_id))


@router.get("/players/search", response_model=PlayerSearchResponse)
def search_players(
    q: str = Query(default=""),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    position: str | None = Query(default=None),
    service: ScoutService = Depends(get_scout_service),
) -> PlayerSearchResponse:
    """Search players by name, competition, season, and normalized position group."""
    return _execute_service_call(
        service,
        lambda: service.search_players(
            q=q,
            league_id=league_id,
            season=season,
            position=position,
        ),
    )


@router.get("/players/{player_id}", response_model=PlayerProfileResponse)
def get_player_profile(
    player_id: int = Path(..., gt=0),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    team_id: int | None = Query(default=None, gt=0),
    service: ScoutService = Depends(get_scout_service),
) -> PlayerProfileResponse:
    """Return full player bio, raw/per-90/percentile metrics, reliability, Hidden Gem, and charts."""
    return _execute_service_call(
        service,
        lambda: service.get_player_profile(
            player_id=player_id,
            league_id=league_id,
            season=season,
            team_id=team_id,
        ),
    )


@router.get("/players/{player_id}/hidden-gem", response_model=HiddenGemDetailResponse)
def get_player_hidden_gem(
    player_id: int = Path(..., gt=0),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    team_id: int | None = Query(default=None, gt=0),
    delta: float = Query(default=0.05, ge=0.01, le=0.20),
    service: ScoutService = Depends(get_scout_service),
) -> HiddenGemDetailResponse:
    """Return transparent Hidden Gem Score v0.1 breakdown and weight sensitivity analysis."""
    return _execute_service_call(
        service,
        lambda: service.get_player_hidden_gem(
            player_id=player_id,
            league_id=league_id,
            season=season,
            team_id=team_id,
            perturbation_delta=delta,
        ),
    )


@router.get("/players/{player_id}/similar", response_model=SimilarPlayersResponse)
def get_similar_players(
    player_id: int = Path(..., gt=0),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    team_id: int | None = Query(default=None, gt=0),
    top_k: int = Query(default=5, ge=1, le=20),
    scaler: ScalerKind = Query(default="standard"),
    service: ScoutService = Depends(get_scout_service),
) -> SimilarPlayersResponse:
    """Return top-K stylistically similar players within the same position cohort."""
    return _execute_service_call(
        service,
        lambda: service.get_similar_players(
            player_id=player_id,
            league_id=league_id,
            season=season,
            team_id=team_id,
            top_k=top_k,
            scaler=scaler,
        ),
    )


@router.get("/players/{player_id}/cluster", response_model=PlayerClusterResponse)
def get_player_cluster(
    player_id: int = Path(..., gt=0),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    team_id: int | None = Query(default=None, gt=0),
    scaler: ScalerKind = Query(default="standard"),
    service: ScoutService = Depends(get_scout_service),
) -> PlayerClusterResponse:
    """Return K-Means role archetype assignment and cohort cluster validation metrics."""
    return _execute_service_call(
        service,
        lambda: service.get_player_cluster(
            player_id=player_id,
            league_id=league_id,
            season=season,
            team_id=team_id,
            scaler=scaler,
        ),
    )


@router.get(
    "/players/{player_id}/charts/{chart_type}",
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "Rendered mplsoccer PNG chart.",
        }
    },
)
def get_player_chart(
    chart_type: ChartType,
    player_id: int = Path(..., gt=0),
    league_id: int = Query(default=140, gt=0),
    season: int | None = Query(default=None, ge=1900, le=2100),
    team_id: int | None = Query(default=None, gt=0),
    service: ScoutService = Depends(get_scout_service),
) -> Response:
    """Render and return a headless PNG chart for the requested player stint."""
    png_bytes = _execute_service_call(
        service,
        lambda: service.get_player_chart(
            player_id=player_id,
            chart_type=chart_type,
            league_id=league_id,
            season=season,
            team_id=team_id,
        ),
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )
