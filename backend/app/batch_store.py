"""Batch prediction job persistence and queueing backends (local filesystem and AWS SQS+S3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Protocol
import uuid

logger = logging.getLogger(__name__)

DEFAULT_BATCH_QUEUE_DIR = "/tmp/ag-news-batch"
JOB_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
MAX_BATCH_ATTEMPTS = 3


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with Z suffix."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON to target_path via a same-directory temporary file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.stem}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _is_s3_not_found(exc: Exception, s3_client: Any = None) -> bool:
    """Return True if an S3 exception represents a missing object."""
    no_such_key_exc = getattr(getattr(s3_client, "exceptions", None), "NoSuchKey", None)
    if (
        isinstance(no_such_key_exc, type)
        and issubclass(no_such_key_exc, BaseException)
        and isinstance(exc, no_such_key_exc)
    ):
        return True
    if isinstance(exc, FileNotFoundError):
        return True
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = str(response.get("Error", {}).get("Code", ""))
        if code in {"NoSuchKey", "404", "NotFound"}:
            return True
    return False


class BatchStore(Protocol):
    """Protocol implemented by local and AWS batch job stores."""

    backend_name: str

    def submit_job(
        self,
        headlines: Sequence[str],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist and enqueue a batch job, honoring client-supplied job_id idempotency."""

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch job metadata and predictions, returning None if not found."""

    def queue_stats(self) -> dict[str, Any]:
        """Return queue depth and state counts for observability."""


def execute_batch_predictions(
    job_id: str,
    headlines: Sequence[str],
    model_service: Any,
) -> tuple[dict[str, int], dict[str, Any], list[dict[str, Any]]]:
    """Run batch inference with model_service and build category summary plus result payload."""
    results = model_service.predict_batch(headlines)
    ordered_labels = list(
        getattr(model_service, "classes", [])
        or ("World", "Sports", "Business", "Sci/Tech")
    )
    category_counts: dict[str, int] = {label: 0 for label in ordered_labels}
    for item in results:
        category = item["predicted_category"]
        category_counts[category] = category_counts.get(category, 0) + 1

    now = utc_now_iso()
    batch_output = {
        "job_id": job_id,
        "model_version": str(
            getattr(model_service, "model_version", None) or "unknown"
        ),
        "category_counts": category_counts,
        "results": results,
        "completed_at": now,
    }
    return category_counts, batch_output, results


def _build_job_status_payload(
    job_record: dict[str, Any],
    completed_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Hydrate unified BatchJobStatusResponse payload from persisted metadata and results."""
    results: list[dict[str, Any]] = []
    category_counts = dict(job_record.get("category_counts", {}))
    processed_count = int(job_record.get("processed_count", 0))

    if completed_payload is not None and job_record.get("status") == "completed":
        results = list(completed_payload.get("results", []))
        if not category_counts and completed_payload.get("category_counts"):
            category_counts = dict(completed_payload["category_counts"])
        if not processed_count and results:
            processed_count = len(results)

    return {
        "job_id": job_record["job_id"],
        "status": job_record["status"],
        "total_headlines": int(job_record["total_headlines"]),
        "processed_count": processed_count,
        "attempts": int(job_record.get("attempts", 0)),
        "created_at": job_record["created_at"],
        "updated_at": job_record["updated_at"],
        "error": job_record.get("error"),
        "category_counts": category_counts,
        "results": results,
    }


class LocalBatchStore:
    """Atomic file-backed batch queue and status store for local/Docker/pytest execution."""

    backend_name = "local"

    def __init__(self, queue_dir: Path | str | None = None) -> None:
        resolved_dir = (
            Path(queue_dir)
            if queue_dir is not None
            else Path(os.getenv("BATCH_QUEUE_DIR", "").strip() or DEFAULT_BATCH_QUEUE_DIR)
        )
        self.queue_dir = resolved_dir
        self.jobs_dir = self.queue_dir / "jobs"
        self.pending_dir = self.queue_dir / "pending"
        self.processing_dir = self.queue_dir / "processing"
        self.completed_dir = self.queue_dir / "completed"
        self.dlq_dir = self.queue_dir / "dlq"
        self._lock = threading.Lock()
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        for directory in (
            self.jobs_dir,
            self.pending_dir,
            self.processing_dir,
            self.completed_dir,
            self.dlq_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def submit_job(
        self,
        headlines: Sequence[str],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Create and enqueue a batch job, or replay an existing record if job_id exists."""
        if job_id is not None and not JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("Invalid job_id format.")

        resolved_job_id = job_id or f"job-{uuid.uuid4().hex[:16]}"
        headline_list = list(headlines)
        self._ensure_dirs()
        lock_path = self.queue_dir / ".submit.lock"

        with self._lock:
            with lock_path.open("a+", encoding="utf-8") as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    job_path = self.jobs_dir / f"{resolved_job_id}.json"
                    if job_path.is_file():
                        existing = json.loads(job_path.read_text(encoding="utf-8"))
                        return {
                            "job_id": existing["job_id"],
                            "status": existing["status"],
                            "total_headlines": int(existing["total_headlines"]),
                            "created_at": existing["created_at"],
                            "idempotent_replay": True,
                        }

                    now = utc_now_iso()
                    job_record: dict[str, Any] = {
                        "job_id": resolved_job_id,
                        "status": "queued",
                        "total_headlines": len(headline_list),
                        "processed_count": 0,
                        "attempts": 0,
                        "created_at": now,
                        "updated_at": now,
                        "error": None,
                        "category_counts": {},
                    }
                    queue_message: dict[str, Any] = {
                        "job_id": resolved_job_id,
                        "attempt": 1,
                        "headlines": headline_list,
                        "enqueued_at": now,
                    }

                    # Persist job status before enqueueing message so workers always see metadata.
                    atomic_write_json(job_path, job_record)
                    atomic_write_json(
                        self.pending_dir / f"{resolved_job_id}.json", queue_message
                    )
                    return {
                        "job_id": resolved_job_id,
                        "status": "queued",
                        "total_headlines": len(headline_list),
                        "created_at": now,
                        "idempotent_replay": False,
                    }
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Return job status and results if completed, or None when unknown."""
        if not JOB_ID_PATTERN.fullmatch(job_id):
            return None

        job_path = self.jobs_dir / f"{job_id}.json"
        if not job_path.is_file():
            return None

        job_record = json.loads(job_path.read_text(encoding="utf-8"))
        completed_payload: dict[str, Any] | None = None
        completed_path = self.completed_dir / f"{job_id}.json"
        if job_record.get("status") == "completed" and completed_path.is_file():
            completed_payload = json.loads(completed_path.read_text(encoding="utf-8"))
        return _build_job_status_payload(job_record, completed_payload)

    def queue_stats(self) -> dict[str, Any]:
        """Return counts across local queue directories."""
        self._ensure_dirs()
        return {
            "backend": self.backend_name,
            "pending": len(list(self.pending_dir.glob("*.json"))),
            "processing": len(list(self.processing_dir.glob("*.json"))),
            "completed": len(list(self.completed_dir.glob("*.json"))),
            "dlq": len(list(self.dlq_dir.glob("*.json"))),
            "total_jobs": len(list(self.jobs_dir.glob("*.json"))),
        }

    def process_next_job(
        self,
        model_service: Any,
        *,
        max_attempts: int = MAX_BATCH_ATTEMPTS,
    ) -> bool:
        """Claim and execute at most one pending local batch job using model_service."""
        if model_service is None or not getattr(model_service, "is_loaded", False):
            return False

        self._ensure_dirs()
        candidates = sorted(
            (p for p in self.pending_dir.glob("*.json") if not p.name.startswith(".")),
            key=lambda p: (p.stat().st_mtime, p.name),
        )
        if not candidates:
            return False

        claimed_file: Path | None = None
        for candidate in candidates:
            target = self.processing_dir / candidate.name
            try:
                os.replace(candidate, target)
                claimed_file = target
                break
            except FileNotFoundError:
                continue

        if claimed_file is None:
            return False

        fallback_job_id = claimed_file.stem
        try:
            message = json.loads(claimed_file.read_text(encoding="utf-8"))
            job_id = str(message["job_id"])
            raw_headlines = message.get("headlines", [])
            if not isinstance(raw_headlines, list):
                raise TypeError("headlines must be a JSON array")
            headlines = [str(item) for item in raw_headlines]
            msg_attempt = int(message.get("attempt", 1))
        except Exception as exc:
            now = utc_now_iso()
            error_reason = f"Malformed queue message ({type(exc).__name__}: {exc})"
            dlq_path = self.dlq_dir / f"{fallback_job_id}.json"
            atomic_write_json(
                claimed_file,
                {
                    "job_id": fallback_job_id,
                    "attempt": 1,
                    "attempts": 1,
                    "error": error_reason,
                    "failed_at": now,
                },
            )
            os.replace(claimed_file, dlq_path)
            job_path = self.jobs_dir / f"{fallback_job_id}.json"
            if job_path.is_file():
                record = json.loads(job_path.read_text(encoding="utf-8"))
                record.update(
                    {
                        "status": "failed",
                        "attempts": max(1, int(record.get("attempts", 0))),
                        "error": error_reason,
                        "updated_at": now,
                    }
                )
                atomic_write_json(job_path, record)
            return True

        job_path = self.jobs_dir / f"{job_id}.json"
        completed_path = self.completed_dir / f"{job_id}.json"
        if job_path.is_file():
            job_record = json.loads(job_path.read_text(encoding="utf-8"))
        else:
            now = utc_now_iso()
            job_record = {
                "job_id": job_id,
                "status": "queued",
                "total_headlines": len(headlines),
                "processed_count": 0,
                "attempts": 0,
                "created_at": now,
                "updated_at": now,
                "error": None,
                "category_counts": {},
            }

        if job_record.get("status") == "completed" or completed_path.is_file():
            claimed_file.unlink(missing_ok=True)
            return True

        attempts = max(int(job_record.get("attempts", 0)) + 1, msg_attempt)
        job_record["status"] = "processing"
        job_record["attempts"] = attempts
        job_record["updated_at"] = utc_now_iso()
        atomic_write_json(job_path, job_record)

        try:
            category_counts, batch_output, results = execute_batch_predictions(
                job_id, headlines, model_service
            )
            now = batch_output["completed_at"]
            atomic_write_json(completed_path, batch_output)
            job_record.update(
                {
                    "status": "completed",
                    "processed_count": len(results),
                    "attempts": attempts,
                    "category_counts": category_counts,
                    "error": None,
                    "updated_at": now,
                }
            )
            atomic_write_json(job_path, job_record)
            claimed_file.unlink(missing_ok=True)
            return True
        except Exception as exc:
            error_reason = f"{type(exc).__name__}: {exc}"
            now = utc_now_iso()
            if attempts >= max_attempts:
                atomic_write_json(
                    self.dlq_dir / f"{job_id}.json",
                    {
                        "job_id": job_id,
                        "attempt": attempts,
                        "attempts": attempts,
                        "headlines": headlines,
                        "error": error_reason,
                        "failed_at": now,
                    },
                )
                claimed_file.unlink(missing_ok=True)
                job_record.update(
                    {
                        "status": "failed",
                        "attempts": attempts,
                        "error": error_reason,
                        "updated_at": now,
                    }
                )
            else:
                atomic_write_json(
                    claimed_file,
                    {
                        "job_id": job_id,
                        "attempt": attempts + 1,
                        "headlines": headlines,
                        "last_error": error_reason,
                    },
                )
                os.replace(claimed_file, self.pending_dir / f"{job_id}.json")
                job_record.update(
                    {
                        "status": "queued",
                        "attempts": attempts,
                        "error": error_reason,
                        "updated_at": now,
                    }
                )
            atomic_write_json(job_path, job_record)
            return True


class EmbeddedBatchWorker:
    """In-process background daemon draining LocalBatchStore when no standalone worker runs."""

    def __init__(
        self,
        *,
        store: LocalBatchStore,
        model_service: Any,
        poll_interval_seconds: float = 0.25,
    ) -> None:
        self._store = store
        self._model_service = model_service
        self._poll_interval = max(0.05, float(poll_interval_seconds))
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the background daemon thread if not already running."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="ag-news-embedded-batch-worker",
            daemon=True,
        )
        self._thread.start()
        logger.info("Started embedded in-process local batch worker.")

    def notify(self) -> None:
        """Wake the worker immediately after a new job is enqueued."""
        self._wake_event.set()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the worker loop to exit and wait up to timeout seconds."""
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = self._store.process_next_job(self._model_service)
            except Exception:  # pragma: no cover - defensive guard for background thread
                logger.exception("Embedded batch worker iteration failed.")
                processed = False

            if processed:
                continue

            self._wake_event.wait(timeout=self._poll_interval)
            self._wake_event.clear()


class _BaseS3JobStore:
    """Shared S3 persistence helpers for AWS SQS+S3 and inline S3 serverless batch stores."""

    backend_name: str = "s3"

    def __init__(
        self,
        *,
        s3_bucket: str,
        s3_client: Any = None,
        region_name: str | None = None,
    ) -> None:
        if not s3_bucket:
            raise ValueError("s3_bucket is required for S3-backed batch stores.")
        self.s3_bucket = s3_bucket
        self._s3 = s3_client if s3_client is not None else self._build_client("s3", region_name)

    @staticmethod
    def _build_client(service_name: str, region_name: str | None) -> Any:
        import boto3

        resolved_region = region_name or os.getenv("AWS_REGION") or os.getenv(
            "AWS_DEFAULT_REGION"
        )
        client_kwargs = {"region_name": resolved_region} if resolved_region else {}
        return boto3.client(service_name, **client_kwargs)

    @staticmethod
    def _job_key(job_id: str) -> str:
        return f"batch-jobs/{job_id}.json"

    @staticmethod
    def _results_key(job_id: str) -> str:
        return f"batch-results/{job_id}.json"

    def _get_s3_json(self, key: str) -> dict[str, Any] | None:
        try:
            response = self._s3.get_object(Bucket=self.s3_bucket, Key=key)
        except Exception as exc:
            if _is_s3_not_found(exc, self._s3):
                return None
            raise
        raw_body = response["Body"].read()
        if isinstance(raw_body, bytes):
            raw_body = raw_body.decode("utf-8")
        return json.loads(raw_body)

    def _put_s3_json(self, key: str, payload: dict[str, Any]) -> None:
        self._s3.put_object(
            Bucket=self.s3_bucket,
            Key=key,
            Body=json.dumps(payload).encode("utf-8"),
            ContentType="application/json",
        )

    def _get_existing_replay(self, job_id: str | None) -> dict[str, Any] | None:
        if job_id is None:
            return None
        if not JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("Invalid job_id format.")
        existing = self._get_s3_json(self._job_key(job_id))
        if existing is None:
            return None
        return {
            "job_id": existing["job_id"],
            "status": existing["status"],
            "total_headlines": int(existing["total_headlines"]),
            "created_at": existing["created_at"],
            "idempotent_replay": True,
        }

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch job status and results from S3, returning None if unknown."""
        if not JOB_ID_PATTERN.fullmatch(job_id):
            return None

        job_record = self._get_s3_json(self._job_key(job_id))
        if job_record is None:
            return None

        completed_payload: dict[str, Any] | None = None
        if job_record.get("status") == "completed":
            completed_payload = self._get_s3_json(self._results_key(job_id))
        return _build_job_status_payload(job_record, completed_payload)


class S3BatchStore(_BaseS3JobStore):
    """Serverless S3-backed batch store executing predictions inline with durable S3 state."""

    backend_name = "s3"

    def submit_job(
        self,
        headlines: Sequence[str],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist queued job metadata in S3 (honoring idempotent replay)."""
        replay = self._get_existing_replay(job_id)
        if replay is not None:
            return replay

        resolved_job_id = job_id or f"job-{uuid.uuid4().hex[:16]}"
        headline_list = list(headlines)
        now = utc_now_iso()
        job_record: dict[str, Any] = {
            "job_id": resolved_job_id,
            "status": "queued",
            "total_headlines": len(headline_list),
            "processed_count": 0,
            "attempts": 0,
            "created_at": now,
            "updated_at": now,
            "error": None,
            "category_counts": {},
        }
        self._put_s3_json(self._job_key(resolved_job_id), job_record)
        return {
            "job_id": resolved_job_id,
            "status": "queued",
            "total_headlines": len(headline_list),
            "created_at": now,
            "idempotent_replay": False,
        }

    def submit_and_process_job(
        self,
        headlines: Sequence[str],
        model_service: Any,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute batch predictions inline and persist both results and status in S3."""
        replay = self._get_existing_replay(job_id)
        if replay is not None:
            return replay

        resolved_job_id = job_id or f"job-{uuid.uuid4().hex[:16]}"
        headline_list = list(headlines)
        created_at = utc_now_iso()

        try:
            category_counts, batch_output, results = execute_batch_predictions(
                resolved_job_id, headline_list, model_service
            )
            completed_at = batch_output["completed_at"]
            self._put_s3_json(self._results_key(resolved_job_id), batch_output)
            final_status = "completed"
            job_record: dict[str, Any] = {
                "job_id": resolved_job_id,
                "status": final_status,
                "total_headlines": len(headline_list),
                "processed_count": len(results),
                "attempts": 1,
                "created_at": created_at,
                "updated_at": completed_at,
                "error": None,
                "category_counts": category_counts,
            }
        except Exception as exc:
            final_status = "failed"
            job_record = {
                "job_id": resolved_job_id,
                "status": final_status,
                "total_headlines": len(headline_list),
                "processed_count": 0,
                "attempts": 1,
                "created_at": created_at,
                "updated_at": utc_now_iso(),
                "error": f"{type(exc).__name__}: {exc}",
                "category_counts": {},
            }

        self._put_s3_json(self._job_key(resolved_job_id), job_record)
        return {
            "job_id": resolved_job_id,
            "status": final_status,
            "total_headlines": len(headline_list),
            "created_at": created_at,
            "idempotent_replay": False,
        }

    def queue_stats(self) -> dict[str, Any]:
        """Return lightweight queue telemetry for S3 inline serverless execution."""
        return {
            "backend": self.backend_name,
            "pending": 0,
            "processing": 0,
        }


class AwsBatchStore(_BaseS3JobStore):
    """AWS SQS + S3 backed batch job persistence and queueing store."""

    backend_name = "aws"

    def __init__(
        self,
        *,
        sqs_queue_url: str,
        s3_bucket: str,
        sqs_client: Any = None,
        s3_client: Any = None,
        region_name: str | None = None,
    ) -> None:
        if not sqs_queue_url or not s3_bucket:
            raise ValueError(
                "Both sqs_queue_url and s3_bucket are required for AWS batch backend."
            )
        super().__init__(s3_bucket=s3_bucket, s3_client=s3_client, region_name=region_name)
        self.sqs_queue_url = sqs_queue_url
        self._sqs = (
            sqs_client
            if sqs_client is not None
            else self._build_client("sqs", region_name)
        )

    def submit_job(
        self,
        headlines: Sequence[str],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist job record in S3 and enqueue payload to SQS, with idempotent replay."""
        replay = self._get_existing_replay(job_id)
        if replay is not None:
            return replay

        resolved_job_id = job_id or f"job-{uuid.uuid4().hex[:16]}"
        headline_list = list(headlines)
        now = utc_now_iso()
        job_record: dict[str, Any] = {
            "job_id": resolved_job_id,
            "status": "queued",
            "total_headlines": len(headline_list),
            "processed_count": 0,
            "attempts": 0,
            "created_at": now,
            "updated_at": now,
            "error": None,
            "category_counts": {},
        }
        self._put_s3_json(self._job_key(resolved_job_id), job_record)

        message_body = json.dumps(
            {
                "job_id": resolved_job_id,
                "attempt": 1,
                "headlines": headline_list,
            }
        )
        send_kwargs: dict[str, Any] = {
            "QueueUrl": self.sqs_queue_url,
            "MessageBody": message_body,
        }
        if self.sqs_queue_url.endswith(".fifo"):
            send_kwargs["MessageGroupId"] = resolved_job_id
            send_kwargs["MessageDeduplicationId"] = resolved_job_id
        self._sqs.send_message(**send_kwargs)

        return {
            "job_id": resolved_job_id,
            "status": "queued",
            "total_headlines": len(headline_list),
            "created_at": now,
            "idempotent_replay": False,
        }

    def queue_stats(self) -> dict[str, Any]:
        """Fetch approximate queue depth attributes from SQS."""
        try:
            response = self._sqs.get_queue_attributes(
                QueueUrl=self.sqs_queue_url,
                AttributeNames=[
                    "ApproximateNumberOfMessages",
                    "ApproximateNumberOfMessagesNotVisible",
                ],
            )
            attrs = response.get("Attributes", {})
            return {
                "backend": self.backend_name,
                "pending": int(attrs.get("ApproximateNumberOfMessages", 0)),
                "processing": int(
                    attrs.get("ApproximateNumberOfMessagesNotVisible", 0)
                ),
            }
        except Exception as exc:
            return {
                "backend": self.backend_name,
                "pending": 0,
                "processing": 0,
                "error": str(exc),
            }


def create_batch_store(
    *,
    backend: str | None = None,
    queue_dir: Path | str | None = None,
    sqs_queue_url: str | None = None,
    s3_bucket: str | None = None,
    sqs_client: Any = None,
    s3_client: Any = None,
) -> BatchStore:
    """Instantiate LocalBatchStore, S3BatchStore, or AwsBatchStore based on configuration."""
    mode = (
        backend
        if backend is not None
        else os.getenv("BATCH_BACKEND", "auto")
    ).strip().lower()
    if mode not in {"auto", "local", "aws", "s3"}:
        raise ValueError(f"Unsupported BATCH_BACKEND: {mode!r}")

    resolved_sqs = (
        sqs_queue_url
        if sqs_queue_url is not None
        else os.getenv("SQS_QUEUE_URL", "")
    ).strip()
    resolved_bucket = (
        s3_bucket
        if s3_bucket is not None
        else os.getenv("MODEL_S3_BUCKET", "")
    ).strip()

    use_aws = mode == "aws" or (mode == "auto" and bool(resolved_sqs and resolved_bucket))
    if use_aws:
        return AwsBatchStore(
            sqs_queue_url=resolved_sqs,
            s3_bucket=resolved_bucket,
            sqs_client=sqs_client,
            s3_client=s3_client,
        )

    use_s3_inline = mode == "s3" or (mode == "auto" and bool(resolved_bucket))
    if use_s3_inline:
        return S3BatchStore(
            s3_bucket=resolved_bucket,
            s3_client=s3_client,
        )

    return LocalBatchStore(queue_dir=queue_dir)
