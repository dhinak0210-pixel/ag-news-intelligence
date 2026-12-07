"""Fast offline unit tests for dataset splits, evaluation, training, promotion, and drift."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import sys
from typing import Any

import joblib
import mlflow
import numpy as np
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.model_service import ModelService
from backend.app.model_service import preprocess_text as backend_preprocess_text
from ml.config import (
    AG_NEWS_CLASSES,
    DEFAULT_RANDOM_SEED,
    DriftThresholds,
    PromotionThresholds,
    TrainingConfig,
)
from ml.data.dataset import (
    compute_category_distribution,
    download_datasets_from_s3,
    prepare_ag_news_splits,
    preprocess_text,
    upload_datasets_to_s3,
)
from ml.evaluation.evaluate import evaluate_artifact_dir, evaluate_model
from ml.evaluation.evaluate import main as evaluate_main
from ml.monitoring.drift import compute_drift_report
from ml.monitoring.drift import main as drift_main
from ml.registry.promote import main as promote_main
from ml.registry.promote import promote_candidate
from ml.training.train import main as train_main
from ml.training.train import train_candidate

SYNTHETIC_TEMPLATES: dict[int, list[str]] = {
    1: [
        "United Nations diplomats meet in Geneva for international peace summit",
        "Prime minister signs regional security treaty after parliament vote",
        "European foreign ministers discuss humanitarian aid and border talks",
        "Global climate envoy urges nations to ratify emissions accord",
    ],
    2: [
        "Manchester striker scores winning penalty goal in championship final",
        "Olympic sprinter breaks world record at stadium athletics meet",
        "Basketball playoffs reach overtime after dramatic buzzer shot",
        "Tennis champion lifts grand slam trophy after straight sets win",
    ],
    3: [
        "Federal Reserve holds interest rates steady amid Wall Street rally",
        "Quarterly earnings beat analyst forecast as retail revenue climbs",
        "Central bank warns of inflation pressure on corporate bond markets",
        "Energy conglomerate announces multibillion dollar merger deal",
    ],
    4: [
        "NASA rover discovers mineral evidence on Mars crater floor",
        "Semiconductor lab unveils quantum processor chip with lower power",
        "Open source software release patches critical encryption bug",
        "Astronomers capture exoplanet spectrum using orbital space telescope",
    ],
}


class FakeS3Client:
    """In-memory boto3 S3 mock supporting upload_file, download_file, and get_object."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def upload_file(self, filename: str, bucket: str, key: str) -> None:
        self.objects[(bucket, key)] = Path(filename).read_bytes()

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        if (bucket, key) not in self.objects:
            raise FileNotFoundError(f"Mock S3 key missing: s3://{bucket}/{key}")
        Path(filename).write_bytes(self.objects[(bucket, key)])

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if (Bucket, Key) not in self.objects:
            raise KeyError(f"Mock S3 key missing: s3://{Bucket}/{Key}")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


def _write_synthetic_ag_news_csvs(
    base_dir: Path,
    *,
    train_per_class: int = 20,
    test_per_class: int = 8,
) -> tuple[Path, Path]:
    """Create deterministic synthetic train.csv and test.csv without network calls."""
    base_dir.mkdir(parents=True, exist_ok=True)
    train_csv = base_dir / "train.csv"
    test_csv = base_dir / "test.csv"

    def _write_split(path: Path, per_class: int, prefix: str) -> None:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            for label in (1, 2, 3, 4):
                templates = SYNTHETIC_TEMPLATES[label]
                for idx in range(per_class):
                    base_text = templates[idx % len(templates)]
                    title = f"{prefix} Headline {label}-{idx}"
                    desc = f"{base_text} detail token{idx % 5} #39; <b>update</b>"
                    writer.writerow([label, title, desc])

    _write_split(train_csv, train_per_class, "Train")
    _write_split(test_csv, test_per_class, "Holdout")
    return train_csv, test_csv


def test_config_defaults() -> None:
    """Verify canonical class tuple, seed, and promotion threshold defaults."""
    assert AG_NEWS_CLASSES == ("World", "Sports", "Business", "Sci/Tech")
    assert DEFAULT_RANDOM_SEED == 42
    thresholds = PromotionThresholds()
    assert thresholds.min_accuracy == 0.90
    assert thresholds.min_macro_f1 == 0.90
    assert thresholds.max_p95_latency_ms == 50.0
    assert thresholds.max_artifact_bytes == 5_000_000


@pytest.mark.parametrize(
    "raw_text",
    [
        "Wall Street#39;s rally\\continues <b>today</b> https://example.com/a",
        "NASA &amp; ESA launch Mars_rover #36;1B mission at www.space.org!",
        "   Multiple   spaces\tand\\newlines   in   headline   ",
        "",
    ],
)
def test_preprocessing_parity_with_backend(raw_text: str) -> None:
    """ml.data.dataset.preprocess_text matches backend.app.model_service identically."""
    assert preprocess_text(raw_text) == backend_preprocess_text(raw_text)


def test_stratified_splits_digest_and_s3_sync(tmp_path: Path) -> None:
    """Dataset loader yields deterministic stratified splits, digests, and S3 sync."""
    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "raw", train_per_class=20, test_per_class=8
    )

    bundle_a = prepare_ag_news_splits(
        train_csv=train_csv,
        test_csv=test_csv,
        val_size=0.2,
        random_state=42,
        expected_train_rows=80,
        expected_test_rows=32,
        download_if_missing=False,
    )
    bundle_b = prepare_ag_news_splits(
        train_csv=train_csv,
        test_csv=test_csv,
        val_size=0.2,
        random_state=42,
        expected_train_rows=80,
        expected_test_rows=32,
        download_if_missing=False,
    )

    assert len(bundle_a.train_texts) == 64
    assert len(bundle_a.val_texts) == 16
    assert len(bundle_a.test_texts) == 32
    assert bundle_a.digests == bundle_b.digests
    assert bundle_a.train_texts == bundle_b.train_texts
    assert bundle_a.baseline_distribution == {cls_name: 0.25 for cls_name in AG_NEWS_CLASSES}

    val_dist = compute_category_distribution(bundle_a.val_labels)
    assert val_dist["counts"] == {cls_name: 4 for cls_name in AG_NEWS_CLASSES}

    s3 = FakeS3Client()
    uploaded = upload_datasets_to_s3(
        train_csv, test_csv, bucket="ag-news-test-bucket", s3_client=s3
    )
    assert uploaded == {
        "train": "s3://ag-news-test-bucket/datasets/train.csv",
        "test": "s3://ag-news-test-bucket/datasets/test.csv",
    }

    dl_train, dl_test = download_datasets_from_s3(
        bucket="ag-news-test-bucket",
        destination_dir=tmp_path / "downloaded",
        s3_client=s3,
    )
    assert dl_train.read_bytes() == train_csv.read_bytes()
    assert dl_test.read_bytes() == test_csv.read_bytes()


def test_evaluate_model_writes_complete_eval_report(tmp_path: Path) -> None:
    """evaluate_model computes metrics, per_class, confusion matrix, latency, and bytes."""
    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "data", train_per_class=16, test_per_class=6
    )
    bundle = prepare_ag_news_splits(
        train_csv=train_csv,
        test_csv=test_csv,
        val_size=0.25,
        random_state=42,
        expected_train_rows=64,
        expected_test_rows=24,
        download_if_missing=False,
    )

    vectorizer = TfidfVectorizer(max_features=500, ngram_range=(1, 2), dtype=np.float32)
    x_train = vectorizer.fit_transform(bundle.train_texts)
    clf = LogisticRegression(max_iter=300, random_state=42)
    clf.fit(x_train, bundle.train_labels)

    artifact_dir = tmp_path / "model"
    artifact_dir.mkdir()
    vec_path = artifact_dir / "vectorizer.joblib"
    model_path = artifact_dir / "model.joblib"
    joblib.dump(vectorizer, vec_path, compress=3)
    joblib.dump(clf, model_path, compress=3)

    report_path = artifact_dir / "eval_report.json"
    report = evaluate_model(
        vectorizer=vectorizer,
        classifier=clf,
        texts=bundle.test_texts,
        labels=bundle.test_labels,
        vectorizer_path=vec_path,
        model_path=model_path,
        output_path=report_path,
        model_version="1.1.0-test",
    )

    assert report_path.is_file()
    disk_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert disk_report == report
    assert report["accuracy"] >= 0.90
    assert report["macro_f1"] >= 0.90
    assert 0.0 <= report["macro_precision"] <= 1.0
    assert 0.0 <= report["macro_recall"] <= 1.0
    assert set(report["per_class"].keys()) == set(AG_NEWS_CLASSES)
    assert len(report["confusion_matrix"]) == 4
    assert sum(sum(row) for row in report["confusion_matrix"]) == 24
    assert report["latency_p50_ms"] >= 0.0
    assert report["latency_p95_ms"] >= report["latency_p50_ms"]
    assert report["total_artifact_bytes"] == vec_path.stat().st_size + model_path.stat().st_size

    reloaded_report = evaluate_artifact_dir(
        artifact_dir=artifact_dir,
        test_csv=test_csv,
        expected_rows=24,
    )
    assert reloaded_report["accuracy"] == pytest.approx(report["accuracy"])


def test_train_candidate_mlflow_s3_and_backend_compatibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """train_candidate logs MLflow run, uploads to S3, and produces ModelService-ready artifacts."""
    monkeypatch.delenv("MODEL_S3_BUCKET", raising=False)
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")

    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "data", train_per_class=20, test_per_class=8
    )
    candidate_dir = tmp_path / "candidate"
    mlflow_db = tmp_path / "mlflow" / "mlruns.db"
    mlflow_artifacts = tmp_path / "mlflow" / "mlruns"
    tracking_uri = f"sqlite:///{mlflow_db.as_posix()}"
    s3 = FakeS3Client()

    cfg = TrainingConfig(
        max_features=1000,
        val_size=0.2,
        random_seed=42,
        model_version="1.2.0-rc1",
    )
    result = train_candidate(
        config=cfg,
        output_dir=candidate_dir,
        train_csv=train_csv,
        test_csv=test_csv,
        expected_train_rows=80,
        expected_test_rows=32,
        download_if_missing=False,
        mlflow_tracking_uri=tracking_uri,
        mlflow_experiment_name="test-ag-news",
        mlflow_artifacts_dir=mlflow_artifacts,
        mlflow_fallback_db_path=mlflow_db,
        s3_bucket="ag-news-artifacts-bucket",
        s3_prefix="candidates/1.2.0-rc1",
        s3_client=s3,
    )

    assert result["mlflow_used_fallback"] is False
    assert result["mlflow_run_id"] is not None
    assert (candidate_dir / "vectorizer.joblib").is_file()
    assert (candidate_dir / "model.joblib").is_file()
    assert (candidate_dir / "metrics.json").is_file()
    assert (candidate_dir / "eval_report.json").is_file()

    # Verify MLflow logged parameters, metrics, and artifacts locally.
    client = mlflow.tracking.MlflowClient(tracking_uri=tracking_uri)
    run = client.get_run(result["mlflow_run_id"])
    assert run.data.params["model_version"] == "1.2.0-rc1"
    assert run.data.params["random_seed"] == "42"
    assert "test_accuracy" in run.data.metrics
    assert "test_macro_f1" in run.data.metrics
    artifact_paths = {item.path for item in client.list_artifacts(run.info.run_id, path="candidate")}
    assert {
        "candidate/vectorizer.joblib",
        "candidate/model.joblib",
        "candidate/metrics.json",
        "candidate/eval_report.json",
    }.issubset(artifact_paths)

    # Verify S3 artifact upload keys.
    assert set(result["s3_uris"].keys()) == {
        "vectorizer.joblib",
        "model.joblib",
        "metrics.json",
        "eval_report.json",
    }
    assert ("ag-news-artifacts-bucket", "candidates/1.2.0-rc1/metrics.json") in s3.objects

    # Verify backend ModelService can load and serve predictions from candidate artifacts.
    service = ModelService(model_dir=candidate_dir)
    service.load()
    assert service.is_loaded
    prediction = service.predict("NASA rover discovers new Mars crater minerals")
    assert prediction["predicted_category"] == "Sci/Tech"
    assert prediction["model_version"] == "1.2.0-rc1"


def test_train_candidate_mlflow_fallback_and_prod_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Training falls back cleanly on unreachable MLflow server and refuses backend/models overwrite."""
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "1")

    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "data", train_per_class=12, test_per_class=4
    )

    # Guardrail against writing directly into backend/models/.
    with pytest.raises(ValueError, match="Refusing to write candidate training artifacts"):
        train_candidate(
            output_dir=REPO_ROOT / "backend" / "models",
            train_csv=train_csv,
            test_csv=test_csv,
            expected_train_rows=48,
            expected_test_rows=16,
            download_if_missing=False,
            log_mlflow=False,
            s3_bucket="",
        )

    fallback_db = tmp_path / "fallback" / "mlruns.db"
    fallback_artifacts = tmp_path / "fallback" / "mlruns"
    result = train_candidate(
        output_dir=tmp_path / "cand_fallback",
        train_csv=train_csv,
        test_csv=test_csv,
        expected_train_rows=48,
        expected_test_rows=16,
        download_if_missing=False,
        mlflow_tracking_uri="http://127.0.0.1:59999",
        mlflow_experiment_name="fallback-exp",
        mlflow_artifacts_dir=fallback_artifacts,
        mlflow_fallback_db_path=fallback_db,
        s3_bucket="",
    )
    assert result["mlflow_used_fallback"] is True
    assert result["mlflow_run_id"] is not None
    assert fallback_db.is_file()


def _create_mock_candidate_dir(
    candidate_dir: Path,
    *,
    accuracy: float,
    macro_f1: float,
    latency_p95_ms: float = 2.5,
    total_artifact_bytes: int = 250_000,
    model_version: str = "1.2.0",
) -> Path:
    candidate_dir.mkdir(parents=True, exist_ok=True)
    (candidate_dir / "vectorizer.joblib").write_bytes(b"vec-bytes")
    (candidate_dir / "model.joblib").write_bytes(b"model-bytes")
    metrics_payload = {
        "model_version": model_version,
        "model_type": "TfidfVectorizer + LogisticRegression",
        "label_mapping": {"1": "World", "2": "Sports", "3": "Business", "4": "Sci/Tech"},
        "metrics": {
            "accuracy": accuracy,
            "macro_precision": accuracy,
            "macro_recall": accuracy,
            "macro_f1": macro_f1,
        },
        "artifact_sizes_bytes": {"total_bytes": total_artifact_bytes},
    }
    eval_report = {
        "model_version": model_version,
        "accuracy": accuracy,
        "macro_precision": accuracy,
        "macro_recall": accuracy,
        "macro_f1": macro_f1,
        "latency_p50_ms": 1.0,
        "latency_p95_ms": latency_p95_ms,
        "total_artifact_bytes": total_artifact_bytes,
    }
    (candidate_dir / "metrics.json").write_text(json.dumps(metrics_payload), encoding="utf-8")
    (candidate_dir / "eval_report.json").write_text(json.dumps(eval_report), encoding="utf-8")
    return candidate_dir


def test_promotion_gate_approves_better_and_rejects_regressions(tmp_path: Path) -> None:
    """Promotion gate approves stronger candidates and rejects regressed/below-threshold ones."""
    prod_metrics_path = tmp_path / "prod" / "metrics.json"
    prod_metrics_path.parent.mkdir(parents=True)
    prod_metrics_path.write_text(
        json.dumps(
            {
                "model_version": "1.0.0",
                "metrics": {"accuracy": 0.913289, "macro_f1": 0.913144},
                "artifact_sizes_bytes": {"total_bytes": 396412},
            }
        ),
        encoding="utf-8",
    )

    # 1. Passing candidate: beats both 0.90 thresholds and production baseline.
    good_dir = _create_mock_candidate_dir(
        tmp_path / "good_cand", accuracy=0.925, macro_f1=0.924, model_version="1.2.0"
    )
    manifest_path = tmp_path / "registry" / "registry_manifest.json"
    local_target = tmp_path / "promoted_prod"
    s3 = FakeS3Client()

    approved = promote_candidate(
        candidate_dir=good_dir,
        production_metrics_source=prod_metrics_path,
        manifest_path=manifest_path,
        promote_to=[local_target, "s3://ag-news-models/releases/1.2.0"],
        s3_client=s3,
    )
    assert approved["approved"] is True
    assert approved["status"] == "approved"
    assert manifest_path.is_file()
    assert (local_target / "vectorizer.joblib").is_file()
    assert (local_target / "model.joblib").is_file()
    assert (local_target / "metrics.json").is_file()
    assert ("ag-news-models", "releases/1.2.0/registry_manifest.json") in s3.objects

    # 2. Below-threshold candidate: 0.87 < 0.90 even if production were lower.
    low_dir = _create_mock_candidate_dir(
        tmp_path / "low_cand", accuracy=0.87, macro_f1=0.87, model_version="1.2.1"
    )
    low_manifest = tmp_path / "registry" / "low_manifest.json"
    low_target = tmp_path / "low_target"
    rejected_low = promote_candidate(
        candidate_dir=low_dir,
        production_metrics_source=None,
        manifest_path=low_manifest,
        promote_to=low_target,
    )
    assert rejected_low["approved"] is False
    assert rejected_low["status"] == "rejected"
    assert not low_manifest.exists()
    assert not low_target.exists()
    assert any("min_accuracy" in r for r in rejected_low["reasons"])

    # 3. Regression below production: 0.905 >= 0.90 threshold, but < 0.913289 prod baseline!
    regressed_dir = _create_mock_candidate_dir(
        tmp_path / "regressed_cand", accuracy=0.905, macro_f1=0.904, model_version="1.2.2"
    )
    reg_manifest = tmp_path / "registry" / "reg_manifest.json"
    rejected_reg = promote_candidate(
        candidate_dir=regressed_dir,
        production_metrics_source=prod_metrics_path,
        manifest_path=reg_manifest,
    )
    assert rejected_reg["approved"] is False
    assert not reg_manifest.exists()
    assert any("regressed below production" in r for r in rejected_reg["reasons"])

    # 4. S3 baseline loading + latency/size violation.
    s3.objects[("ag-news-models", "releases/latest/metrics.json")] = (
        prod_metrics_path.read_bytes()
    )
    heavy_slow_dir = _create_mock_candidate_dir(
        tmp_path / "heavy_slow",
        accuracy=0.95,
        macro_f1=0.95,
        latency_p95_ms=75.0,
        total_artifact_bytes=8_000_000,
    )
    rejected_ops = promote_candidate(
        candidate_dir=heavy_slow_dir,
        production_metrics_source="s3://ag-news-models/releases/latest/metrics.json",
        manifest_path=tmp_path / "registry" / "ops_manifest.json",
        s3_client=s3,
    )
    assert rejected_ops["approved"] is False
    assert any("latency_p95_ms" in r for r in rejected_ops["reasons"])
    assert any("max_artifact_bytes" in r for r in rejected_ops["reasons"])


def test_drift_detector_balanced_vs_skewed_and_oov(tmp_path: Path) -> None:
    """Drift detector stays quiet on balanced in-vocab traffic and flags skew or OOV spikes."""
    vectorizer = TfidfVectorizer()
    vectorizer.fit(
        [
            "united nations peace summit geneva",
            "manchester striker winning goal championship",
            "federal reserve interest rates wall street",
            "nasa mars rover quantum processor chip",
        ]
    )

    balanced_preds = [
        "World",
        "Sports",
        "Business",
        "Sci/Tech",
    ] * 10
    in_vocab_texts = [
        "united nations peace summit",
        "manchester winning goal",
        "wall street interest rates",
        "nasa mars quantum chip",
    ] * 10
    balanced_report = compute_drift_report(
        predictions=balanced_preds,
        texts=in_vocab_texts,
        vocabulary=vectorizer,
        output_path=tmp_path / "balanced_drift.json",
    )
    assert balanced_report["drift_detected"] is False
    assert balanced_report["psi"] == pytest.approx(0.0, abs=1e-6)
    assert balanced_report["tvd"] == pytest.approx(0.0, abs=1e-6)
    assert balanced_report["oov_ratio"] == 0.0
    assert (tmp_path / "balanced_drift.json").is_file()

    # Skewed distribution across 4 categories (mostly World).
    skewed_preds = ["World"] * 85 + ["Sports"] * 5 + ["Business"] * 5 + ["Sci/Tech"] * 5
    skewed_report = compute_drift_report(
        predictions=skewed_preds,
        thresholds=DriftThresholds(psi_threshold=0.20, tvd_threshold=0.15),
    )
    assert skewed_report["drift_detected"] is True
    assert skewed_report["psi"] > 0.20
    assert skewed_report["tvd"] == pytest.approx(0.60, abs=1e-6)
    assert len(skewed_report["alerts"]) >= 2

    # Balanced predictions but high OOV ratio in input headlines.
    oov_texts = ["xyzzy quux blargle fooobar"] * 12
    oov_report = compute_drift_report(
        predictions=[1, 2, 3, 4] * 3,
        texts=oov_texts,
        vocabulary=vectorizer,
    )
    assert oov_report["drift_detected"] is True
    assert oov_report["oov_ratio"] == 1.0
    assert any("OOV" in alert for alert in oov_report["alerts"])


def test_cli_entrypoints_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLI main() entrypoints for train, evaluate, promote, and drift run cleanly."""
    monkeypatch.delenv("MODEL_S3_BUCKET", raising=False)
    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "data", train_per_class=20, test_per_class=8
    )
    candidate_dir = tmp_path / "cli_candidate"

    rc_train = train_main(
        [
            "--output-dir",
            str(candidate_dir),
            "--train-csv",
            str(train_csv),
            "--test-csv",
            str(test_csv),
            "--expected-train-rows",
            "80",
            "--expected-test-rows",
            "32",
            "--val-size",
            "0.2",
            "--no-download",
            "--no-mlflow",
        ]
    )
    assert rc_train == 0

    eval_out = tmp_path / "cli_eval_report.json"
    rc_eval = evaluate_main(
        [
            "--artifact-dir",
            str(candidate_dir),
            "--test-csv",
            str(test_csv),
            "--output-path",
            str(eval_out),
            "--expected-rows",
            "32",
        ]
    )
    assert rc_eval == 0
    assert eval_out.is_file()

    prod_metrics = tmp_path / "prod_metrics.json"
    prod_metrics.write_text(
        json.dumps({"metrics": {"accuracy": 0.90, "macro_f1": 0.90}}),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.json"
    promoted_dir = tmp_path / "promoted"

    rc_promote_ok = promote_main(
        [
            "--candidate-dir",
            str(candidate_dir),
            "--production-metrics",
            str(prod_metrics),
            "--manifest-path",
            str(manifest_path),
            "--promote-to",
            str(promoted_dir),
        ]
    )
    assert rc_promote_ok == 0
    assert manifest_path.is_file()
    assert (promoted_dir / "model.joblib").is_file()

    # Reject CLI run when production baseline exceeds candidate score.
    higher_prod = tmp_path / "higher_prod.json"
    higher_prod.write_text(
        json.dumps({"metrics": {"accuracy": 0.999999, "macro_f1": 0.999999}}),
        encoding="utf-8",
    )
    # Only fail if candidate isn't 1.0, or use impossible min_accuracy=1.01 threshold.
    rc_promote_fail = promote_main(
        [
            "--candidate-dir",
            str(candidate_dir),
            "--production-metrics",
            str(higher_prod),
            "--manifest-path",
            str(tmp_path / "should_not_exist.json"),
            "--min-accuracy",
            "1.01",
        ]
    )
    assert rc_promote_fail == 1
    assert not (tmp_path / "should_not_exist.json").exists()

    drift_in = tmp_path / "drift_in.json"
    drift_out = tmp_path / "drift_out.json"
    drift_in.write_text(
        json.dumps(
            {
                "predictions": ["World", "Sports", "Business", "Sci/Tech"] * 5,
                "texts": ["united nations summit", "football final"] * 10,
            }
        ),
        encoding="utf-8",
    )
    rc_drift = drift_main(
        [
            "--input-json",
            str(drift_in),
            "--vectorizer-path",
            str(candidate_dir / "vectorizer.joblib"),
            "--output-path",
            str(drift_out),
        ]
    )
    assert rc_drift == 0
    assert drift_out.is_file()


def test_deprecated_backend_train_shim_delegates_to_canonical_trainer(
    tmp_path: Path,
) -> None:
    """backend.train delegates preprocessing and training cleanly to ml.training.train."""
    import backend.train as legacy_train

    assert legacy_train.preprocess_text("Wall Street#39;s rally <b>today</b>") == preprocess_text(
        "Wall Street#39;s rally <b>today</b>"
    )

    train_csv, test_csv = _write_synthetic_ag_news_csvs(
        tmp_path / "shim_data", train_per_class=16, test_per_class=6
    )
    shim_out = tmp_path / "shim_models"

    with pytest.warns(DeprecationWarning, match="backend/train.py is deprecated"):
        metrics_payload = legacy_train.train_and_evaluate(
            model_dir=shim_out,
            train_csv=train_csv,
            test_csv=test_csv,
            download_if_missing=False,
            log_mlflow=False,
        )

    assert metrics_payload["train_samples"] == 64
    assert metrics_payload["val_samples"] == 0
    assert metrics_payload["test_samples"] == 24
    assert (shim_out / "vectorizer.joblib").is_file()
    assert (shim_out / "model.joblib").is_file()
    assert (shim_out / "metrics.json").is_file()
    assert not (shim_out / "eval_report.json").exists()

    service = ModelService(model_dir=shim_out)
    service.load()
    assert service.is_loaded is True
    assert service.predict("NASA launches new Mars rover")["predicted_category"] == "Sci/Tech"
