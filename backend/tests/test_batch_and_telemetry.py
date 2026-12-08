"""Tests for Phase 5 async batch API endpoints and Phase 6 observability/telemetry."""

from __future__ import annotations

from collections.abc import Iterator
import io
import json
import logging
from pathlib import Path
import time
from unittest.mock import MagicMock

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
import pytest
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.batch_store import (
    AwsBatchStore,
    LocalBatchStore,
    S3BatchStore,
    create_batch_store,
)
from app.main import app, create_app
from app.telemetry import TelemetryStore, create_tracer_provider

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
METRICS_DATA = json.loads((MODELS_DIR / "metrics.json").read_text(encoding="utf-8"))


def _make_test_app(
    tmp_path: Path,
    *,
    model_dir: Path | None = None,
    telemetry_store: TelemetryStore | None = None,
):
    return create_app(
        model_dir=model_dir,
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=tmp_path / "batch-queue",
        telemetry_store=telemetry_store,
    )


@pytest.fixture()
def isolated_client(tmp_path: Path) -> Iterator[TestClient]:
    """Yield a TestClient backed by an isolated temporary batch queue directory."""
    isolated_app = _make_test_app(tmp_path)
    with TestClient(isolated_app) as client:
        yield client


def test_metrics_endpoint_initial_schema_and_slo_targets(
    isolated_client: TestClient,
) -> None:
    """GET /api/metrics returns service info, SLO targets, latencies, and queue stats."""
    response = isolated_client.get("/api/metrics")
    assert response.status_code == 200

    body = response.json()
    assert body["service"] == "ag-news-api"
    assert body["model_version"] == METRICS_DATA["model_version"]
    assert body["uptime_seconds"] >= 0.0
    assert body["requests_total"] == 0
    assert body["predict_requests_total"] == 0
    assert body["batch_jobs_total"] == 0
    assert body["error_count"] == 0
    assert body["error_rate"] == 0.0
    assert body["latency_ms"] == {"p50": 0.0, "p95": 0.0, "mean": 0.0}
    assert body["slo_targets"] == {
        "p95_latency_ms": 300.0,
        "max_error_rate": 0.01,
    }
    assert body["category_distribution"] == {
        "World": 0,
        "Sports": 0,
        "Business": 0,
        "Sci/Tech": 0,
    }
    assert body["queue"] == {
        "backend": "local",
        "pending": 0,
        "processing": 0,
        "completed": 0,
        "dlq": 0,
        "total_jobs": 0,
    }


def test_metrics_tracks_predictions_batches_latencies_and_errors(
    tmp_path: Path,
) -> None:
    """Metrics endpoint aggregates predictions, batch jobs, rolling latencies, and 5xx errors."""
    app = _make_test_app(tmp_path)
    with TestClient(app) as client:
        pred1 = client.post(
            "/api/predict",
            json={"headline": "NASA launches Mars rover with quantum spectrometer"},
        )
        assert pred1.status_code == 200

        pred2 = client.post(
            "/api/predict",
            json={"headline": "Manchester United wins Premier League championship"},
        )
        assert pred2.status_code == 200

        batch_resp = client.post(
            "/api/batch",
            json={
                "job_id": "metrics-batch-01",
                "headlines": [
                    "Federal Reserve holds benchmark interest rates steady",
                    "United Nations convenes emergency summit in Geneva",
                ],
            },
        )
        assert batch_resp.status_code == 202

        # Replay should not increment batch_jobs_total again.
        replay_resp = client.post(
            "/api/batch",
            json={
                "job_id": "metrics-batch-01",
                "headlines": [
                    "Federal Reserve holds benchmark interest rates steady",
                    "United Nations convenes emergency summit in Geneva",
                ],
            },
        )
        assert replay_resp.status_code == 200

        metrics_resp = client.get("/api/metrics")
        assert metrics_resp.status_code == 200
        metrics = metrics_resp.json()

        assert metrics["requests_total"] == 4
        assert metrics["predict_requests_total"] == 2
        assert metrics["batch_jobs_total"] == 1
        assert metrics["error_count"] == 0
        assert metrics["error_rate"] == 0.0
        assert metrics["category_distribution"]["Sci/Tech"] == 1
        assert metrics["category_distribution"]["Sports"] == 1
        assert metrics["latency_ms"]["mean"] > 0.0
        assert 0.0 <= metrics["latency_ms"]["p50"] <= metrics["latency_ms"]["p95"]
        assert metrics["queue"]["pending"] == 1
        assert metrics["queue"]["total_jobs"] == 1

    # Verify 503 missing-model errors increment error_count and error_rate.
    degraded_app = _make_test_app(tmp_path / "degraded", model_dir=tmp_path / "empty-models")
    with TestClient(degraded_app) as degraded_client:
        err_resp = degraded_client.post(
            "/api/predict", json={"headline": "Apple unveils new M4 chip"}
        )
        assert err_resp.status_code == 503

        degraded_metrics = degraded_client.get("/api/metrics").json()
        assert degraded_metrics["requests_total"] == 1
        assert degraded_metrics["error_count"] == 1
        assert degraded_metrics["error_rate"] == pytest.approx(1.0)


def test_structured_json_access_logs_and_otel_tracer_offline_safety(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requests emit structured JSON access logs with trace_id and work cleanly offline."""
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    offline_provider = create_tracer_provider(set_global=False)
    # No network exporter attached when OTEL_EXPORTER_OTLP_ENDPOINT is unset.
    assert offline_provider._active_span_processor._span_processors == ()

    app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=tmp_path / "queue",
        tracer_provider=offline_provider,
    )

    with caplog.at_level(logging.INFO, logger="ag_news.access"):
        with TestClient(app) as client:
            health_resp = client.get("/api/health")
            assert health_resp.status_code == 200
            assert len(health_resp.headers["x-trace-id"]) == 32

            pred_resp = client.post(
                "/api/predict",
                json={"headline": "Federal Reserve raises rates amid inflation data"},
            )
            assert pred_resp.status_code == 200
            pred_trace_id = pred_resp.headers["x-trace-id"]
            assert len(pred_trace_id) == 32

    parsed_logs = [
        json.loads(rec.getMessage())
        for rec in caplog.records
        if rec.name == "ag_news.access"
    ]
    assert len(parsed_logs) == 2

    health_log, predict_log = parsed_logs
    assert health_log["path"] == "/api/health"
    assert health_log["status_code"] == 200
    assert health_log["category"] is None
    assert isinstance(health_log["duration_ms"], float)
    assert len(health_log["trace_id"]) == 32

    assert predict_log["path"] == "/api/predict"
    assert predict_log["status_code"] == 200
    assert predict_log["category"] == "Business"
    assert predict_log["trace_id"] == pred_trace_id
    assert predict_log["duration_ms"] >= 0.0

    # Verify OTLP HTTP exporter attaches ONLY when OTEL_EXPORTER_OTLP_ENDPOINT is set.
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    otlp_provider = create_tracer_provider(set_global=False)
    try:
        processors = otlp_provider._active_span_processor._span_processors
        assert len(processors) == 1
        assert processors[0].span_exporter._endpoint == "http://localhost:4318/v1/traces"
    finally:
        # Clear processors without sending HTTP requests in offline test environment.
        otlp_provider._active_span_processor._span_processors = ()


def test_batch_submit_status_and_idempotent_replay(tmp_path: Path) -> None:
    """POST /api/batch enqueues jobs, GET returns status, and duplicate job_id replays cleanly."""
    queue_dir = tmp_path / "batch-queue"
    app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=queue_dir,
    )

    with TestClient(app) as client:
        # Auto-generated job_id submission
        auto_resp = client.post(
            "/api/batch",
            json={
                "headlines": [
                    "  Apple unveils M4 chip  ",
                    "NASA schedules new lunar orbiter launch",
                ]
            },
        )
        assert auto_resp.status_code == 202
        auto_body = auto_resp.json()
        assert auto_body["job_id"].startswith("job-")
        assert auto_body["status"] == "queued"
        assert auto_body["total_headlines"] == 2
        assert auto_body["idempotent_replay"] is False
        assert auto_body["created_at"].endswith("Z")

        # Explicit job_id submission + idempotent replay
        first_submit = client.post(
            "/api/batch",
            json={
                "job_id": "digest_2026_12_05",
                "headlines": [
                    "United Nations holds peace talks in Geneva",
                    "Manchester United wins Premier League fixture",
                    "Federal Reserve releases quarterly inflation report",
                ],
            },
        )
        assert first_submit.status_code == 202
        first_body = first_submit.json()
        assert first_body["job_id"] == "digest_2026_12_05"
        assert first_body["status"] == "queued"
        assert first_body["total_headlines"] == 3
        assert first_body["idempotent_replay"] is False

        replay_submit = client.post(
            "/api/batch",
            json={
                "job_id": "digest_2026_12_05",
                "headlines": ["Different headline should not overwrite existing job"],
            },
        )
        assert replay_submit.status_code == 200
        replay_body = replay_submit.json()
        assert replay_body["job_id"] == "digest_2026_12_05"
        assert replay_body["status"] == "queued"
        assert replay_body["total_headlines"] == 3
        assert replay_body["created_at"] == first_body["created_at"]
        assert replay_body["idempotent_replay"] is True

        # Ensure only 1 pending queue file exists for digest_2026_12_05 (plus auto job).
        pending_files = sorted(p.name for p in (queue_dir / "pending").glob("*.json"))
        assert len(pending_files) == 2
        pending_payload = json.loads(
            (queue_dir / "pending" / "digest_2026_12_05.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(pending_payload["headlines"]) == 3

        status_resp = client.get("/api/batch/digest_2026_12_05")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["job_id"] == "digest_2026_12_05"
        assert status_body["status"] == "queued"
        assert status_body["total_headlines"] == 3
        assert status_body["processed_count"] == 0
        assert status_body["attempts"] == 0
        assert status_body["error"] is None
        assert status_body["category_counts"] == {}
        assert status_body["results"] == []

        # Simulate worker writing completed output and check GET /api/batch/{job_id}.
        (queue_dir / "pending" / "digest_2026_12_05.json").unlink()
        job_data = json.loads(
            (queue_dir / "jobs" / "digest_2026_12_05.json").read_text(encoding="utf-8")
        )
        job_data.update(
            {
                "status": "completed",
                "processed_count": 3,
                "attempts": 1,
                "category_counts": {
                    "World": 1,
                    "Sports": 1,
                    "Business": 1,
                    "Sci/Tech": 0,
                },
            }
        )
        (queue_dir / "jobs" / "digest_2026_12_05.json").write_text(
            json.dumps(job_data), encoding="utf-8"
        )
        (queue_dir / "completed" / "digest_2026_12_05.json").write_text(
            json.dumps(
                {
                    "job_id": "digest_2026_12_05",
                    "results": [
                        {
                            "headline": "United Nations holds peace talks in Geneva",
                            "predicted_category": "World",
                            "confidence": 0.9,
                            "probabilities": {
                                "World": 0.9,
                                "Sports": 0.03,
                                "Business": 0.04,
                                "Sci/Tech": 0.03,
                            },
                            "model_version": "1.0.0",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        done_resp = client.get("/api/batch/digest_2026_12_05")
        assert done_resp.status_code == 200
        done_body = done_resp.json()
        assert done_body["status"] == "completed"
        assert done_body["processed_count"] == 3
        assert done_body["attempts"] == 1
        assert done_body["category_counts"] == {
            "World": 1,
            "Sports": 1,
            "Business": 1,
            "Sci/Tech": 0,
        }
        assert len(done_body["results"]) == 1
        assert done_body["results"][0]["predicted_category"] == "World"


def test_batch_get_unknown_job_returns_404(isolated_client: TestClient) -> None:
    """GET /api/batch/{job_id} returns 404 for unknown or invalid job identifiers."""
    missing_resp = isolated_client.get("/api/batch/nonexistent-job-999")
    assert missing_resp.status_code == 404
    assert "not found" in missing_resp.json()["detail"].lower()

    short_resp = isolated_client.get("/api/batch/abc")
    assert short_resp.status_code == 404


@pytest.mark.parametrize(
    "invalid_payload",
    [
        {"headlines": []},
        {"headlines": ["Valid news headline"] * 1001},
        {"headlines": [""]},
        {"headlines": ["     "]},
        {"headlines": ["  abcd  "]},
        {"headlines": ["Valid news headline", "   "]},
        {"headlines": ["a" * 501]},
        {"headlines": [12345]},
        {"headlines": ["Valid news headline"], "job_id": "abc"},
        {"headlines": ["Valid news headline"], "job_id": "bad id with spaces"},
        {"headlines": ["Valid news headline"], "job_id": "../escape"},
        {"headlines": ["Valid news headline"], "job_id": "x" * 65},
        {},
    ],
)
def test_batch_validation_errors_return_422(
    isolated_client: TestClient, invalid_payload: dict
) -> None:
    """POST /api/batch rejects empty, overlong, or malformed payloads with 422 JSON."""
    response = isolated_client.post("/api/batch", json=invalid_payload)
    assert response.status_code == 422
    assert "detail" in response.json()


def test_batch_accepts_headline_length_boundaries_after_strip(
    isolated_client: TestClient,
) -> None:
    """Headlines of exactly 5 and 500 chars after whitespace stripping are accepted."""
    resp = isolated_client.post(
        "/api/batch",
        json={"headlines": ["  abcde  ", f"  {'z' * 500}  "]},
    )
    assert resp.status_code == 202
    assert resp.json()["total_headlines"] == 2


def test_batch_store_backend_selection_and_aws_mock_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Backend selection honors BATCH_BACKEND and AwsBatchStore interacts cleanly with SQS/S3."""
    monkeypatch.delenv("SQS_QUEUE_URL", raising=False)
    monkeypatch.delenv("MODEL_S3_BUCKET", raising=False)
    monkeypatch.setenv("BATCH_BACKEND", "auto")
    monkeypatch.setenv("BATCH_QUEUE_DIR", str(tmp_path / "local-q"))
    assert isinstance(create_batch_store(), LocalBatchStore)

    monkeypatch.setenv("SQS_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123/q")
    monkeypatch.setenv("MODEL_S3_BUCKET", "ag-news-bucket")
    monkeypatch.setenv("BATCH_BACKEND", "local")
    assert isinstance(create_batch_store(), LocalBatchStore)

    mock_sqs = MagicMock()
    mock_s3 = MagicMock()
    s3_objects: dict[str, bytes] = {}

    def fake_put_object(*, Bucket: str, Key: str, Body: bytes, **_kwargs):
        s3_objects[Key] = Body
        return {}

    def fake_get_object(*, Bucket: str, Key: str):
        if Key not in s3_objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Not found"}},
                "GetObject",
            )
        return {"Body": io.BytesIO(s3_objects[Key])}

    mock_s3.put_object.side_effect = fake_put_object
    mock_s3.get_object.side_effect = fake_get_object
    mock_sqs.get_queue_attributes.return_value = {
        "Attributes": {
            "ApproximateNumberOfMessages": "4",
            "ApproximateNumberOfMessagesNotVisible": "1",
        }
    }

    monkeypatch.setenv("BATCH_BACKEND", "auto")
    store = create_batch_store(sqs_client=mock_sqs, s3_client=mock_s3)
    assert isinstance(store, AwsBatchStore)

    first = store.submit_job(["Apple launches M4 chip"], job_id="aws-job-001")
    assert first["idempotent_replay"] is False
    assert first["status"] == "queued"
    assert mock_sqs.send_message.call_count == 1
    sent_body = json.loads(mock_sqs.send_message.call_args.kwargs["MessageBody"])
    assert sent_body == {
        "job_id": "aws-job-001",
        "attempt": 1,
        "headlines": ["Apple launches M4 chip"],
    }

    replay = store.submit_job(["Apple launches M4 chip"], job_id="aws-job-001")
    assert replay["idempotent_replay"] is True
    assert mock_sqs.send_message.call_count == 1

    # Simulate completed worker write to S3 results + job status.
    job_meta = json.loads(s3_objects["batch-jobs/aws-job-001.json"])
    job_meta["status"] = "completed"
    job_meta["processed_count"] = 1
    job_meta["attempts"] = 1
    job_meta["category_counts"] = {"World": 0, "Sports": 0, "Business": 0, "Sci/Tech": 1}
    s3_objects["batch-jobs/aws-job-001.json"] = json.dumps(job_meta).encode("utf-8")
    s3_objects["batch-results/aws-job-001.json"] = json.dumps(
        {
            "job_id": "aws-job-001",
            "results": [
                {
                    "headline": "Apple launches M4 chip",
                    "predicted_category": "Sci/Tech",
                    "confidence": 0.91,
                    "probabilities": {
                        "World": 0.03,
                        "Sports": 0.02,
                        "Business": 0.04,
                        "Sci/Tech": 0.91,
                    },
                    "model_version": "1.0.0",
                }
            ],
        }
    ).encode("utf-8")

    fetched = store.get_job("aws-job-001")
    assert fetched is not None
    assert fetched["status"] == "completed"
    assert len(fetched["results"]) == 1
    assert fetched["results"][0]["predicted_category"] == "Sci/Tech"
    assert store.get_job("aws-missing-job") is None
    assert store.queue_stats() == {
        "backend": "aws",
        "pending": 4,
        "processing": 1,
    }


def test_embedded_local_worker_processes_batch_and_routes_poison_to_dlq(
    tmp_path: Path,
) -> None:
    """In-process EmbeddedBatchWorker completes queued local jobs on single-container hosts."""
    queue_dir = tmp_path / "embedded-queue"
    embedded_app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=queue_dir,
        enable_embedded_worker=True,
    )

    with TestClient(embedded_app) as embedded_client:
        submit_resp = embedded_client.post(
            "/api/batch",
            json={
                "job_id": "embedded-batch-01",
                "headlines": [
                    "UN Security Council convenes emergency talks in Geneva",
                    "Manchester United wins Premier League match after late goal",
                ],
            },
        )
        assert submit_resp.status_code == 202

        final_body = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            poll = embedded_client.get("/api/batch/embedded-batch-01")
            assert poll.status_code == 200
            candidate = poll.json()
            if candidate["status"] == "completed":
                final_body = candidate
                break
            time.sleep(0.05)

        assert final_body is not None
        assert final_body["processed_count"] == 2
        assert [row["predicted_category"] for row in final_body["results"]] == [
            "World",
            "Sports",
        ]
        assert final_body["category_counts"]["World"] == 1
        assert final_body["category_counts"]["Sports"] == 1

        # Verify malformed queue message moves cleanly to DLQ without crashing thread.
        poison_file = queue_dir / "pending" / "poison-embedded-01.json"
        poison_file.write_text("{not-valid-json", encoding="utf-8")
        embedded_app.state.embedded_worker.notify()
        dlq_file = queue_dir / "dlq" / "poison-embedded-01.json"
        dlq_deadline = time.monotonic() + 5.0
        while time.monotonic() < dlq_deadline and not dlq_file.is_file():
            time.sleep(0.05)
        assert dlq_file.is_file()


def test_in_process_worker_env_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ENABLE_IN_PROCESS_WORKER works as an opt-in alias for ENABLE_EMBEDDED_WORKER."""
    monkeypatch.delenv("ENABLE_EMBEDDED_WORKER", raising=False)
    monkeypatch.setenv("ENABLE_IN_PROCESS_WORKER", "true")
    alias_app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=tmp_path / "alias-queue",
    )
    with TestClient(alias_app) as alias_client:
        assert alias_app.state.embedded_worker is not None
        resp = alias_client.post(
            "/api/batch",
            json={
                "job_id": "alias-worker-01",
                "headlines": ["Apple launches new Neural Engine processor chip"],
            },
        )
        assert resp.status_code == 202
        deadline = time.monotonic() + 5.0
        status_payload = None
        while time.monotonic() < deadline:
            poll = alias_client.get("/api/batch/alias-worker-01")
            if poll.json()["status"] == "completed":
                status_payload = poll.json()
                break
            time.sleep(0.05)
        assert status_payload is not None
        assert status_payload["processed_count"] == 1


def test_s3_batch_store_inline_execution_and_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S3BatchStore executes serverless batch jobs inline and persists durable S3 state."""
    mock_s3 = MagicMock()
    s3_objects: dict[str, bytes] = {}

    def fake_put_object(*, Bucket: str, Key: str, Body: bytes, **_kwargs):
        s3_objects[Key] = Body
        return {}

    def fake_get_object(*, Bucket: str, Key: str):
        if Key not in s3_objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Not found"}},
                "GetObject",
            )
        return {"Body": io.BytesIO(s3_objects[Key])}

    mock_s3.put_object.side_effect = fake_put_object
    mock_s3.get_object.side_effect = fake_get_object

    monkeypatch.delenv("SQS_QUEUE_URL", raising=False)
    monkeypatch.setenv("MODEL_S3_BUCKET", "ag-news-serverless-test")
    monkeypatch.setenv("BATCH_BACKEND", "auto")

    s3_store = create_batch_store(s3_client=mock_s3)
    assert isinstance(s3_store, S3BatchStore)

    s3_app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_store=s3_store,
    )
    with TestClient(s3_app) as client:
        submit_resp = client.post(
            "/api/batch",
            json={
                "job_id": "s3-inline-01",
                "headlines": [
                    "Apple launches M4 Neural Engine chip",
                    "Manchester United wins Premier League derby",
                ],
            },
        )
        assert submit_resp.status_code == 202
        submit_body = submit_resp.json()
        assert submit_body["job_id"] == "s3-inline-01"
        assert submit_body["status"] == "completed"
        assert submit_body["idempotent_replay"] is False

        status_resp = client.get("/api/batch/s3-inline-01")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["status"] == "completed"
        assert status_body["processed_count"] == 2
        assert status_body["attempts"] == 1
        assert [row["predicted_category"] for row in status_body["results"]] == [
            "Sci/Tech",
            "Sports",
        ]

        replay_resp = client.post(
            "/api/batch",
            json={
                "job_id": "s3-inline-01",
                "headlines": ["Ignored duplicate headline"],
            },
        )
        assert replay_resp.status_code == 200
        assert replay_resp.json()["idempotent_replay"] is True
        assert replay_resp.json()["status"] == "completed"

        metrics_resp = client.get("/api/metrics")
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["queue"] == {
            "backend": "s3",
            "pending": 0,
            "processing": 0,
        }

    # Missing model fails cleanly with 503 when S3 inline mode is active.
    degraded_s3_app = create_app(
        model_dir=tmp_path / "missing-models",
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_store=s3_store,
    )
    with TestClient(degraded_s3_app) as degraded_client:
        err_resp = degraded_client.post(
            "/api/batch",
            json={"job_id": "s3-degraded-01", "headlines": ["Apple launches M4 chip"]},
        )
        assert err_resp.status_code == 503


def test_enable_inline_batch_completes_local_job_synchronously(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ENABLE_INLINE_BATCH=true processes local batch jobs inline within POST /api/batch."""
    monkeypatch.setenv("ENABLE_INLINE_BATCH", "true")
    inline_app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        batch_queue_dir=tmp_path / "inline-queue",
    )
    with TestClient(inline_app) as client:
        resp = client.post(
            "/api/batch",
            json={
                "job_id": "inline-local-01",
                "headlines": ["Federal Reserve raises benchmark interest rates"],
            },
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "completed"

        fetched = client.get("/api/batch/inline-local-01")
        assert fetched.status_code == 200
        assert fetched.json()["processed_count"] == 1
        assert fetched.json()["results"][0]["predicted_category"] == "Business"
