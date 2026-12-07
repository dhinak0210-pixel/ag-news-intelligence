"""Reproducible AG News TF-IDF + LogisticRegression training with MLflow and S3."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from typing import Any

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import boto3
import joblib
import numpy as np

try:
    import mlflow
    import mlflow.sklearn
except ImportError:  # pragma: no cover - optional when running from minimal backend env
    mlflow = None  # type: ignore[assignment]
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from ml.config import (
    AG_NEWS_CLASSES,
    DEFAULT_CANDIDATE_DIR,
    DEFAULT_DATASET_DIR,
    DEFAULT_MLFLOW_ARTIFACTS_DIR,
    DEFAULT_MLFLOW_DB_PATH,
    DEFAULT_MLFLOW_EXPERIMENT_NAME,
    DEFAULT_MLFLOW_TRACKING_URI,
    DEFAULT_PRODUCTION_METRICS_PATH,
    EXPECTED_TEST_ROWS,
    EXPECTED_TRAIN_ROWS,
    LABEL_MAPPING,
    TrainingConfig,
)
from ml.data.dataset import prepare_ag_news_splits
from ml.evaluation.evaluate import evaluate_model

logger = logging.getLogger(__name__)

_LOCAL_FALLBACK_URI_RE = re.compile(r"^(file:|sqlite:)")
_CLASS_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify_class(name: str) -> str:
    """Convert class name like 'Sci/Tech' to a safe metric key suffix 'sci_tech'."""
    return _CLASS_SLUG_RE.sub("_", name.lower()).strip("_")


def _resolve_dtype(dtype_name: str) -> Any:
    """Map dtype string name to NumPy scalar type."""
    if dtype_name == "float32":
        return np.float32
    if dtype_name == "float64":
        return np.float64
    raise ValueError(f"Unsupported TF-IDF dtype '{dtype_name}'; use float32 or float64.")


def _assert_safe_output_dir(
    output_dir: Path,
    *,
    allow_production_write: bool = False,
) -> None:
    """Prevent training runs from silently overwriting production backend/models/."""
    if allow_production_write:
        return
    prod_dir = DEFAULT_PRODUCTION_METRICS_PATH.parent.resolve()
    if output_dir.resolve() == prod_dir:
        raise ValueError(
            "Refusing to write candidate training artifacts directly to production "
            f"directory '{prod_dir}'. "
            "Train to a candidate directory and promote via ml.registry.promote."
        )


def _require_mlflow() -> Any:
    """Return the imported mlflow module or raise an actionable error."""
    if mlflow is None:
        raise RuntimeError(
            "MLflow is not installed in this environment. "
            "Install ml/requirements.txt or run with --no-mlflow."
        )
    return mlflow


def _setup_mlflow_experiment(
    tracking_uri: str,
    experiment_name: str,
    artifact_dir: Path,
) -> str:
    """Point MLflow at tracking_uri and return the experiment ID."""
    mlflow_mod = _require_mlflow()
    mlflow_mod.set_tracking_uri(tracking_uri)
    existing = mlflow_mod.get_experiment_by_name(experiment_name)
    if existing is not None:
        mlflow_mod.set_experiment(experiment_name)
        return str(existing.experiment_id)

    artifact_dir.mkdir(parents=True, exist_ok=True)
    if _LOCAL_FALLBACK_URI_RE.match(tracking_uri):
        experiment_id = mlflow_mod.create_experiment(
            experiment_name,
            artifact_location=artifact_dir.resolve().as_uri(),
        )
    else:
        experiment_id = mlflow_mod.create_experiment(experiment_name)
    mlflow_mod.set_experiment(experiment_id=experiment_id)
    return str(experiment_id)


def configure_mlflow_tracking(
    tracking_uri: str | None = None,
    experiment_name: str = DEFAULT_MLFLOW_EXPERIMENT_NAME,
    fallback_db_path: Path = DEFAULT_MLFLOW_DB_PATH,
    fallback_artifacts_dir: Path = DEFAULT_MLFLOW_ARTIFACTS_DIR,
) -> tuple[str, bool]:
    """Configure MLflow tracking URI, gracefully falling back to local SQLite/file store."""
    env_uri = os.getenv("MLFLOW_TRACKING_URI", "").strip()
    requested_uri = (
        tracking_uri
        if tracking_uri is not None
        else (env_uri or DEFAULT_MLFLOW_TRACKING_URI)
    )

    try:
        _setup_mlflow_experiment(
            tracking_uri=requested_uri,
            experiment_name=experiment_name,
            artifact_dir=fallback_artifacts_dir,
        )
        return requested_uri, False
    except Exception as exc:
        fallback_db_path.parent.mkdir(parents=True, exist_ok=True)
        local_uri = f"sqlite:///{fallback_db_path.resolve().as_posix()}"
        if requested_uri != local_uri:
            logger.warning(
                "MLflow tracking URI '%s' unavailable (%s); falling back to local store '%s'.",
                requested_uri,
                exc,
                local_uri,
            )
            try:
                _setup_mlflow_experiment(
                    tracking_uri=local_uri,
                    experiment_name=experiment_name,
                    artifact_dir=fallback_artifacts_dir,
                )
                return local_uri, True
            except Exception as sqlite_exc:
                file_uri = fallback_artifacts_dir.resolve().as_uri()
                logger.warning(
                    "Local SQLite MLflow fallback failed (%s); using file store '%s'.",
                    sqlite_exc,
                    file_uri,
                )
                _setup_mlflow_experiment(
                    tracking_uri=file_uri,
                    experiment_name=experiment_name,
                    artifact_dir=fallback_artifacts_dir,
                )
                return file_uri, True
        raise


def upload_candidate_artifacts_to_s3(
    artifact_dir: Path,
    bucket: str,
    prefix: str,
    s3_client: Any | None = None,
) -> dict[str, str]:
    """Upload candidate model artifacts and evaluation reports to S3."""
    clean_bucket = bucket.strip()
    if not clean_bucket:
        raise ValueError("S3 bucket must be non-empty when uploading artifacts.")

    client = s3_client if s3_client is not None else boto3.client("s3")
    clean_prefix = prefix.strip("/")
    uploaded: dict[str, str] = {}

    for filename in ("vectorizer.joblib", "model.joblib", "metrics.json", "eval_report.json"):
        file_path = artifact_dir / filename
        if not file_path.is_file():
            continue
        key = f"{clean_prefix}/{filename}" if clean_prefix else filename
        client.upload_file(str(file_path), clean_bucket, key)
        uploaded[filename] = f"s3://{clean_bucket}/{key}"

    return uploaded


def train_candidate(
    config: TrainingConfig | None = None,
    *,
    output_dir: Path = DEFAULT_CANDIDATE_DIR,
    train_csv: Path | None = None,
    test_csv: Path | None = None,
    data_dir: Path = DEFAULT_DATASET_DIR,
    expected_train_rows: int | None = EXPECTED_TRAIN_ROWS,
    expected_test_rows: int | None = EXPECTED_TEST_ROWS,
    download_if_missing: bool = True,
    mlflow_tracking_uri: str | None = None,
    mlflow_experiment_name: str = DEFAULT_MLFLOW_EXPERIMENT_NAME,
    mlflow_artifacts_dir: Path | None = None,
    mlflow_fallback_db_path: Path | None = None,
    run_name: str | None = None,
    s3_bucket: str | None = None,
    s3_prefix: str | None = None,
    s3_client: Any | None = None,
    log_mlflow: bool = True,
    allow_production_write: bool = False,
    save_eval_report: bool = True,
) -> dict[str, Any]:
    """Train a candidate TF-IDF + LogisticRegression classifier and track artifacts."""
    cfg = config or TrainingConfig()
    _assert_safe_output_dir(
        output_dir, allow_production_write=allow_production_write
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    bundle = prepare_ag_news_splits(
        train_csv=train_csv,
        test_csv=test_csv,
        data_dir=data_dir,
        val_size=cfg.val_size,
        random_state=cfg.random_seed,
        expected_train_rows=expected_train_rows,
        expected_test_rows=expected_test_rows,
        download_if_missing=download_if_missing,
    )

    vectorizer = TfidfVectorizer(
        max_features=cfg.max_features,
        ngram_range=cfg.ngram_range,
        dtype=_resolve_dtype(cfg.dtype),
        sublinear_tf=cfg.sublinear_tf,
    )
    x_train = vectorizer.fit_transform(bundle.train_texts)

    classifier = LogisticRegression(
        max_iter=cfg.max_iter,
        C=cfg.c,
        random_state=cfg.random_seed,
    )
    classifier.fit(x_train, bundle.train_labels)

    vectorizer_path = output_dir / "vectorizer.joblib"
    model_path = output_dir / "model.joblib"
    metrics_path = output_dir / "metrics.json"
    eval_report_path = output_dir / "eval_report.json" if save_eval_report else None

    joblib.dump(vectorizer, vectorizer_path, compress=3)
    joblib.dump(classifier, model_path, compress=3)

    val_report = (
        evaluate_model(
            vectorizer=vectorizer,
            classifier=classifier,
            texts=bundle.val_texts,
            labels=bundle.val_labels,
            vectorizer_path=vectorizer_path,
            model_path=model_path,
            latency_sample_size=min(100, len(bundle.val_texts)),
            model_version=cfg.model_version,
        )
        if bundle.val_texts
        else None
    )
    test_report = evaluate_model(
        vectorizer=vectorizer,
        classifier=classifier,
        texts=bundle.test_texts,
        labels=bundle.test_labels,
        vectorizer_path=vectorizer_path,
        model_path=model_path,
        output_path=eval_report_path,
        latency_sample_size=min(200, len(bundle.test_texts)),
        model_version=cfg.model_version,
    )

    trained_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    metrics_payload: dict[str, Any] = {
        "model_version": cfg.model_version,
        "model_type": cfg.model_type,
        "dataset": cfg.dataset_name,
        "train_samples": len(bundle.train_texts),
        "val_samples": len(bundle.val_texts),
        "test_samples": len(bundle.test_texts),
        "classes": list(AG_NEWS_CLASSES),
        "label_mapping": {str(k): v for k, v in LABEL_MAPPING.items()},
        "metrics": {
            "accuracy": test_report["accuracy"],
            "macro_precision": test_report["macro_precision"],
            "macro_recall": test_report["macro_recall"],
            "macro_f1": test_report["macro_f1"],
            "per_class": test_report["per_class"],
            "confusion_matrix": test_report["confusion_matrix"],
        },
        "latency_p50_ms": test_report["latency_p50_ms"],
        "latency_p95_ms": test_report["latency_p95_ms"],
        "artifact_sizes_bytes": test_report["artifact_sizes_bytes"],
        "dataset_digests": bundle.digests,
        "baseline_distribution": bundle.baseline_distribution,
        "trained_at": trained_at,
    }
    if val_report is not None:
        metrics_payload["validation_metrics"] = {
            "accuracy": val_report["accuracy"],
            "macro_precision": val_report["macro_precision"],
            "macro_recall": val_report["macro_recall"],
            "macro_f1": val_report["macro_f1"],
        }
    metrics_path.write_text(json.dumps(metrics_payload, indent=2) + "\n", encoding="utf-8")

    mlflow_run_id: str | None = None
    active_tracking_uri: str | None = None
    used_fallback = False

    if log_mlflow:
        mlflow_mod = _require_mlflow()
        fallback_db = mlflow_fallback_db_path or (output_dir / "mlruns.db")
        fallback_artifacts = mlflow_artifacts_dir or (output_dir / "mlruns")
        active_tracking_uri, used_fallback = configure_mlflow_tracking(
            tracking_uri=mlflow_tracking_uri,
            experiment_name=mlflow_experiment_name,
            fallback_db_path=fallback_db,
            fallback_artifacts_dir=fallback_artifacts,
        )
        effective_run_name = run_name or f"ag-news-v{cfg.model_version}-seed{cfg.random_seed}"
        with mlflow_mod.start_run(run_name=effective_run_name) as run:
            mlflow_mod.log_params(
                {
                    "max_features": cfg.max_features,
                    "ngram_range": str(cfg.ngram_range),
                    "sublinear_tf": cfg.sublinear_tf,
                    "dtype": cfg.dtype,
                    "c": cfg.c,
                    "max_iter": cfg.max_iter,
                    "random_seed": cfg.random_seed,
                    "val_size": str(cfg.val_size),
                    "model_version": cfg.model_version,
                    "train_samples": len(bundle.train_texts),
                    "val_samples": len(bundle.val_texts),
                    "test_samples": len(bundle.test_texts),
                    "train_digest": bundle.digests["train"],
                    "val_digest": bundle.digests["val"],
                    "test_digest": bundle.digests["test"],
                }
            )
            mlflow_metrics: dict[str, float] = {
                "test_accuracy": float(test_report["accuracy"]),
                "test_macro_precision": float(test_report["macro_precision"]),
                "test_macro_recall": float(test_report["macro_recall"]),
                "test_macro_f1": float(test_report["macro_f1"]),
                "latency_p50_ms": float(test_report["latency_p50_ms"]),
                "latency_p95_ms": float(test_report["latency_p95_ms"]),
                "total_artifact_bytes": float(test_report["total_artifact_bytes"]),
            }
            if val_report is not None:
                mlflow_metrics.update(
                    {
                        "val_accuracy": float(val_report["accuracy"]),
                        "val_macro_precision": float(val_report["macro_precision"]),
                        "val_macro_recall": float(val_report["macro_recall"]),
                        "val_macro_f1": float(val_report["macro_f1"]),
                    }
                )
            for cls_name, cls_stats in test_report["per_class"].items():
                mlflow_metrics[f"test_f1_{_slugify_class(cls_name)}"] = float(
                    cls_stats["f1"]
                )
            mlflow_mod.log_metrics(mlflow_metrics)

            mlflow_mod.log_artifact(str(vectorizer_path), artifact_path="candidate")
            mlflow_mod.log_artifact(str(model_path), artifact_path="candidate")
            mlflow_mod.log_artifact(str(metrics_path), artifact_path="candidate")
            if eval_report_path is not None and eval_report_path.is_file():
                mlflow_mod.log_artifact(str(eval_report_path), artifact_path="candidate")

            pipeline = Pipeline(
                [("vectorizer", vectorizer), ("classifier", classifier)]
            )
            mlflow_mod.sklearn.log_model(
                pipeline,
                name="ag_news_pipeline",
                pip_requirements=[
                    "scikit-learn==1.9.1",
                    "joblib==1.6.0",
                    "numpy==2.4.6",
                ],
            )
            mlflow_run_id = str(run.info.run_id)

    resolved_bucket = (
        s3_bucket if s3_bucket is not None else os.getenv("MODEL_S3_BUCKET", "").strip()
    )
    s3_uris: dict[str, str] = {}
    if resolved_bucket:
        target_prefix = s3_prefix or f"candidates/{cfg.model_version}"
        s3_uris = upload_candidate_artifacts_to_s3(
            artifact_dir=output_dir,
            bucket=resolved_bucket,
            prefix=target_prefix,
            s3_client=s3_client,
        )

    return {
        "output_dir": str(output_dir),
        "metrics_path": str(metrics_path),
        "eval_report_path": str(eval_report_path) if eval_report_path is not None else None,
        "metrics": metrics_payload,
        "eval_report": test_report,
        "mlflow_run_id": mlflow_run_id,
        "mlflow_tracking_uri": active_tracking_uri,
        "mlflow_used_fallback": used_fallback,
        "s3_uris": s3_uris,
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Train candidate AG News TF-IDF + LogisticRegression model."
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_CANDIDATE_DIR)
    parser.add_argument("--train-csv", type=Path, default=None)
    parser.add_argument("--test-csv", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--expected-train-rows", type=int, default=EXPECTED_TRAIN_ROWS)
    parser.add_argument("--expected-test-rows", type=int, default=EXPECTED_TEST_ROWS)
    parser.add_argument("--val-size", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-features", type=int, default=15_000)
    parser.add_argument("--c", type=float, default=1.0)
    parser.add_argument("--max-iter", type=int, default=1000)
    parser.add_argument("--model-version", type=str, default="1.1.0")
    parser.add_argument("--mlflow-tracking-uri", type=str, default=None)
    parser.add_argument(
        "--mlflow-experiment", type=str, default=DEFAULT_MLFLOW_EXPERIMENT_NAME
    )
    parser.add_argument("--run-name", type=str, default=None)
    parser.add_argument("--s3-bucket", type=str, default=None)
    parser.add_argument("--s3-prefix", type=str, default=None)
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="Do not download CSVs if local files are missing.",
    )
    parser.add_argument(
        "--no-mlflow",
        action="store_true",
        help="Skip MLflow experiment tracking.",
    )
    parser.add_argument(
        "--allow-production-write",
        action="store_true",
        help="Allow writing directly to backend/models (normally done via ml.registry.promote).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for candidate model training."""
    args = _build_arg_parser().parse_args(argv)
    val_size: float | int = (
        int(args.val_size) if args.val_size >= 1.0 else float(args.val_size)
    )
    config = TrainingConfig(
        max_features=args.max_features,
        c=args.c,
        max_iter=args.max_iter,
        random_seed=args.seed,
        val_size=val_size,
        model_version=args.model_version,
    )
    result = train_candidate(
        config=config,
        output_dir=args.output_dir,
        train_csv=args.train_csv,
        test_csv=args.test_csv,
        data_dir=args.data_dir,
        expected_train_rows=args.expected_train_rows,
        expected_test_rows=args.expected_test_rows,
        download_if_missing=not args.no_download,
        mlflow_tracking_uri=args.mlflow_tracking_uri,
        mlflow_experiment_name=args.mlflow_experiment,
        run_name=args.run_name,
        s3_bucket=args.s3_bucket,
        s3_prefix=args.s3_prefix,
        log_mlflow=not args.no_mlflow,
        allow_production_write=args.allow_production_write,
    )
    print(
        json.dumps(
            {
                "output_dir": result["output_dir"],
                "mlflow_run_id": result["mlflow_run_id"],
                "mlflow_tracking_uri": result["mlflow_tracking_uri"],
                "eval_report": result["eval_report"],
                "s3_uris": result["s3_uris"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
