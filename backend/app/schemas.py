"""Pydantic v2 request and response schemas for the AG News API."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class PredictRequest(BaseModel):
    """Request payload for classifying a news headline."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {"headline": "Apple unveils new M4 chip with faster neural engine"}
            ]
        },
    )

    headline: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="News headline text to classify into World, Sports, Business, or Sci/Tech.",
    )


class PredictResponse(BaseModel):
    """Response payload returning the predicted category and class probabilities."""

    model_config = ConfigDict(protected_namespaces=())

    headline: str
    predicted_category: str
    confidence: float
    probabilities: dict[str, float]
    model_version: str


class HealthResponse(BaseModel):
    """Response payload describing service health, model state, and metrics."""

    model_config = ConfigDict(protected_namespaces=())

    status: str
    model_loaded: bool
    model_version: str | None = None
    model_type: str | None = None
    classes: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    git_commit: str | None = None


BatchHeadline = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=5, max_length=500),
]


class BatchPredictRequest(BaseModel):
    """Request payload for submitting an asynchronous batch classification job."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "job_id": "daily-digest-2026-12-05",
                    "headlines": [
                        "Apple unveils new M4 chip with faster neural engine",
                        "Federal Reserve holds interest rates steady amid cooling inflation",
                    ],
                }
            ]
        }
    )

    headlines: list[BatchHeadline] = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="List of 1 to 1000 news headlines (each 5-500 characters after trimming).",
    )
    job_id: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z0-9_-]{4,64}$",
        description="Optional client-supplied idempotency key (4-64 alphanumeric, '_' or '-' chars).",
    )


class BatchJobSubmitResponse(BaseModel):
    """Response payload returned when a batch classification job is accepted or replayed."""

    job_id: str
    status: str
    total_headlines: int
    created_at: str
    idempotent_replay: bool = False


class BatchJobStatusResponse(BaseModel):
    """Response payload describing batch job progress, counts, errors, and predictions."""

    job_id: str
    status: str
    total_headlines: int
    processed_count: int = 0
    attempts: int = 0
    created_at: str
    updated_at: str
    error: str | None = None
    category_counts: dict[str, int] = Field(default_factory=dict)
    results: list[PredictResponse] = Field(default_factory=list)


class LatencyStats(BaseModel):
    """Rolling request latency summary in milliseconds."""

    p50: float = 0.0
    p95: float = 0.0
    mean: float = 0.0


class SloTargets(BaseModel):
    """Service-level objective thresholds for API latency and availability."""

    p95_latency_ms: float = 300.0
    max_error_rate: float = 0.01


class MetricsResponse(BaseModel):
    """Operational telemetry, SLO targets, category counts, and batch queue snapshot."""

    model_config = ConfigDict(protected_namespaces=())

    service: str
    model_version: str | None = None
    uptime_seconds: float
    requests_total: int
    predict_requests_total: int
    batch_jobs_total: int
    error_count: int
    error_rate: float
    latency_ms: LatencyStats
    slo_targets: SloTargets = Field(default_factory=SloTargets)
    category_distribution: dict[str, int] = Field(default_factory=dict)
    queue: dict[str, Any] = Field(default_factory=dict)
