"""OpenTelemetry tracing, operational metrics store, and structured JSON access logging."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import logging
import math
import os
import threading
import time
from typing import Any
import uuid

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from .model_service import EXPECTED_CLASSES

DEFAULT_SERVICE_NAME = "ag-news-api"
SLO_P95_LATENCY_MS = 300.0
SLO_MAX_ERROR_RATE = 0.01

access_logger = logging.getLogger("ag_news.access")
module_logger = logging.getLogger(__name__)


def _normalize_otlp_traces_endpoint(raw_endpoint: str) -> str:
    """Ensure an OTLP HTTP base endpoint targets the /v1/traces ingestion path."""
    cleaned = raw_endpoint.strip().rstrip("/")
    if cleaned.endswith("/v1/traces"):
        return cleaned
    return f"{cleaned}/v1/traces"


def create_tracer_provider(
    *,
    service_name: str = DEFAULT_SERVICE_NAME,
    otlp_endpoint: str | None = None,
    set_global: bool = False,
) -> TracerProvider:
    """Create an OpenTelemetry TracerProvider, attaching OTLP export only when configured."""
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    raw_endpoint = (
        otlp_endpoint
        if otlp_endpoint is not None
        else os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    ).strip()

    if raw_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(
                endpoint=_normalize_otlp_traces_endpoint(raw_endpoint)
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except Exception as exc:  # pragma: no cover - defensive fallback
            module_logger.warning("Failed to configure OTLP span exporter: %s", exc)

    if set_global and isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
        trace.set_tracer_provider(provider)

    return provider


def get_trace_id(span: trace.Span | None = None) -> str:
    """Return a 32-character hexadecimal trace ID from the active OpenTelemetry span."""
    active_span = span if span is not None else trace.get_current_span()
    ctx = active_span.get_span_context() if active_span is not None else None
    if ctx is not None and ctx.is_valid and ctx.trace_id:
        return format(ctx.trace_id, "032x")
    return uuid.uuid4().hex


def _percentile(sorted_values: list[float], quantile: float) -> float:
    """Compute linear-interpolated quantile over a pre-sorted list of floats."""
    count = len(sorted_values)
    if count == 0:
        return 0.0
    if count == 1:
        return sorted_values[0]

    position = (count - 1) * quantile
    lower_idx = int(math.floor(position))
    upper_idx = int(math.ceil(position))
    if lower_idx == upper_idx:
        return sorted_values[lower_idx]

    fraction = position - lower_idx
    return sorted_values[lower_idx] + fraction * (
        sorted_values[upper_idx] - sorted_values[lower_idx]
    )


class TelemetryStore:
    """Thread-safe in-memory telemetry tracker and structured JSON access logger."""

    def __init__(
        self,
        *,
        service_name: str = DEFAULT_SERVICE_NAME,
        max_latency_samples: int = 1000,
        logger: logging.Logger | None = None,
    ) -> None:
        self.service_name = service_name
        self._start_time = time.monotonic()
        self._lock = threading.Lock()
        self._requests_total = 0
        self._predict_requests_total = 0
        self._batch_jobs_total = 0
        self._error_count = 0
        self._latencies_ms: deque[float] = deque(maxlen=max(1, max_latency_samples))
        self._category_counts: dict[str, int] = {
            label: 0 for label in EXPECTED_CLASSES
        }
        self._access_logger = logger or access_logger

    def record_request(
        self,
        *,
        path: str,
        status_code: int,
        duration_ms: float,
        trace_id: str = "",
        method: str = "GET",
        category: str | None = None,
        emit_log: bool = True,
    ) -> dict[str, Any]:
        """Record an HTTP request's latency/status and emit a structured JSON access log."""
        safe_duration = round(max(0.0, float(duration_ms)), 3)
        with self._lock:
            self._requests_total += 1
            self._latencies_ms.append(safe_duration)
            if status_code >= 500:
                self._error_count += 1

        resolved_trace_id = trace_id or get_trace_id()
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "event": "http_request",
            "service": self.service_name,
            "trace_id": resolved_trace_id,
            "method": method,
            "path": path,
            "status_code": status_code,
            "duration_ms": safe_duration,
            "category": category,
        }
        if emit_log:
            self._access_logger.info(json.dumps(log_entry))
        return log_entry

    def record_prediction(self, category: str) -> None:
        """Increment single-headline inference counter and category distribution."""
        with self._lock:
            self._predict_requests_total += 1
            self._category_counts[category] = (
                self._category_counts.get(category, 0) + 1
            )

    def record_batch_job(self) -> None:
        """Increment accepted batch job counter."""
        with self._lock:
            self._batch_jobs_total += 1

    def snapshot(
        self,
        *,
        model_version: str | None = None,
        queue_stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return a consistent metrics snapshot matching MetricsResponse."""
        with self._lock:
            uptime_seconds = round(
                max(0.0, time.monotonic() - self._start_time), 3
            )
            requests_total = self._requests_total
            predict_requests_total = self._predict_requests_total
            batch_jobs_total = self._batch_jobs_total
            error_count = self._error_count
            samples = sorted(self._latencies_ms)
            category_distribution = dict(self._category_counts)

        if samples:
            latency_ms = {
                "p50": round(_percentile(samples, 0.50), 3),
                "p95": round(_percentile(samples, 0.95), 3),
                "mean": round(sum(samples) / len(samples), 3),
            }
        else:
            latency_ms = {"p50": 0.0, "p95": 0.0, "mean": 0.0}

        error_rate = (
            round(error_count / requests_total, 6) if requests_total > 0 else 0.0
        )

        return {
            "service": self.service_name,
            "model_version": model_version,
            "uptime_seconds": uptime_seconds,
            "requests_total": requests_total,
            "predict_requests_total": predict_requests_total,
            "batch_jobs_total": batch_jobs_total,
            "error_count": error_count,
            "error_rate": error_rate,
            "latency_ms": latency_ms,
            "slo_targets": {
                "p95_latency_ms": SLO_P95_LATENCY_MS,
                "max_error_rate": SLO_MAX_ERROR_RATE,
            },
            "category_distribution": category_distribution,
            "queue": dict(queue_stats) if queue_stats is not None else {},
        }
