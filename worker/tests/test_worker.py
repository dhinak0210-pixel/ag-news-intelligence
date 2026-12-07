"""Tests for the Phase 5 AG News batch worker (local queue, retry/DLQ, AWS SQS+S3)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import MagicMock

from botocore.exceptions import ClientError
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if (REPO_ROOT / "worker" / "app").is_dir():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from worker.app.main import BatchWorker
    from worker.app.processor import (
        MAX_RECEIVE_COUNT,
        BatchProcessor,
        ModelNotLoadedError,
        ModelService,
        atomic_write_json,
        preprocess_text,
        utc_now_iso,
    )
else:  # pragma: no cover - standalone container layout
    from app.main import BatchWorker
    from app.processor import (
        MAX_RECEIVE_COUNT,
        BatchProcessor,
        ModelNotLoadedError,
        ModelService,
        atomic_write_json,
        preprocess_text,
        utc_now_iso,
    )

MODELS_DIR = REPO_ROOT / "backend" / "models"


def _enqueue_local_job(
    queue_dir: Path,
    *,
    job_id: str,
    headlines: list[str],
    status: str = "queued",
    attempts: int = 0,
) -> None:
    """Seed a local batch queue job record and pending queue message."""
    now = utc_now_iso()
    atomic_write_json(
        queue_dir / "jobs" / f"{job_id}.json",
        {
            "job_id": job_id,
            "status": status,
            "total_headlines": len(headlines),
            "processed_count": 0,
            "attempts": attempts,
            "created_at": now,
            "updated_at": now,
            "error": None,
            "category_counts": {},
        },
    )
    atomic_write_json(
        queue_dir / "pending" / f"{job_id}.json",
        {
            "job_id": job_id,
            "attempt": attempts + 1,
            "headlines": headlines,
            "enqueued_at": now,
        },
    )


def test_worker_preprocess_and_model_service_batch_inference(tmp_path: Path) -> None:
    """Worker ModelService mirrors backend preprocessing and classifies all 4 categories."""
    assert (
        preprocess_text("UN\\talks #39;resume#39; &amp; <b>update</b> https://example.com!")
        == "un talks resume update"
    )

    missing_service = ModelService(model_dir=tmp_path / "missing")
    with pytest.raises(ModelNotLoadedError):
        missing_service.load()

    service = ModelService(model_dir=MODELS_DIR)
    service.load()
    assert service.is_loaded is True

    results = service.predict_batch(
        [
            "United Nations Security Council meets for emergency peace talks in Geneva",
            "Manchester United wins Premier League match after dramatic late penalty goal",
            "Federal Reserve raises interest rates amid Wall Street inflation report",
            "NASA launches new Mars rover equipped with advanced quantum imaging sensor",
        ]
    )
    assert [item["predicted_category"] for item in results] == [
        "World",
        "Sports",
        "Business",
        "Sci/Tech",
    ]


def test_worker_processes_large_local_batch_and_writes_heartbeat(
    tmp_path: Path,
) -> None:
    """Worker completes a 120-headline batch job cleanly and updates heartbeat file."""
    queue_dir = tmp_path / "batch-queue"
    heartbeat_file = tmp_path / "worker.healthy"
    base_headlines = [
        "United Nations convenes diplomatic peace conference in Geneva",
        "Manchester United defeats rival in dramatic Champions League final",
        "Federal Reserve signals steady interest rates after Wall Street rally",
        "NASA deploys next-generation quantum imaging telescope into orbit",
    ]
    headlines = [f"{base_headlines[i % 4]} item {i}" for i in range(120)]

    worker = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_dir=MODELS_DIR,
        heartbeat_file=heartbeat_file,
    )
    _enqueue_local_job(queue_dir, job_id="large-batch-120", headlines=headlines)

    processed = worker.run_once()
    assert processed is True
    assert worker.last_outcome == {
        "job_id": "large-batch-120",
        "status": "completed",
        "attempts": 1,
    }

    assert heartbeat_file.is_file()
    hb_data = json.loads(heartbeat_file.read_text(encoding="utf-8"))
    assert hb_data["status"] == "healthy"
    assert hb_data["backend"] == "local"

    job_record = json.loads(
        (queue_dir / "jobs" / "large-batch-120.json").read_text(encoding="utf-8")
    )
    assert job_record["status"] == "completed"
    assert job_record["total_headlines"] == 120
    assert job_record["processed_count"] == 120
    assert job_record["attempts"] == 1
    assert job_record["error"] is None
    assert sum(job_record["category_counts"].values()) == 120

    completed_payload = json.loads(
        (queue_dir / "completed" / "large-batch-120.json").read_text(encoding="utf-8")
    )
    assert len(completed_payload["results"]) == 120
    assert completed_payload["results"][0]["headline"] == headlines[0]
    assert completed_payload["results"][-1]["headline"] == headlines[-1]

    assert list((queue_dir / "pending").glob("*.json")) == []
    assert list((queue_dir / "processing").glob("*.json")) == []
    assert list((queue_dir / "dlq").glob("*.json")) == []

    # Empty queue poll returns False cleanly.
    assert worker.run_once() is False


def test_worker_idempotent_skip_when_already_completed(tmp_path: Path) -> None:
    """Duplicate queue message for a completed job is skipped without recomputation."""
    queue_dir = tmp_path / "batch-queue"
    heartbeat_file = tmp_path / "worker.healthy"
    model_service = ModelService(model_dir=MODELS_DIR)
    model_service.load()
    processor = BatchProcessor(model_service)
    spy_process = MagicMock(wraps=processor.process)
    processor.process = spy_process  # type: ignore[method-assign]

    worker = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_service=model_service,
        processor=processor,
        heartbeat_file=heartbeat_file,
    )

    now = utc_now_iso()
    atomic_write_json(
        queue_dir / "jobs" / "done-job-01.json",
        {
            "job_id": "done-job-01",
            "status": "completed",
            "total_headlines": 1,
            "processed_count": 1,
            "attempts": 1,
            "created_at": now,
            "updated_at": now,
            "error": None,
            "category_counts": {"World": 0, "Sports": 0, "Business": 0, "Sci/Tech": 1},
        },
    )
    atomic_write_json(
        queue_dir / "completed" / "done-job-01.json",
        {
            "job_id": "done-job-01",
            "model_version": "1.0.0",
            "category_counts": {"World": 0, "Sports": 0, "Business": 0, "Sci/Tech": 1},
            "results": [
                {
                    "headline": "Apple announces new M4 chip",
                    "predicted_category": "Sci/Tech",
                    "confidence": 0.9,
                    "probabilities": {
                        "World": 0.03,
                        "Sports": 0.02,
                        "Business": 0.05,
                        "Sci/Tech": 0.9,
                    },
                    "model_version": "1.0.0",
                }
            ],
            "completed_at": now,
        },
    )
    atomic_write_json(
        queue_dir / "pending" / "done-job-01.json",
        {
            "job_id": "done-job-01",
            "attempt": 2,
            "headlines": ["Apple announces new M4 chip"],
            "enqueued_at": now,
        },
    )

    assert worker.run_once() is True
    assert worker.last_outcome == {"job_id": "done-job-01", "status": "skipped"}
    assert spy_process.call_count == 0
    assert list((queue_dir / "pending").glob("*.json")) == []
    assert list((queue_dir / "processing").glob("*.json")) == []

    job_after = json.loads(
        (queue_dir / "jobs" / "done-job-01.json").read_text(encoding="utf-8")
    )
    assert job_after["attempts"] == 1
    assert job_after["status"] == "completed"


def test_worker_retries_transient_failure_and_recovers_on_restart(
    tmp_path: Path,
) -> None:
    """Transient error re-queues the job, and a restarted worker succeeds on retry."""
    queue_dir = tmp_path / "batch-queue"
    heartbeat_file = tmp_path / "worker.healthy"
    headlines = ["NASA launches Mars rover with quantum spectrometer"]

    _enqueue_local_job(queue_dir, job_id="transient-job-01", headlines=headlines)

    # First worker fails transiently during attempt 1.
    failing_processor = MagicMock()
    failing_processor.process.side_effect = ConnectionError("temporary S3 timeout")
    worker1 = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_dir=MODELS_DIR,
        processor=failing_processor,
        heartbeat_file=heartbeat_file,
    )
    assert worker1.run_once() is True
    assert worker1.last_outcome is not None
    assert worker1.last_outcome["status"] == "requeued"
    assert worker1.last_outcome["attempts"] == 1

    mid_job = json.loads(
        (queue_dir / "jobs" / "transient-job-01.json").read_text(encoding="utf-8")
    )
    assert mid_job["status"] == "queued"
    assert mid_job["attempts"] == 1
    assert "temporary S3 timeout" in mid_job["error"]

    requeued_msg = json.loads(
        (queue_dir / "pending" / "transient-job-01.json").read_text(encoding="utf-8")
    )
    assert requeued_msg["attempt"] == 2
    assert list((queue_dir / "dlq").glob("*.json")) == []

    # Second worker starts up (restart) and processes retry cleanly.
    worker2 = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_dir=MODELS_DIR,
        heartbeat_file=heartbeat_file,
    )
    assert worker2.run_once() is True
    assert worker2.last_outcome == {
        "job_id": "transient-job-01",
        "status": "completed",
        "attempts": 2,
    }

    final_job = json.loads(
        (queue_dir / "jobs" / "transient-job-01.json").read_text(encoding="utf-8")
    )
    assert final_job["status"] == "completed"
    assert final_job["attempts"] == 2
    assert final_job["error"] is None
    assert final_job["processed_count"] == 1
    assert (queue_dir / "completed" / "transient-job-01.json").is_file()
    assert list((queue_dir / "pending").glob("*.json")) == []
    assert list((queue_dir / "dlq").glob("*.json")) == []


def test_worker_moves_poisoned_job_to_dlq_after_max_attempts(
    tmp_path: Path,
) -> None:
    """Poisoned job fails up to MAX_RECEIVE_COUNT=3 times, then moves atomically to DLQ."""
    assert MAX_RECEIVE_COUNT == 3
    queue_dir = tmp_path / "batch-queue"
    heartbeat_file = tmp_path / "worker.healthy"
    headlines = ["Federal Reserve holds interest rates steady"]
    _enqueue_local_job(queue_dir, job_id="poison-job-01", headlines=headlines)

    poison_processor = MagicMock()
    poison_processor.process.side_effect = RuntimeError("corrupt model input state")

    worker = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_dir=MODELS_DIR,
        processor=poison_processor,
        heartbeat_file=heartbeat_file,
    )

    # Attempts 1 and 2 re-queue for retry.
    for expected_attempt in (1, 2):
        assert worker.run_once() is True
        assert worker.last_outcome is not None
        assert worker.last_outcome["status"] == "requeued"
        assert worker.last_outcome["attempts"] == expected_attempt
        assert not (queue_dir / "dlq" / "poison-job-01.json").exists()
        assert (queue_dir / "pending" / "poison-job-01.json").is_file()

    # Attempt 3 exhausts MAX_RECEIVE_COUNT and moves atomically to DLQ.
    assert worker.run_once() is True
    assert worker.last_outcome is not None
    assert worker.last_outcome["status"] == "failed"
    assert worker.last_outcome["attempts"] == 3

    dlq_path = queue_dir / "dlq" / "poison-job-01.json"
    assert dlq_path.is_file()
    dlq_payload = json.loads(dlq_path.read_text(encoding="utf-8"))
    assert dlq_payload["job_id"] == "poison-job-01"
    assert dlq_payload["attempts"] == 3
    assert "corrupt model input state" in dlq_payload["error"]

    final_job = json.loads(
        (queue_dir / "jobs" / "poison-job-01.json").read_text(encoding="utf-8")
    )
    assert final_job["status"] == "failed"
    assert final_job["attempts"] == 3
    assert "corrupt model input state" in final_job["error"]

    assert list((queue_dir / "pending").glob("*.json")) == []
    assert list((queue_dir / "processing").glob("*.json")) == []
    assert worker.run_once() is False


def test_worker_run_forever_graceful_shutdown_and_heartbeat_cleanup(
    tmp_path: Path,
) -> None:
    """run_forever processes queued work, refreshes heartbeat, and cleans up on stop."""
    queue_dir = tmp_path / "batch-queue"
    heartbeat_file = tmp_path / "worker.healthy"
    _enqueue_local_job(
        queue_dir,
        job_id="daemon-job-01",
        headlines=["Manchester United wins Premier League fixture"],
    )

    worker = BatchWorker(
        backend="local",
        queue_dir=queue_dir,
        model_dir=MODELS_DIR,
        heartbeat_file=heartbeat_file,
        poll_interval_seconds=0.05,
    )
    stop_event = threading.Event()
    thread = threading.Thread(
        target=worker.run_forever, kwargs={"stop_event": stop_event}, daemon=True
    )
    thread.start()

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if (queue_dir / "completed" / "daemon-job-01.json").is_file():
            break
        time.sleep(0.02)

    assert (queue_dir / "completed" / "daemon-job-01.json").is_file()
    assert heartbeat_file.is_file()

    stop_event.set()
    thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert not heartbeat_file.exists()


def test_worker_aws_sqs_s3_paths_with_mocks(tmp_path: Path) -> None:
    """Worker handles SQS+S3 success, idempotent skip, retry, and terminal DLQ redrive."""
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

    worker = BatchWorker(
        backend="aws",
        sqs_queue_url="https://sqs.us-east-1.amazonaws.com/123456789012/ag-news-batch",
        s3_bucket="ag-news-artifacts",
        sqs_client=mock_sqs,
        s3_client=mock_s3,
        model_dir=MODELS_DIR,
        heartbeat_file=tmp_path / "worker.healthy",
        sqs_wait_time_seconds=0,
    )

    # 1. Empty SQS poll returns False.
    mock_sqs.receive_message.return_value = {"Messages": []}
    assert worker.run_once() is False

    # 2. Successful SQS+S3 execution deletes message and writes results to S3.
    mock_sqs.receive_message.return_value = {
        "Messages": [
            {
                "ReceiptHandle": "rh-success-1",
                "Attributes": {"ApproximateReceiveCount": "1"},
                "Body": json.dumps(
                    {
                        "job_id": "sqs-job-1",
                        "attempt": 1,
                        "headlines": [
                            "Apple launches new neural processor for laptops"
                        ],
                    }
                ),
            }
        ]
    }
    assert worker.run_once() is True
    assert worker.last_outcome == {
        "job_id": "sqs-job-1",
        "status": "completed",
        "attempts": 1,
    }
    mock_sqs.delete_message.assert_called_once_with(
        QueueUrl="https://sqs.us-east-1.amazonaws.com/123456789012/ag-news-batch",
        ReceiptHandle="rh-success-1",
    )
    saved_job = json.loads(s3_objects["batch-jobs/sqs-job-1.json"])
    saved_results = json.loads(s3_objects["batch-results/sqs-job-1.json"])
    assert saved_job["status"] == "completed"
    assert saved_job["processed_count"] == 1
    assert saved_results["results"][0]["predicted_category"] == "Sci/Tech"

    # 3. Redelivered SQS message for already completed job is idempotently deleted/skipped.
    mock_sqs.delete_message.reset_mock()
    mock_sqs.receive_message.return_value = {
        "Messages": [
            {
                "ReceiptHandle": "rh-dup-1",
                "Attributes": {"ApproximateReceiveCount": "2"},
                "Body": json.dumps(
                    {
                        "job_id": "sqs-job-1",
                        "attempt": 2,
                        "headlines": [
                            "Apple launches new neural processor for laptops"
                        ],
                    }
                ),
            }
        ]
    }
    assert worker.run_once() is True
    assert worker.last_outcome == {"job_id": "sqs-job-1", "status": "skipped"}
    mock_sqs.delete_message.assert_called_once_with(
        QueueUrl="https://sqs.us-east-1.amazonaws.com/123456789012/ag-news-batch",
        ReceiptHandle="rh-dup-1",
    )

    # 4. Transient failure (< 3) leaves SQS message undeleted for redelivery & sets status=queued.
    mock_sqs.delete_message.reset_mock()
    failing_processor = MagicMock()
    failing_processor.process.side_effect = RuntimeError("transient inference failure")
    failing_worker = BatchWorker(
        backend="aws",
        sqs_queue_url="https://sqs.us-east-1.amazonaws.com/123456789012/ag-news-batch",
        s3_bucket="ag-news-artifacts",
        sqs_client=mock_sqs,
        s3_client=mock_s3,
        model_dir=MODELS_DIR,
        processor=failing_processor,
        heartbeat_file=tmp_path / "worker.healthy",
        sqs_wait_time_seconds=0,
    )
    mock_sqs.receive_message.return_value = {
        "Messages": [
            {
                "ReceiptHandle": "rh-fail-1",
                "Attributes": {"ApproximateReceiveCount": "1"},
                "Body": json.dumps(
                    {
                        "job_id": "sqs-fail-1",
                        "attempt": 1,
                        "headlines": ["Federal Reserve meets today"],
                    }
                ),
            }
        ]
    }
    assert failing_worker.run_once() is True
    assert failing_worker.last_outcome["status"] == "requeued"
    mock_sqs.delete_message.assert_not_called()
    retry_job = json.loads(s3_objects["batch-jobs/sqs-fail-1.json"])
    assert retry_job["status"] == "queued"
    assert retry_job["attempts"] == 1

    # 5. Terminal failure (ApproximateReceiveCount == 3) records status=failed for SQS DLQ redrive.
    mock_sqs.receive_message.return_value = {
        "Messages": [
            {
                "ReceiptHandle": "rh-fail-3",
                "Attributes": {"ApproximateReceiveCount": "3"},
                "Body": json.dumps(
                    {
                        "job_id": "sqs-fail-1",
                        "attempt": 3,
                        "headlines": ["Federal Reserve meets today"],
                    }
                ),
            }
        ]
    }
    assert failing_worker.run_once() is True
    assert failing_worker.last_outcome["status"] == "failed"
    assert failing_worker.last_outcome["attempts"] == 3
    mock_sqs.delete_message.assert_not_called()
    failed_job = json.loads(s3_objects["batch-jobs/sqs-fail-1.json"])
    assert failed_job["status"] == "failed"
    assert failed_job["attempts"] == 3
    assert "transient inference failure" in failed_job["error"]


def test_worker_tolerates_unwritable_heartbeat_in_readonly_containers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AWS mode should not crash when Fargate readonlyRootFilesystem mounts non-writable /tmp."""
    mock_sqs = MagicMock()
    mock_s3 = MagicMock()
    mock_sqs.receive_message.return_value = {"Messages": []}

    def _deny_write(*_args, **_kwargs) -> None:
        raise PermissionError(13, "Permission denied", "/tmp/.worker.tmp")

    monkeypatch.setattr("worker.app.main.atomic_write_json", _deny_write)

    worker = BatchWorker(
        backend="aws",
        sqs_queue_url="https://sqs.ap-southeast-2.amazonaws.com/123456789012/queue",
        s3_bucket="test-bucket",
        sqs_client=mock_sqs,
        s3_client=mock_s3,
        model_dir=MODELS_DIR,
        heartbeat_file=tmp_path / "readonly" / "worker.healthy",
        poll_interval_seconds=0.01,
        sqs_wait_time_seconds=0,
    )

    stop_event = threading.Event()
    stop_event.set()
    worker.run_forever(stop_event=stop_event)
    assert worker.run_once() is False
    assert worker._heartbeat_warned is True
