"""FastAPI application entrypoint for the AG News headline classifier."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
import hmac
import logging
import os
from pathlib import Path
import time

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Status, StatusCode
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .batch_store import (
    BatchStore,
    EmbeddedBatchWorker,
    LocalBatchStore,
    S3BatchStore,
    create_batch_store,
)
from .model_service import ModelNotLoadedError, ModelService
from .schemas import (
    BatchJobStatusResponse,
    BatchJobSubmitResponse,
    BatchPredictRequest,
    HealthResponse,
    MetricsResponse,
    PredictRequest,
    PredictResponse,
)
from .telemetry import TelemetryStore, create_tracer_provider, get_trace_id

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_ORIGIN = "http://localhost:5173"
DEFAULT_PREDICT_RATE_LIMIT = "30/minute"
ORIGIN_VERIFY_HEADER = "x-origin-verify"
_TRUTHY_ENV_VALUES = {"1", "true", "yes", "on"}


def get_client_ip(request: Request) -> str:
    """Resolve real client IP behind reverse proxies via X-Forwarded-For or X-Real-IP."""
    forwarded_for = request.headers.get("x-forwarded-for", "").strip()
    if forwarded_for:
        first_ip = forwarded_for.split(",", 1)[0].strip()
        if first_ip:
            return first_ip

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip

    return get_remote_address(request)


def is_embedded_worker_enabled(explicit: bool | None = None) -> bool:
    """Return True when single-container in-process batch execution is enabled."""
    if explicit is not None:
        return explicit
    for env_name in ("ENABLE_EMBEDDED_WORKER", "ENABLE_IN_PROCESS_WORKER"):
        raw = os.getenv(env_name)
        if raw is not None and raw.strip():
            return raw.strip().lower() in _TRUTHY_ENV_VALUES
    return False


def is_inline_batch_enabled(explicit: bool | None = None) -> bool:
    """Return True when /api/batch should finish local jobs synchronously (serverless mode)."""
    if explicit is not None:
        return explicit
    raw = os.getenv("ENABLE_INLINE_BATCH")
    if raw is not None and raw.strip():
        return raw.strip().lower() in _TRUTHY_ENV_VALUES
    return False


def get_origin_verify_token(explicit: str | None = None) -> str:
    """Return shared CloudFront->Lambda origin verification secret when configured."""
    if explicit is not None:
        return explicit.strip()
    return os.getenv("ORIGIN_VERIFY_TOKEN", "").strip()


def get_git_commit() -> str | None:
    """Return deployed git commit SHA from environment variables, if present."""
    commit = (
        os.getenv("RENDER_GIT_COMMIT", "").strip()
        or os.getenv("GIT_COMMIT", "").strip()
    )
    return commit or None


limiter = Limiter(key_func=get_client_ip, headers_enabled=True)


def get_predict_rate_limit() -> str:
    """Return configured rate limit for POST /api/predict (defaults to 30/minute)."""
    value = os.getenv("PREDICT_RATE_LIMIT", DEFAULT_PREDICT_RATE_LIMIT).strip()
    return value or DEFAULT_PREDICT_RATE_LIMIT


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
    """Return a clean JSON 429 response with Retry-After and rate-limit headers."""
    response = JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={"detail": "Rate limit exceeded. Please wait a moment and try again."},
    )
    limiter_obj = getattr(request.app.state, "limiter", None)
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if limiter_obj is not None and view_rate_limit is not None:
        if getattr(limiter_obj, "_headers_enabled", False):
            response = limiter_obj._inject_headers(response, view_rate_limit)
        else:
            window_stats = limiter_obj.limiter.get_window_stats(
                view_rate_limit[0], *view_rate_limit[1]
            )
            reset_in = 1 + window_stats[0]
            response.headers["X-RateLimit-Limit"] = str(view_rate_limit[0].amount)
            response.headers["X-RateLimit-Remaining"] = str(window_stats[1])
            response.headers["X-RateLimit-Reset"] = str(reset_in)
            response.headers["Retry-After"] = str(max(1, int(reset_in - time.time())))
    if "Retry-After" not in response.headers:
        response.headers["Retry-After"] = "60"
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


def _get_or_init_batch_store(
    fastapi_app: FastAPI, batch_queue_dir: Path | str | None = None
) -> BatchStore:
    """Retrieve the configured batch store from app state or create one lazily."""
    existing = getattr(fastapi_app.state, "batch_store", None)
    if existing is not None:
        return existing
    created = create_batch_store(queue_dir=batch_queue_dir)
    fastapi_app.state.batch_store = created
    return created


def create_app(
    *,
    model_dir: Path | str | None = None,
    frontend_dist_dir: Path | str | None = None,
    allowed_origins: Sequence[str] | str | None = None,
    limiter_instance: Limiter | None = None,
    batch_store: BatchStore | None = None,
    batch_queue_dir: Path | str | None = None,
    telemetry_store: TelemetryStore | None = None,
    tracer_provider: TracerProvider | None = None,
    enable_embedded_worker: bool | None = None,
    enable_inline_batch: bool | None = None,
    origin_verify_token: str | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    active_telemetry = telemetry_store or TelemetryStore()
    active_tracer_provider = tracer_provider or create_tracer_provider(set_global=False)
    active_tracer = active_tracer_provider.get_tracer("ag-news-api")
    embedded_worker_flag = is_embedded_worker_enabled(enable_embedded_worker)
    inline_batch_flag = is_inline_batch_enabled(enable_inline_batch)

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
        active_store = (
            batch_store
            if batch_store is not None
            else create_batch_store(queue_dir=batch_queue_dir)
        )
        fastapi_app.state.batch_store = active_store

        embedded_worker: EmbeddedBatchWorker | None = None
        if (
            embedded_worker_flag
            and isinstance(active_store, LocalBatchStore)
            and service.is_loaded
        ):
            embedded_worker = EmbeddedBatchWorker(
                store=active_store,
                model_service=service,
            )
            embedded_worker.start()
        fastapi_app.state.embedded_worker = embedded_worker

        try:
            yield
        finally:
            if embedded_worker is not None:
                embedded_worker.stop()
            fastapi_app.state.embedded_worker = None
            fastapi_app.state.model_service = None
            if batch_store is None:
                fastapi_app.state.batch_store = None
            if hasattr(active_tracer_provider, "force_flush"):
                try:
                    active_tracer_provider.force_flush(timeout_millis=1000)
                except Exception:  # pragma: no cover - defensive flush
                    pass

    fastapi_app = FastAPI(
        title="AG News Classifier API",
        description="Real-time news headline classification across World, Sports, Business, and Sci/Tech.",
        version="1.0.0",
        lifespan=lifespan,
    )

    active_limiter = limiter_instance or limiter
    fastapi_app.state.limiter = active_limiter
    fastapi_app.state.telemetry_store = active_telemetry
    fastapi_app.state.tracer_provider = active_tracer_provider
    fastapi_app.state.tracer = active_tracer
    if batch_store is not None:
        fastapi_app.state.batch_store = batch_store
    fastapi_app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @fastapi_app.middleware("http")
    async def telemetry_middleware(request: Request, call_next) -> Response:
        start_time = time.perf_counter()
        span_name = f"{request.method} {request.url.path}"
        with active_tracer.start_as_current_span(span_name) as span:
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.target", request.url.path)
            trace_id = get_trace_id(span)
            try:
                response = await call_next(request)
            except Exception as exc:
                duration_ms = (time.perf_counter() - start_time) * 1000.0
                span.set_attribute("http.status_code", 500)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                span.record_exception(exc)
                active_telemetry.record_request(
                    path=request.url.path,
                    method=request.method,
                    status_code=500,
                    duration_ms=duration_ms,
                    trace_id=trace_id,
                    category=getattr(request.state, "predicted_category", None),
                )
                raise

            duration_ms = (time.perf_counter() - start_time) * 1000.0
            category = getattr(request.state, "predicted_category", None)
            span.set_attribute("http.status_code", response.status_code)
            if category is not None:
                span.set_attribute("ag_news.predicted_category", category)
            if response.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR))

            response.headers["X-Trace-Id"] = trace_id
            active_telemetry.record_request(
                path=request.url.path,
                method=request.method,
                status_code=response.status_code,
                duration_ms=duration_ms,
                trace_id=trace_id,
                category=category,
            )
            return response

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=parse_allowed_origins(allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @fastapi_app.middleware("http")
    async def security_and_origin_middleware(request: Request, call_next) -> Response:
        expected_token = get_origin_verify_token(origin_verify_token)
        if expected_token:
            provided_token = request.headers.get(ORIGIN_VERIFY_HEADER, "")
            if not hmac.compare_digest(provided_token, expected_token):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={
                        "detail": "Forbidden: missing or invalid origin verification header."
                    },
                )
        response = await call_next(request)
        if (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        ):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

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
            return HealthResponse(
                status="degraded",
                model_loaded=False,
                git_commit=get_git_commit(),
            )
        return HealthResponse(**service.health_status(), git_commit=get_git_commit())

    @fastapi_app.post(
        "/api/predict",
        response_model=PredictResponse,
        tags=["Inference"],
        summary="Classify a news headline",
    )
    @active_limiter.limit(get_predict_rate_limit)
    async def predict(
        request: Request,
        payload: PredictRequest,
        response: Response,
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

        request.state.predicted_category = result["predicted_category"]
        telemetry: TelemetryStore | None = getattr(
            request.app.state, "telemetry_store", None
        )
        if telemetry is not None:
            telemetry.record_prediction(result["predicted_category"])

        return PredictResponse(**result)

    @fastapi_app.post(
        "/api/batch",
        response_model=BatchJobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Batch"],
        summary="Submit an asynchronous batch prediction job",
    )
    async def submit_batch(
        request: Request,
        payload: BatchPredictRequest,
        response: Response,
    ) -> BatchJobSubmitResponse:
        store = _get_or_init_batch_store(
            request.app, batch_queue_dir=batch_queue_dir
        )
        service: ModelService | None = getattr(
            request.app.state, "model_service", None
        )

        if isinstance(store, S3BatchStore):
            if service is None or not service.is_loaded:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Model is unavailable because artifacts are not loaded.",
                )
            job_summary = store.submit_and_process_job(
                payload.headlines, service, job_id=payload.job_id
            )
        else:
            job_summary = store.submit_job(payload.headlines, job_id=payload.job_id)

        if job_summary["idempotent_replay"]:
            response.status_code = status.HTTP_200_OK
        else:
            response.status_code = status.HTTP_202_ACCEPTED
            telemetry: TelemetryStore | None = getattr(
                request.app.state, "telemetry_store", None
            )
            if telemetry is not None:
                telemetry.record_batch_job()
            if (
                inline_batch_flag
                and isinstance(store, LocalBatchStore)
                and service is not None
                and service.is_loaded
            ):
                store.process_next_job(service)
                completed = store.get_job(job_summary["job_id"])
                if completed is not None:
                    job_summary["status"] = completed["status"]
            else:
                embedded_worker: EmbeddedBatchWorker | None = getattr(
                    request.app.state, "embedded_worker", None
                )
                if embedded_worker is not None:
                    embedded_worker.notify()

        return BatchJobSubmitResponse(**job_summary)

    @fastapi_app.get(
        "/api/batch/{job_id}",
        response_model=BatchJobStatusResponse,
        tags=["Batch"],
        summary="Get status and results of a batch prediction job",
    )
    async def get_batch_status(
        request: Request,
        job_id: str,
    ) -> BatchJobStatusResponse:
        store = _get_or_init_batch_store(
            request.app, batch_queue_dir=batch_queue_dir
        )
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Batch job '{job_id}' not found.",
            )
        return BatchJobStatusResponse(**job)

    @fastapi_app.get(
        "/api/metrics",
        response_model=MetricsResponse,
        tags=["System"],
        summary="Return operational metrics, SLO targets, and queue statistics",
    )
    async def metrics(request: Request) -> MetricsResponse:
        service: ModelService | None = getattr(
            request.app.state, "model_service", None
        )
        telemetry: TelemetryStore = getattr(
            request.app.state, "telemetry_store", active_telemetry
        )
        store = _get_or_init_batch_store(
            request.app, batch_queue_dir=batch_queue_dir
        )
        snapshot = telemetry.snapshot(
            model_version=service.model_version if service is not None else None,
            queue_stats=store.queue_stats(),
        )
        return MetricsResponse(**snapshot)

    dist_dir = resolve_frontend_dist_dir(frontend_dist_dir)
    if dist_dir.is_dir():
        _mount_frontend_spa(fastapi_app, dist_dir)

    return fastapi_app


app = create_app()
