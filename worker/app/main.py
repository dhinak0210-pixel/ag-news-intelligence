"""Background worker loop polling local or AWS SQS+S3 batch queues."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import signal
import threading
import time
from typing import Any

from .processor import (
    MAX_RECEIVE_COUNT,
    BatchProcessor,
    ModelService,
    atomic_write_json,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

DEFAULT_BATCH_QUEUE_DIR = "/tmp/ag-news-batch"
DEFAULT_HEARTBEAT_FILE = "/tmp/worker.healthy"


def _is_s3_not_found(exc: Exception, s3_client: Any = None) -> bool:
    """Return True if an S3 exception indicates the requested object does not exist."""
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


class BatchWorker:
    """Polls local filesystem queues or AWS SQS+S3 and executes batch inference jobs."""

    def __init__(
        self,
        *,
        backend: str | None = None,
        queue_dir: Path | str | None = None,
        sqs_queue_url: str | None = None,
        s3_bucket: str | None = None,
        sqs_dlq_url: str | None = None,
        sqs_client: Any = None,
        s3_client: Any = None,
        model_dir: Path | str | None = None,
        model_service: ModelService | None = None,
        processor: BatchProcessor | None = None,
        heartbeat_file: Path | str | None = None,
        poll_interval_seconds: float | None = None,
        sqs_wait_time_seconds: int | None = None,
        max_receive_count: int = MAX_RECEIVE_COUNT,
        processing_timeout_seconds: float = 300.0,
    ) -> None:
        resolved_mode = (
            backend
            if backend is not None
            else os.getenv("BATCH_BACKEND", "auto")
        ).strip().lower()
        if resolved_mode not in {"auto", "local", "aws"}:
            raise ValueError(f"Unsupported BATCH_BACKEND: {resolved_mode!r}")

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

        use_aws = resolved_mode == "aws" or (
            resolved_mode == "auto" and bool(resolved_sqs and resolved_bucket)
        )
        self.backend_name = "aws" if use_aws else "local"
        self.sqs_queue_url = resolved_sqs
        self.s3_bucket = resolved_bucket
        self.sqs_dlq_url = (
            sqs_dlq_url
            if sqs_dlq_url is not None
            else os.getenv("SQS_DLQ_URL", "")
        ).strip()

        if self.backend_name == "aws":
            if not self.sqs_queue_url or not self.s3_bucket:
                raise ValueError(
                    "Both SQS_QUEUE_URL and MODEL_S3_BUCKET are required for AWS worker mode."
                )
            if sqs_client is None or s3_client is None:
                import boto3

                region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
                kwargs = {"region_name": region} if region else {}
                if sqs_client is None:
                    sqs_client = boto3.client("sqs", **kwargs)
                if s3_client is None:
                    s3_client = boto3.client("s3", **kwargs)
        self._sqs = sqs_client
        self._s3 = s3_client

        resolved_queue_dir = (
            Path(queue_dir)
            if queue_dir is not None
            else Path(os.getenv("BATCH_QUEUE_DIR", "").strip() or DEFAULT_BATCH_QUEUE_DIR)
        )
        self.queue_dir = resolved_queue_dir
        self.jobs_dir = self.queue_dir / "jobs"
        self.pending_dir = self.queue_dir / "pending"
        self.processing_dir = self.queue_dir / "processing"
        self.completed_dir = self.queue_dir / "completed"
        self.dlq_dir = self.queue_dir / "dlq"
        if self.backend_name == "local":
            self._ensure_local_dirs()

        self.model_service = model_service or ModelService(model_dir=model_dir)
        self.processor = processor or BatchProcessor(self.model_service)

        resolved_hb = (
            Path(heartbeat_file)
            if heartbeat_file is not None
            else Path(
                os.getenv("WORKER_HEARTBEAT_FILE", "").strip() or DEFAULT_HEARTBEAT_FILE
            )
        )
        self.heartbeat_file = resolved_hb
        self.poll_interval_seconds = (
            poll_interval_seconds
            if poll_interval_seconds is not None
            else float(os.getenv("WORKER_POLL_INTERVAL_SECONDS", "1.0"))
        )
        self.sqs_wait_time_seconds = (
            sqs_wait_time_seconds
            if sqs_wait_time_seconds is not None
            else int(os.getenv("SQS_WAIT_TIME_SECONDS", "10"))
        )
        self.max_receive_count = max(1, int(max_receive_count))
        self.processing_timeout_seconds = max(1.0, float(processing_timeout_seconds))
        self.last_outcome: dict[str, Any] | None = None
        self._heartbeat_warned = False

    def _ensure_local_dirs(self) -> None:
        for directory in (
            self.jobs_dir,
            self.pending_dir,
            self.processing_dir,
            self.completed_dir,
            self.dlq_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def ensure_model_loaded(self) -> None:
        """Load model artifacts if not already loaded."""
        if not self.model_service.is_loaded:
            self.model_service.load()

    def write_heartbeat(self) -> None:
        """Write or refresh the worker liveness heartbeat file when writable."""
        payload = {
            "status": "healthy",
            "pid": os.getpid(),
            "backend": self.backend_name,
            "model_loaded": self.model_service.is_loaded,
            "updated_at": utc_now_iso(),
        }
        try:
            atomic_write_json(self.heartbeat_file, payload)
        except OSError as exc:
            if not self._heartbeat_warned:
                logger.warning(
                    "Heartbeat file %s is not writable (%s); continuing without file heartbeat",
                    self.heartbeat_file,
                    exc,
                )
                self._heartbeat_warned = True

    def _recover_stale_local_processing(self) -> None:
        """Re-queue stale in-flight local messages left behind by crashed workers."""
        now = time.time()
        for proc_file in self.processing_dir.glob("*.json"):
            if proc_file.name.startswith("."):
                continue
            try:
                age = now - proc_file.stat().st_mtime
            except FileNotFoundError:
                continue
            if age > self.processing_timeout_seconds:
                pending_target = self.pending_dir / proc_file.name
                try:
                    os.replace(proc_file, pending_target)
                    logger.warning("Recovered stale processing message %s", proc_file.name)
                except FileNotFoundError:
                    pass

    def _load_or_init_local_job(self, job_id: str, total_headlines: int) -> dict[str, Any]:
        job_path = self.jobs_dir / f"{job_id}.json"
        if job_path.is_file():
            return json.loads(job_path.read_text(encoding="utf-8"))
        now = utc_now_iso()
        return {
            "job_id": job_id,
            "status": "queued",
            "total_headlines": total_headlines,
            "processed_count": 0,
            "attempts": 0,
            "created_at": now,
            "updated_at": now,
            "error": None,
            "category_counts": {},
        }

    def _run_once_local(self) -> bool:
        self._ensure_local_dirs()
        self._recover_stale_local_processing()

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
            headlines = list(message.get("headlines", []))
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
            self.last_outcome = {
                "job_id": fallback_job_id,
                "status": "failed",
                "reason": error_reason,
            }
            return True

        job_path = self.jobs_dir / f"{job_id}.json"
        completed_path = self.completed_dir / f"{job_id}.json"
        job_record = self._load_or_init_local_job(job_id, len(headlines))

        # Idempotent execution: never recompute if job was already completed.
        if job_record.get("status") == "completed" or completed_path.is_file():
            if job_record.get("status") != "completed" and completed_path.is_file():
                completed_data = json.loads(completed_path.read_text(encoding="utf-8"))
                job_record["status"] = "completed"
                job_record["processed_count"] = len(completed_data.get("results", []))
                job_record["category_counts"] = completed_data.get(
                    "category_counts", {}
                )
                job_record["updated_at"] = utc_now_iso()
                atomic_write_json(job_path, job_record)
            claimed_file.unlink(missing_ok=True)
            logger.info("Idempotent skip for already completed batch job %s", job_id)
            self.last_outcome = {"job_id": job_id, "status": "skipped"}
            return True

        attempts = max(int(job_record.get("attempts", 0)) + 1, msg_attempt)
        job_record["status"] = "processing"
        job_record["attempts"] = attempts
        job_record["updated_at"] = utc_now_iso()
        atomic_write_json(job_path, job_record)

        try:
            self.ensure_model_loaded()
            batch_output = self.processor.process(job_id=job_id, headlines=headlines)
            atomic_write_json(completed_path, batch_output)

            now = utc_now_iso()
            job_record.update(
                {
                    "status": "completed",
                    "processed_count": len(batch_output["results"]),
                    "attempts": attempts,
                    "category_counts": batch_output["category_counts"],
                    "error": None,
                    "updated_at": now,
                }
            )
            atomic_write_json(job_path, job_record)
            claimed_file.unlink(missing_ok=True)
            self.last_outcome = {
                "job_id": job_id,
                "status": "completed",
                "attempts": attempts,
            }
            return True
        except Exception as exc:
            error_reason = f"{type(exc).__name__}: {exc}"
            now = utc_now_iso()
            logger.warning(
                "Batch job %s failed on attempt %d/%d: %s",
                job_id,
                attempts,
                self.max_receive_count,
                error_reason,
            )

            if attempts < self.max_receive_count:
                job_record.update(
                    {
                        "status": "queued",
                        "attempts": attempts,
                        "error": error_reason,
                        "updated_at": now,
                    }
                )
                atomic_write_json(job_path, job_record)

                retry_message = {
                    **message,
                    "attempt": attempts + 1,
                    "last_error": error_reason,
                    "requeued_at": now,
                }
                atomic_write_json(self.pending_dir / f"{job_id}.json", retry_message)
                claimed_file.unlink(missing_ok=True)
                self.last_outcome = {
                    "job_id": job_id,
                    "status": "requeued",
                    "attempts": attempts,
                    "error": error_reason,
                }
            else:
                dlq_payload = {
                    **message,
                    "attempt": attempts,
                    "attempts": attempts,
                    "error": error_reason,
                    "failed_at": now,
                }
                atomic_write_json(claimed_file, dlq_payload)
                os.replace(claimed_file, self.dlq_dir / f"{job_id}.json")

                job_record.update(
                    {
                        "status": "failed",
                        "attempts": attempts,
                        "error": error_reason,
                        "updated_at": now,
                    }
                )
                atomic_write_json(job_path, job_record)
                self.last_outcome = {
                    "job_id": job_id,
                    "status": "failed",
                    "attempts": attempts,
                    "error": error_reason,
                }
            return True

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

    def _run_once_aws(self) -> bool:
        response = self._sqs.receive_message(
            QueueUrl=self.sqs_queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=self.sqs_wait_time_seconds,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages = response.get("Messages", [])
        if not messages:
            return False

        for msg in messages:
            receipt_handle = msg["ReceiptHandle"]
            body = json.loads(msg["Body"])
            job_id = str(body["job_id"])
            headlines = list(body.get("headlines", []))
            attrs = msg.get("Attributes", {})
            receive_count = int(
                attrs.get("ApproximateReceiveCount", body.get("attempt", 1))
            )

            job_key = f"batch-jobs/{job_id}.json"
            results_key = f"batch-results/{job_id}.json"
            now = utc_now_iso()
            job_record = self._get_s3_json(job_key) or {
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

            if job_record.get("status") == "completed":
                self._sqs.delete_message(
                    QueueUrl=self.sqs_queue_url, ReceiptHandle=receipt_handle
                )
                logger.info("Idempotent skip for completed S3/SQS batch job %s", job_id)
                self.last_outcome = {"job_id": job_id, "status": "skipped"}
                continue

            job_record["status"] = "processing"
            job_record["attempts"] = receive_count
            job_record["updated_at"] = now
            self._put_s3_json(job_key, job_record)

            try:
                self.ensure_model_loaded()
                batch_output = self.processor.process(
                    job_id=job_id, headlines=headlines
                )
                self._put_s3_json(results_key, batch_output)

                completed_at = utc_now_iso()
                job_record.update(
                    {
                        "status": "completed",
                        "processed_count": len(batch_output["results"]),
                        "attempts": receive_count,
                        "category_counts": batch_output["category_counts"],
                        "error": None,
                        "updated_at": completed_at,
                    }
                )
                self._put_s3_json(job_key, job_record)
                self._sqs.delete_message(
                    QueueUrl=self.sqs_queue_url, ReceiptHandle=receipt_handle
                )
                self.last_outcome = {
                    "job_id": job_id,
                    "status": "completed",
                    "attempts": receive_count,
                }
            except Exception as exc:
                error_reason = f"{type(exc).__name__}: {exc}"
                failed_at = utc_now_iso()
                is_terminal = receive_count >= self.max_receive_count
                job_record.update(
                    {
                        "status": "failed" if is_terminal else "queued",
                        "attempts": receive_count,
                        "error": error_reason,
                        "updated_at": failed_at,
                    }
                )
                self._put_s3_json(job_key, job_record)

                if is_terminal and self.sqs_dlq_url:
                    self._sqs.send_message(
                        QueueUrl=self.sqs_dlq_url,
                        MessageBody=json.dumps(
                            {
                                **body,
                                "attempts": receive_count,
                                "error": error_reason,
                                "failed_at": failed_at,
                            }
                        ),
                    )
                    self._sqs.delete_message(
                        QueueUrl=self.sqs_queue_url, ReceiptHandle=receipt_handle
                    )
                # When sqs_dlq_url is unset, leaving the message undeleted lets SQS
                # visibility timeout retry up to maxReceiveCount and redrive to DLQ.
                self.last_outcome = {
                    "job_id": job_id,
                    "status": "failed" if is_terminal else "requeued",
                    "attempts": receive_count,
                    "error": error_reason,
                }

        return True

    def run_once(self) -> bool:
        """Update heartbeat and process at most one queued batch job."""
        self.write_heartbeat()
        if self.backend_name == "aws":
            return self._run_once_aws()
        return self._run_once_local()

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Continuously poll for batch jobs until SIGTERM, SIGINT, or stop_event."""
        shutdown_event = stop_event or threading.Event()

        def _handle_signal(signum: int, _frame: Any) -> None:
            logger.info("Received signal %s; initiating graceful worker shutdown", signum)
            shutdown_event.set()

        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, _handle_signal)
            signal.signal(signal.SIGINT, _handle_signal)

        self.ensure_model_loaded()
        self.write_heartbeat()
        logger.info(
            "Batch worker started (backend=%s, model_version=%s)",
            self.backend_name,
            self.model_service.model_version,
        )

        try:
            while not shutdown_event.is_set():
                try:
                    processed = self.run_once()
                except Exception as exc:  # pragma: no cover - defensive loop guard
                    logger.exception("Unexpected error in worker poll iteration: %s", exc)
                    processed = False

                if not processed:
                    shutdown_event.wait(self.poll_interval_seconds)
        finally:
            try:
                self.heartbeat_file.unlink(missing_ok=True)
            except OSError:
                pass
            logger.info("Batch worker stopped cleanly")


def main() -> None:
    """CLI entrypoint for running the batch worker daemon."""
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    worker = BatchWorker()
    worker.run_forever()


if __name__ == "__main__":
    main()
