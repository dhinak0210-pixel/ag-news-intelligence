"""Candidate-vs-production promotion gate for AG News classifier releases."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from typing import Any

import boto3

from ml.config import (
    DEFAULT_CANDIDATE_DIR,
    DEFAULT_PRODUCTION_METRICS_PATH,
    DEFAULT_REGISTRY_MANIFEST_PATH,
    PromotionThresholds,
)
from ml.data.dataset import compute_file_sha256


def _parse_s3_uri(s3_uri: str) -> tuple[str, str]:
    """Parse s3://bucket/key into (bucket, key)."""
    if not s3_uri.startswith("s3://"):
        raise ValueError(f"Expected s3:// URI, got '{s3_uri}'.")
    remainder = s3_uri[5:]
    bucket, _, key = remainder.partition("/")
    if not bucket:
        raise ValueError(f"Missing bucket in S3 URI '{s3_uri}'.")
    return bucket, key.strip("/")


def _get_s3_client(s3_client: Any | None = None) -> Any:
    return s3_client if s3_client is not None else boto3.client("s3")


def extract_gate_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize metrics from either eval_report.json or backend metrics.json."""
    nested = payload.get("metrics", {}) if isinstance(payload.get("metrics"), dict) else {}
    accuracy = payload.get("accuracy", nested.get("accuracy"))
    macro_f1 = payload.get("macro_f1", nested.get("macro_f1"))
    macro_precision = payload.get("macro_precision", nested.get("macro_precision"))
    macro_recall = payload.get("macro_recall", nested.get("macro_recall"))

    latency_section = (
        payload.get("latency", {}) if isinstance(payload.get("latency"), dict) else {}
    )
    latency_p95_ms = payload.get("latency_p95_ms", latency_section.get("p95_ms"))

    sizes = (
        payload.get("artifact_sizes_bytes", {})
        if isinstance(payload.get("artifact_sizes_bytes"), dict)
        else {}
    )
    total_artifact_bytes = payload.get("total_artifact_bytes", sizes.get("total_bytes"))

    if accuracy is None or macro_f1 is None:
        raise ValueError("Metrics payload must contain both 'accuracy' and 'macro_f1'.")

    return {
        "model_version": payload.get("model_version"),
        "accuracy": float(accuracy),
        "macro_f1": float(macro_f1),
        "macro_precision": float(macro_precision) if macro_precision is not None else None,
        "macro_recall": float(macro_recall) if macro_recall is not None else None,
        "latency_p95_ms": float(latency_p95_ms) if latency_p95_ms is not None else None,
        "total_artifact_bytes": (
            int(total_artifact_bytes) if total_artifact_bytes is not None else None
        ),
    }


def load_candidate_summary(candidate_dir: Path) -> dict[str, Any]:
    """Load candidate metrics and artifact metadata from candidate_dir."""
    vec_path = candidate_dir / "vectorizer.joblib"
    model_path = candidate_dir / "model.joblib"
    if not vec_path.is_file() or not model_path.is_file():
        raise FileNotFoundError(
            f"Candidate artifacts missing in '{candidate_dir}' "
            "(expected vectorizer.joblib and model.joblib)."
        )

    eval_report_path = candidate_dir / "eval_report.json"
    metrics_path = candidate_dir / "metrics.json"

    merged: dict[str, Any] = {}
    if metrics_path.is_file():
        merged.update(json.loads(metrics_path.read_text(encoding="utf-8")))
    if eval_report_path.is_file():
        eval_payload = json.loads(eval_report_path.read_text(encoding="utf-8"))
        # Prefer eval_report values for evaluation-specific metrics while preserving model_version.
        if merged.get("model_version") and not eval_payload.get("model_version"):
            eval_payload["model_version"] = merged["model_version"]
        merged.update(eval_payload)

    if not merged:
        raise FileNotFoundError(
            f"No eval_report.json or metrics.json found in '{candidate_dir}'."
        )

    summary = extract_gate_metrics(merged)
    actual_total_bytes = int(vec_path.stat().st_size + model_path.stat().st_size)
    if summary["total_artifact_bytes"] is None:
        summary["total_artifact_bytes"] = actual_total_bytes
    summary["artifact_sha256"] = {
        "vectorizer.joblib": compute_file_sha256(vec_path),
        "model.joblib": compute_file_sha256(model_path),
    }
    return summary


def load_production_baseline(
    production_metrics_source: str | Path | None,
    *,
    s3_client: Any | None = None,
    require_baseline: bool = False,
) -> dict[str, Any] | None:
    """Load existing production metrics.json from local disk or S3."""
    if production_metrics_source is None:
        if require_baseline:
            raise FileNotFoundError("Production baseline source was not provided.")
        return None

    source_str = str(production_metrics_source)
    if source_str.startswith("s3://"):
        bucket, key = _parse_s3_uri(source_str)
        if not key:
            key = "metrics.json"
        client = _get_s3_client(s3_client)
        try:
            response = client.get_object(Bucket=bucket, Key=key)
            raw_bytes = response["Body"].read()
            payload = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            if require_baseline:
                raise FileNotFoundError(
                    f"Failed to load production baseline from '{source_str}': {exc}"
                ) from exc
            return None
        baseline = extract_gate_metrics(payload)
        baseline["source"] = source_str
        return baseline

    path = Path(production_metrics_source)
    if not path.is_file():
        if require_baseline:
            raise FileNotFoundError(f"Production metrics.json not found at '{path}'.")
        return None

    payload = json.loads(path.read_text(encoding="utf-8"))
    baseline = extract_gate_metrics(payload)
    baseline["source"] = str(path)
    return baseline


def evaluate_promotion_gate(
    candidate: dict[str, Any],
    production_baseline: dict[str, Any] | None,
    thresholds: PromotionThresholds | None = None,
) -> dict[str, Any]:
    """Compare candidate metrics against absolute thresholds and production baseline."""
    gate = thresholds or PromotionThresholds()
    checks: dict[str, dict[str, Any]] = {}
    reasons: list[str] = []

    acc = float(candidate["accuracy"])
    acc_ok = acc >= gate.min_accuracy
    checks["min_accuracy"] = {
        "actual": acc,
        "threshold": gate.min_accuracy,
        "passed": acc_ok,
    }
    if not acc_ok:
        reasons.append(
            f"Candidate accuracy {acc:.6f} is below min_accuracy {gate.min_accuracy:.6f}."
        )

    macro_f1 = float(candidate["macro_f1"])
    f1_ok = macro_f1 >= gate.min_macro_f1
    checks["min_macro_f1"] = {
        "actual": macro_f1,
        "threshold": gate.min_macro_f1,
        "passed": f1_ok,
    }
    if not f1_ok:
        reasons.append(
            f"Candidate macro_f1 {macro_f1:.6f} is below min_macro_f1 {gate.min_macro_f1:.6f}."
        )

    p95 = candidate.get("latency_p95_ms")
    p95_ok = p95 is not None and float(p95) <= gate.max_p95_latency_ms
    checks["max_p95_latency_ms"] = {
        "actual": float(p95) if p95 is not None else None,
        "threshold": gate.max_p95_latency_ms,
        "passed": p95_ok,
    }
    if p95 is None:
        reasons.append("Candidate latency_p95_ms is missing from evaluation metrics.")
    elif not p95_ok:
        reasons.append(
            f"Candidate latency_p95_ms {float(p95):.4f}ms exceeds "
            f"max_p95_latency_ms {gate.max_p95_latency_ms:.4f}ms."
        )

    total_bytes = candidate.get("total_artifact_bytes")
    bytes_ok = (
        total_bytes is not None
        and 0 < int(total_bytes) <= gate.max_artifact_bytes
    )
    checks["max_artifact_bytes"] = {
        "actual": int(total_bytes) if total_bytes is not None else None,
        "threshold": gate.max_artifact_bytes,
        "passed": bytes_ok,
    }
    if total_bytes is None or int(total_bytes) <= 0:
        reasons.append("Candidate total_artifact_bytes is missing or non-positive.")
    elif not bytes_ok:
        reasons.append(
            f"Candidate artifact size {int(total_bytes)} bytes exceeds "
            f"max_artifact_bytes {gate.max_artifact_bytes}."
        )

    if production_baseline is not None:
        prod_acc = float(production_baseline["accuracy"])
        min_allowed_acc = prod_acc - gate.max_regression_delta
        no_acc_regression = acc >= min_allowed_acc
        checks["production_accuracy_regression"] = {
            "candidate": acc,
            "production": prod_acc,
            "min_allowed": min_allowed_acc,
            "passed": no_acc_regression,
        }
        if not no_acc_regression:
            reasons.append(
                f"Candidate accuracy {acc:.6f} regressed below production {prod_acc:.6f}."
            )

        prod_f1 = float(production_baseline["macro_f1"])
        min_allowed_f1 = prod_f1 - gate.max_regression_delta
        no_f1_regression = macro_f1 >= min_allowed_f1
        checks["production_macro_f1_regression"] = {
            "candidate": macro_f1,
            "production": prod_f1,
            "min_allowed": min_allowed_f1,
            "passed": no_f1_regression,
        }
        if not no_f1_regression:
            reasons.append(
                f"Candidate macro_f1 {macro_f1:.6f} regressed below production {prod_f1:.6f}."
            )

    approved = len(reasons) == 0
    return {
        "approved": approved,
        "status": "approved" if approved else "rejected",
        "reasons": reasons,
        "checks": checks,
        "candidate": candidate,
        "production_baseline": production_baseline,
        "thresholds": asdict(gate),
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _copy_promoted_artifacts(
    candidate_dir: Path,
    manifest_path: Path,
    targets: Sequence[str | Path],
    s3_client: Any | None = None,
) -> list[str]:
    """Copy approved artifacts to local target directory and/or S3 prefix."""
    artifact_files = ["vectorizer.joblib", "model.joblib"]
    for optional_name in ("metrics.json", "eval_report.json"):
        if (candidate_dir / optional_name).is_file():
            artifact_files.append(optional_name)

    promoted_locations: list[str] = []
    client: Any | None = None

    for target in targets:
        target_str = str(target).strip()
        if not target_str:
            continue

        if target_str.startswith("s3://"):
            bucket, prefix = _parse_s3_uri(target_str)
            client = _get_s3_client(client or s3_client)
            for filename in artifact_files:
                src = candidate_dir / filename
                key = f"{prefix}/{filename}" if prefix else filename
                client.upload_file(str(src), bucket, key)
            manifest_key = (
                f"{prefix}/{manifest_path.name}" if prefix else manifest_path.name
            )
            client.upload_file(str(manifest_path), bucket, manifest_key)
            promoted_locations.append(
                f"s3://{bucket}/{prefix}/" if prefix else f"s3://{bucket}/"
            )
        else:
            dest_dir = Path(target_str)
            dest_dir.mkdir(parents=True, exist_ok=True)
            for filename in artifact_files:
                shutil.copy2(candidate_dir / filename, dest_dir / filename)
            promoted_locations.append(str(dest_dir))

    return promoted_locations


def promote_candidate(
    candidate_dir: Path = DEFAULT_CANDIDATE_DIR,
    production_metrics_source: str | Path | None = DEFAULT_PRODUCTION_METRICS_PATH,
    manifest_path: Path = DEFAULT_REGISTRY_MANIFEST_PATH,
    thresholds: PromotionThresholds | None = None,
    promote_to: str | Path | Sequence[str | Path] | None = None,
    s3_client: Any | None = None,
    require_production_baseline: bool = False,
) -> dict[str, Any]:
    """Run promotion gate and, if approved, write manifest and copy artifacts."""
    candidate = load_candidate_summary(candidate_dir)
    baseline = load_production_baseline(
        production_metrics_source,
        s3_client=s3_client,
        require_baseline=require_production_baseline,
    )
    decision = evaluate_promotion_gate(candidate, baseline, thresholds=thresholds)
    decision["candidate_dir"] = str(candidate_dir)
    decision["promoted_targets"] = []
    decision["manifest_path"] = None

    if not decision["approved"]:
        return decision

    if promote_to is None:
        targets: list[str | Path] = []
    elif isinstance(promote_to, (str, Path)):
        targets = [promote_to]
    else:
        targets = list(promote_to)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    # Write initial manifest before optional S3 upload so manifest itself can be uploaded.
    manifest_payload = dict(decision)
    manifest_payload["manifest_path"] = str(manifest_path)
    manifest_path.write_text(
        json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
    )

    if targets:
        promoted_targets = _copy_promoted_artifacts(
            candidate_dir=candidate_dir,
            manifest_path=manifest_path,
            targets=targets,
            s3_client=s3_client,
        )
        manifest_payload["promoted_targets"] = promoted_targets
        manifest_path.write_text(
            json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
        )

    return manifest_payload


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate candidate AG News model against quality and production gates."
    )
    parser.add_argument("--candidate-dir", type=Path, default=DEFAULT_CANDIDATE_DIR)
    parser.add_argument(
        "--production-metrics",
        type=str,
        default=str(DEFAULT_PRODUCTION_METRICS_PATH),
        help="Local path or s3:// URI to production metrics.json.",
    )
    parser.add_argument(
        "--manifest-path", type=Path, default=DEFAULT_REGISTRY_MANIFEST_PATH
    )
    parser.add_argument(
        "--promote-to",
        nargs="*",
        default=None,
        help="Optional local directory path(s) and/or s3://bucket/prefix targets.",
    )
    parser.add_argument("--min-accuracy", type=float, default=0.90)
    parser.add_argument("--min-macro-f1", type=float, default=0.90)
    parser.add_argument("--max-p95-latency-ms", type=float, default=50.0)
    parser.add_argument("--max-artifact-bytes", type=int, default=5_000_000)
    parser.add_argument("--max-regression-delta", type=float, default=0.0)
    parser.add_argument("--require-production-baseline", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for candidate promotion gate."""
    args = _build_arg_parser().parse_args(argv)
    thresholds = PromotionThresholds(
        min_accuracy=args.min_accuracy,
        min_macro_f1=args.min_macro_f1,
        max_p95_latency_ms=args.max_p95_latency_ms,
        max_artifact_bytes=args.max_artifact_bytes,
        max_regression_delta=args.max_regression_delta,
    )
    result = promote_candidate(
        candidate_dir=args.candidate_dir,
        production_metrics_source=args.production_metrics,
        manifest_path=args.manifest_path,
        thresholds=thresholds,
        promote_to=args.promote_to,
        require_production_baseline=args.require_production_baseline,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["approved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
