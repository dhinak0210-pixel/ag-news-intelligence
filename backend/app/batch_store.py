"""Batch prediction job persistence and queueing backends (local filesystem and AWS SQS+S3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Protocol
import uuid

DEFAULT_BATCH_QUEUE_DIR = "/tmp/ag-news-batch"
JOB_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")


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
        results: list[dict[str, Any]] = []
        completed_path = self.completed_dir / f"{job_id}.json"
        if job_record.get("status") == "completed" and completed_path.is_file():
            completed_payload = json.loads(completed_path.read_text(encoding="utf-8"))
            results = list(completed_payload.get("results", []))
            if not job_record.get("category_counts") and completed_payload.get(
                "category_counts"
            ):
                job_record["category_counts"] = dict(
                    completed_payload["category_counts"]
                )
            if not job_record.get("processed_count") and results:
                job_record["processed_count"] = len(results)

        return {
            "job_id": job_record["job_id"],
            "status": job_record["status"],
            "total_headlines": int(job_record["total_headlines"]),
            "processed_count": int(job_record.get("processed_count", 0)),
            "attempts": int(job_record.get("attempts", 0)),
            "created_at": job_record["created_at"],
            "updated_at": job_record["updated_at"],
            "error": job_record.get("error"),
            "category_counts": dict(job_record.get("category_counts", {})),
            "results": results,
        }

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


class AwsBatchStore:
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
        self.sqs_queue_url = sqs_queue_url
        self.s3_bucket = s3_bucket

        if sqs_client is None or s3_client is None:
            import boto3

            resolved_region = region_name or os.getenv("AWS_REGION") or os.getenv(
                "AWS_DEFAULT_REGION"
            )
            client_kwargs = {"region_name": resolved_region} if resolved_region else {}
            if sqs_client is None:
                sqs_client = boto3.client("sqs", **client_kwargs)
            if s3_client is None:
                s3_client = boto3.client("s3", **client_kwargs)

        self._sqs = sqs_client
        self._s3 = s3_client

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

    def submit_job(
        self,
        headlines: Sequence[str],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist job record in S3 and enqueue payload to SQS, with idempotent replay."""
        if job_id is not None:
            if not JOB_ID_PATTERN.fullmatch(job_id):
                raise ValueError("Invalid job_id format.")
            existing = self._get_s3_json(self._job_key(job_id))
            if existing is not None:
                return {
                    "job_id": existing["job_id"],
                    "status": existing["status"],
                    "total_headlines": int(existing["total_headlines"]),
                    "created_at": existing["created_at"],
                    "idempotent_replay": True,
                }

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

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch job status and results from S3, returning None if unknown."""
        if not JOB_ID_PATTERN.fullmatch(job_id):
            return None

        job_record = self._get_s3_json(self._job_key(job_id))
        if job_record is None:
            return None

        results: list[dict[str, Any]] = []
        if job_record.get("status") == "completed":
            completed_payload = self._get_s3_json(self._results_key(job_id))
            if completed_payload is not None:
                results = list(completed_payload.get("results", []))
                if not job_record.get("category_counts") and completed_payload.get(
                    "category_counts"
                ):
                    job_record["category_counts"] = dict(
                        completed_payload["category_counts"]
                    )
                if not job_record.get("processed_count") and results:
                    job_record["processed_count"] = len(results)

        return {
            "job_id": job_record["job_id"],
            "status": job_record["status"],
            "total_headlines": int(job_record["total_headlines"]),
            "processed_count": int(job_record.get("processed_count", 0)),
            "attempts": int(job_record.get("attempts", 0)),
            "created_at": job_record["created_at"],
            "updated_at": job_record["updated_at"],
            "error": job_record.get("error"),
            "category_counts": dict(job_record.get("category_counts", {})),
            "results": results,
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
    """Instantiate either LocalBatchStore or AwsBatchStore based on configuration."""
    mode = (
        backend
        if backend is not None
        else os.getenv("BATCH_BACKEND", "auto")
    ).strip().lower()
    if mode not in {"auto", "local", "aws"}:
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

    return LocalBatchStore(queue_dir=queue_dir)
