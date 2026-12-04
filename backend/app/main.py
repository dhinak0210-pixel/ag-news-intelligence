"""FastAPI application entrypoint for the AG News headline classifier."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .model_service import ModelNotLoadedError, ModelService
from .schemas import HealthResponse, PredictRequest, PredictResponse

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_ORIGIN = "http://localhost:5173"
limiter = Limiter(key_func=get_remote_address)


def parse_allowed_origins(allowed_origins: Sequence[str] | str | None = None) -> list[str]:
    """Parse comma-separated or sequence CORS origins with a strict local default."""
    if isinstance(allowed_origins, str):
        raw_values = allowed_origins.split(",")
    elif allowed_origins is not None:
        raw_values = list(allowed_origins)
    else:
        raw_values = os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGIN).split(",")

    origins = [origin.strip() for origin in raw_values if origin.strip()]
    return origins or [DEFAULT_ALLOWED_ORIGIN]


def resolve_frontend_dist_dir(frontend_dist_dir: Path | str | None = None) -> Path:
    """Resolve the built frontend dist directory if present."""
    if frontend_dist_dir is not None:
        return Path(frontend_dist_dir)

    env_dist = os.getenv("FRONTEND_DIST_DIR", "").strip()
    if env_dist:
        return Path(env_dist)

    repo_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if repo_dist.exists():
        return repo_dist

    container_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if container_dist.exists():
        return container_dist

    return repo_dist


async def rate_limit_exceeded_handler(
    request: Request, exc: RateLimitExceeded
) -> JSONResponse:
    """Return a clean JSON 429 response when a client exceeds the rate limit."""
    response = JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={"detail": "Rate limit exceeded. Please wait a moment and try again."},
    )
    limiter_obj = getattr(request.app.state, "limiter", None)
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if limiter_obj is not None and view_rate_limit is not None:
        response = limiter_obj._inject_headers(response, view_rate_limit)
    return response


def _mount_frontend_spa(app: FastAPI, dist_dir: Path) -> None:
    """Mount built static assets and serve SPA fallback for non-API GET routes."""
    dist_root = dist_dir.resolve()
    index_html = dist_root / "index.html"
    assets_dir = dist_root / "assets"

    if assets_dir.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="frontend-assets",
        )

    @app.get("/", include_in_schema=False)
    async def serve_spa_root() -> FileResponse:
        if not index_html.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Frontend entrypoint not found.",
            )
        return FileResponse(index_html)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Not Found",
            )

        candidate = (dist_root / full_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return FileResponse(candidate)

        if index_html.is_file():
            return FileResponse(index_html)

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not Found",
        )


def create_app(
    *,
    model_dir: Path | str | None = None,
    frontend_dist_dir: Path | str | None = None,
    allowed_origins: Sequence[str] | str | None = None,
    limiter_instance: Limiter | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        service = ModelService(model_dir=model_dir)
        try:
            service.load()
            logger.info(
                "Loaded AG News model version %s from %s",
                service.model_version,
                service.model_dir,
            )
        except ModelNotLoadedError as exc:
            logger.error("Model artifacts unavailable at startup: %s", exc)
        fastapi_app.state.model_service = service
        yield
        fastapi_app.state.model_service = None

    fastapi_app = FastAPI(
        title="AG News Classifier API",
        description="Real-time news headline classification across World, Sports, Business, and Sci/Tech.",
        version="1.0.0",
        lifespan=lifespan,
    )

    active_limiter = limiter_instance or limiter
    fastapi_app.state.limiter = active_limiter
    fastapi_app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=parse_allowed_origins(allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @fastapi_app.get(
        "/api/health",
        response_model=HealthResponse,
        tags=["System"],
        summary="Check API and model health",
    )
    async def health(request: Request) -> HealthResponse:
        service: ModelService | None = getattr(
            request.app.state, "model_service", None
        )
        if service is None:
            return HealthResponse(status="degraded", model_loaded=False)
        return HealthResponse(**service.health_status())

    @fastapi_app.post(
        "/api/predict",
        response_model=PredictResponse,
        tags=["Inference"],
        summary="Classify a news headline",
    )
    @active_limiter.limit("30/minute")
    async def predict(
        request: Request,
        payload: PredictRequest,
    ) -> PredictResponse:
        service: ModelService | None = getattr(
            request.app.state, "model_service", None
        )
        if service is None or not service.is_loaded:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Model is unavailable because artifacts are not loaded.",
            )

        try:
            result = service.predict(payload.headline)
        except ModelNotLoadedError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Model is unavailable because artifacts are not loaded.",
            ) from exc

        return PredictResponse(**result)

    dist_dir = resolve_frontend_dist_dir(frontend_dist_dir)
    if dist_dir.is_dir():
        _mount_frontend_spa(fastapi_app, dist_dir)

    return fastapi_app


app = create_app()
