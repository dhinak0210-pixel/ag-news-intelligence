"""Prediction category and vocabulary OOV drift detection for AG News."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any

import joblib

from ml.config import (
    AG_NEWS_CLASSES,
    BALANCED_CLASS_DISTRIBUTION,
    DriftThresholds,
)
from ml.data.dataset import compute_category_distribution, preprocess_text


def _normalize_probabilities(
    dist: Mapping[str, float],
    classes: Sequence[str],
    epsilon: float = 0.0,
) -> dict[str, float]:
    """Normalize class scores into a proper probability distribution summing to 1.0."""
    raw = {cls_name: max(float(dist.get(cls_name, 0.0)), epsilon) for cls_name in classes}
    total = sum(raw.values())
    if total <= 0.0:
        raise ValueError("Distribution must have a positive total mass.")
    return {cls_name: raw[cls_name] / total for cls_name in classes}


def compute_psi(
    observed_distribution: Mapping[str, float],
    baseline_distribution: Mapping[str, float] = BALANCED_CLASS_DISTRIBUTION,
    epsilon: float = 1e-6,
) -> float:
    """Compute Population Stability Index (PSI) across the 4 AG News classes."""
    classes = list(AG_NEWS_CLASSES)
    p = _normalize_probabilities(observed_distribution, classes, epsilon=epsilon)
    q = _normalize_probabilities(baseline_distribution, classes, epsilon=epsilon)
    psi = sum((p[c] - q[c]) * math.log(p[c] / q[c]) for c in classes)
    return round(float(max(0.0, psi)), 6)


def compute_tvd(
    observed_distribution: Mapping[str, float],
    baseline_distribution: Mapping[str, float] = BALANCED_CLASS_DISTRIBUTION,
) -> float:
    """Compute Total Variation Distance (TVD) in [0, 1] across the 4 AG News classes."""
    classes = list(AG_NEWS_CLASSES)
    p = _normalize_probabilities(observed_distribution, classes, epsilon=0.0)
    q = _normalize_probabilities(baseline_distribution, classes, epsilon=0.0)
    tvd = 0.5 * sum(abs(p[c] - q[c]) for c in classes)
    return round(float(tvd), 6)


def compute_oov_ratio(
    texts: Sequence[str],
    vocabulary: Any,
) -> dict[str, float | int]:
    """Compute token-level OOV ratio of normalized texts against a vectorizer or vocab."""
    if hasattr(vocabulary, "vocabulary_") and hasattr(vocabulary, "build_tokenizer"):
        vocab_lookup = vocabulary.vocabulary_
        tokenizer = vocabulary.build_tokenizer()
    elif isinstance(vocabulary, Mapping):
        vocab_lookup = vocabulary
        tokenizer = str.split
    elif isinstance(vocabulary, (set, frozenset, list, tuple)):
        vocab_lookup = set(vocabulary)
        tokenizer = str.split
    else:
        raise TypeError(
            "vocabulary must be a fitted vectorizer, mapping, or collection of tokens."
        )

    total_tokens = 0
    oov_tokens = 0
    for text in texts:
        cleaned = preprocess_text(text)
        tokens = tokenizer(cleaned)
        total_tokens += len(tokens)
        for token in tokens:
            if token not in vocab_lookup:
                oov_tokens += 1

    oov_ratio = round(float(oov_tokens / total_tokens), 6) if total_tokens > 0 else 0.0
    return {
        "total_tokens": total_tokens,
        "oov_tokens": oov_tokens,
        "oov_ratio": oov_ratio,
    }


def _resolve_observed_counts(
    predictions: Sequence[str | int] | Mapping[str, int],
) -> dict[str, Any]:
    """Convert raw predictions or category count mapping into canonical counts/proportions."""
    if isinstance(predictions, Mapping):
        unknown = set(predictions.keys()) - set(AG_NEWS_CLASSES)
        if unknown:
            raise ValueError(f"Unknown AG News category keys: {sorted(unknown)}")
        counts = {cls_name: int(predictions.get(cls_name, 0)) for cls_name in AG_NEWS_CLASSES}
        if any(count < 0 for count in counts.values()):
            raise ValueError("Category counts cannot be negative.")
        total = sum(counts.values())
        if total <= 0:
            raise ValueError("Observed predictions total must be positive.")
        proportions = {
            cls_name: round(counts[cls_name] / total, 6) for cls_name in AG_NEWS_CLASSES
        }
        return {"total": total, "counts": counts, "proportions": proportions}

    if len(predictions) == 0:
        raise ValueError("Predictions sequence cannot be empty.")
    return compute_category_distribution(predictions)


def compute_drift_report(
    predictions: Sequence[str | int] | Mapping[str, int],
    *,
    texts: Sequence[str] | None = None,
    vocabulary: Any | None = None,
    vectorizer_path: Path | None = None,
    baseline_distribution: Mapping[str, float] | None = None,
    thresholds: DriftThresholds | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Compute prediction distribution (PSI/TVD) and OOV drift report with alert flag."""
    thr = thresholds or DriftThresholds()
    baseline_raw = baseline_distribution or BALANCED_CLASS_DISTRIBUTION
    baseline = {
        cls_name: round(val, 6)
        for cls_name, val in _normalize_probabilities(
            baseline_raw, AG_NEWS_CLASSES, epsilon=0.0
        ).items()
    }

    observed = _resolve_observed_counts(predictions)
    observed_dist = observed["proportions"]

    psi = compute_psi(observed_dist, baseline, epsilon=thr.epsilon)
    tvd = compute_tvd(observed_dist, baseline)

    resolved_vocab = vocabulary
    if resolved_vocab is None and vectorizer_path is not None:
        resolved_vocab = joblib.load(vectorizer_path)

    oov_details: dict[str, float | int] | None = None
    oov_ratio: float | None = None
    if texts is not None and resolved_vocab is not None:
        oov_details = compute_oov_ratio(texts, resolved_vocab)
        oov_ratio = float(oov_details["oov_ratio"])

    alerts: list[str] = []
    if psi >= thr.psi_threshold:
        alerts.append(
            f"Prediction PSI {psi:.6f} >= threshold {thr.psi_threshold:.6f}."
        )
    if tvd >= thr.tvd_threshold:
        alerts.append(
            f"Prediction TVD {tvd:.6f} >= threshold {thr.tvd_threshold:.6f}."
        )
    if oov_ratio is not None and oov_ratio >= thr.oov_ratio_threshold:
        alerts.append(
            f"Input OOV ratio {oov_ratio:.6f} >= threshold {thr.oov_ratio_threshold:.6f}."
        )

    report: dict[str, Any] = {
        "drift_detected": len(alerts) > 0,
        "alerts": alerts,
        "sample_count": observed["total"],
        "observed_counts": observed["counts"],
        "observed_distribution": observed_dist,
        "baseline_distribution": baseline,
        "psi": psi,
        "tvd": tvd,
        "oov_ratio": oov_ratio,
        "oov_details": oov_details,
        "thresholds": asdict(thr),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compute AG News prediction and OOV drift report."
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        required=True,
        help=(
            "JSON file containing either {'predictions': [...], 'texts': [...]} "
            "or {'counts': {'World': ..., ...}}."
        ),
    )
    parser.add_argument("--vectorizer-path", type=Path, default=None)
    parser.add_argument("--output-path", type=Path, default=None)
    parser.add_argument("--psi-threshold", type=float, default=0.20)
    parser.add_argument("--tvd-threshold", type=float, default=0.15)
    parser.add_argument("--oov-threshold", type=float, default=0.35)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for drift report generation."""
    args = _build_arg_parser().parse_args(argv)
    payload = json.loads(args.input_json.read_text(encoding="utf-8"))
    predictions = payload.get("predictions") or payload.get("counts")
    if predictions is None:
        raise ValueError("input-json must contain 'predictions' or 'counts'.")

    thresholds = DriftThresholds(
        psi_threshold=args.psi_threshold,
        tvd_threshold=args.tvd_threshold,
        oov_ratio_threshold=args.oov_threshold,
    )
    report = compute_drift_report(
        predictions=predictions,
        texts=payload.get("texts"),
        vectorizer_path=args.vectorizer_path,
        thresholds=thresholds,
        output_path=args.output_path,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
