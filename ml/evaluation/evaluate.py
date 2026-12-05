"""Evaluate candidate TF-IDF + classifier artifacts on the fixed holdout split."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import time
from typing import Any

import joblib
import numpy as np
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    precision_score,
    recall_score,
)

from ml.config import (
    AG_NEWS_CLASSES,
    DEFAULT_CANDIDATE_DIR,
    DEFAULT_EVAL_REPORT_PATH,
    LABEL_MAPPING,
)
from ml.data.dataset import load_ag_news_csv, preprocess_text

LABEL_IDS: tuple[int, ...] = tuple(LABEL_MAPPING.keys())


def _serialized_size_bytes(obj: Any) -> int:
    """Measure compressed joblib serialization size in bytes when file path is absent."""
    buffer = io.BytesIO()
    joblib.dump(obj, buffer, compress=3)
    return int(buffer.tell())


def measure_artifact_bytes(
    vectorizer: Any,
    classifier: Any,
    vectorizer_path: Path | None = None,
    model_path: Path | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, int]:
    """Return byte sizes of vectorizer.joblib, model.joblib, and their sum."""
    resolved_vec = vectorizer_path or (
        artifact_dir / "vectorizer.joblib" if artifact_dir is not None else None
    )
    resolved_model = model_path or (
        artifact_dir / "model.joblib" if artifact_dir is not None else None
    )

    vec_bytes = (
        int(resolved_vec.stat().st_size)
        if resolved_vec is not None and resolved_vec.is_file()
        else _serialized_size_bytes(vectorizer)
    )
    model_bytes = (
        int(resolved_model.stat().st_size)
        if resolved_model is not None and resolved_model.is_file()
        else _serialized_size_bytes(classifier)
    )
    return {
        "vectorizer.joblib": vec_bytes,
        "model.joblib": model_bytes,
        "total_bytes": vec_bytes + model_bytes,
    }


def measure_inference_latency_ms(
    vectorizer: Any,
    classifier: Any,
    texts: Sequence[str],
    max_samples: int = 200,
) -> tuple[float, float, int]:
    """Measure single-sample transform + predict_proba p50/p95 latency in milliseconds."""
    if not texts:
        return 0.0, 0.0, 0

    sample_texts = list(texts[: max(1, max_samples)])
    # Warm up once to avoid one-time setup skewing p95 latency.
    warmup_vec = vectorizer.transform([sample_texts[0]])
    if hasattr(classifier, "predict_proba"):
        classifier.predict_proba(warmup_vec)
    else:
        classifier.predict(warmup_vec)

    latencies_ms: list[float] = []
    use_proba = hasattr(classifier, "predict_proba")
    for text in sample_texts:
        start = time.perf_counter()
        features = vectorizer.transform([text])
        if use_proba:
            classifier.predict_proba(features)
        else:
            classifier.predict(features)
        latencies_ms.append((time.perf_counter() - start) * 1000.0)

    arr = np.asarray(latencies_ms, dtype=np.float64)
    p50 = round(float(np.percentile(arr, 50)), 4)
    p95 = round(float(np.percentile(arr, 95)), 4)
    return p50, p95, len(sample_texts)


def evaluate_model(
    vectorizer: Any,
    classifier: Any,
    texts: Sequence[str],
    labels: Sequence[int] | np.ndarray,
    *,
    preprocess_inputs: bool = False,
    vectorizer_path: Path | None = None,
    model_path: Path | None = None,
    artifact_dir: Path | None = None,
    output_path: Path | None = None,
    latency_sample_size: int = 200,
    model_version: str | None = None,
) -> dict[str, Any]:
    """Evaluate vectorizer + classifier on holdout samples and optionally write eval_report.json."""
    y_true = np.asarray(labels, dtype=np.int64)
    if len(texts) == 0:
        raise ValueError("Evaluation dataset must contain at least one sample.")
    if len(texts) != len(y_true):
        raise ValueError(
            f"Length mismatch: {len(texts)} texts vs {len(y_true)} labels."
        )

    prepared_texts = (
        [preprocess_text(item) for item in texts] if preprocess_inputs else list(texts)
    )
    features = vectorizer.transform(prepared_texts)
    y_pred = np.asarray(classifier.predict(features), dtype=np.int64)

    accuracy = round(float(accuracy_score(y_true, y_pred)), 6)
    macro_precision = round(
        float(
            precision_score(
                y_true, y_pred, labels=list(LABEL_IDS), average="macro", zero_division=0
            )
        ),
        6,
    )
    macro_recall = round(
        float(
            recall_score(
                y_true, y_pred, labels=list(LABEL_IDS), average="macro", zero_division=0
            )
        ),
        6,
    )
    macro_f1 = round(
        float(
            f1_score(
                y_true, y_pred, labels=list(LABEL_IDS), average="macro", zero_division=0
            )
        ),
        6,
    )

    precisions, recalls, f1s, supports = precision_recall_fscore_support(
        y_true, y_pred, labels=list(LABEL_IDS), zero_division=0
    )
    per_class: dict[str, dict[str, float | int]] = {}
    for idx, class_name in enumerate(AG_NEWS_CLASSES):
        per_class[class_name] = {
            "precision": round(float(precisions[idx]), 6),
            "recall": round(float(recalls[idx]), 6),
            "f1": round(float(f1s[idx]), 6),
            "support": int(supports[idx]),
        }

    cm = confusion_matrix(y_true, y_pred, labels=list(LABEL_IDS)).tolist()
    latency_p50_ms, latency_p95_ms, latency_samples = measure_inference_latency_ms(
        vectorizer, classifier, prepared_texts, max_samples=latency_sample_size
    )
    artifact_sizes = measure_artifact_bytes(
        vectorizer,
        classifier,
        vectorizer_path=vectorizer_path,
        model_path=model_path,
        artifact_dir=artifact_dir,
    )

    report: dict[str, Any] = {
        "model_version": model_version,
        "classes": list(AG_NEWS_CLASSES),
        "eval_samples": int(len(y_true)),
        "accuracy": accuracy,
        "macro_precision": macro_precision,
        "macro_recall": macro_recall,
        "macro_f1": macro_f1,
        "per_class": per_class,
        "confusion_matrix": cm,
        "latency_p50_ms": latency_p50_ms,
        "latency_p95_ms": latency_p95_ms,
        "latency_sample_count": latency_samples,
        "total_artifact_bytes": artifact_sizes["total_bytes"],
        "artifact_sizes_bytes": artifact_sizes,
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


def evaluate_artifact_dir(
    artifact_dir: Path,
    test_csv: Path,
    output_path: Path | None = None,
    expected_rows: int | None = None,
    latency_sample_size: int = 200,
) -> dict[str, Any]:
    """Load vectorizer.joblib + model.joblib from artifact_dir and evaluate on test_csv."""
    vec_path = artifact_dir / "vectorizer.joblib"
    model_path = artifact_dir / "model.joblib"
    metrics_path = artifact_dir / "metrics.json"
    if not vec_path.is_file() or not model_path.is_file():
        raise FileNotFoundError(
            f"Expected vectorizer.joblib and model.joblib in '{artifact_dir}'."
        )

    vectorizer = joblib.load(vec_path)
    classifier = joblib.load(model_path)
    model_version: str | None = None
    if metrics_path.is_file():
        metadata = json.loads(metrics_path.read_text(encoding="utf-8"))
        model_version = metadata.get("model_version")

    texts, labels = load_ag_news_csv(test_csv, expected_rows=expected_rows)
    return evaluate_model(
        vectorizer=vectorizer,
        classifier=classifier,
        texts=texts,
        labels=labels,
        preprocess_inputs=False,
        vectorizer_path=vec_path,
        model_path=model_path,
        output_path=output_path,
        latency_sample_size=latency_sample_size,
        model_version=model_version,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate a candidate AG News TF-IDF + LogisticRegression model."
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=DEFAULT_CANDIDATE_DIR,
        help="Directory containing vectorizer.joblib and model.joblib.",
    )
    parser.add_argument(
        "--test-csv",
        type=Path,
        required=True,
        help="Path to the held-out AG News test CSV.",
    )
    parser.add_argument(
        "--output-path",
        type=Path,
        default=DEFAULT_EVAL_REPORT_PATH,
        help="Destination path for eval_report.json.",
    )
    parser.add_argument(
        "--expected-rows",
        type=int,
        default=None,
        help="Optional exact row count validation for test CSV.",
    )
    parser.add_argument(
        "--latency-sample-size",
        type=int,
        default=200,
        help="Maximum samples used for p50/p95 single-headline latency measurement.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for holdout model evaluation."""
    args = _build_arg_parser().parse_args(argv)
    report = evaluate_artifact_dir(
        artifact_dir=args.artifact_dir,
        test_csv=args.test_csv,
        output_path=args.output_path,
        expected_rows=args.expected_rows,
        latency_sample_size=args.latency_sample_size,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
