"""Configuration constants, paths, and quality gate thresholds for AG News MLOps."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

AG_NEWS_CLASSES: tuple[str, ...] = ("World", "Sports", "Business", "Sci/Tech")
LABEL_MAPPING: dict[int, str] = {
    1: "World",
    2: "Sports",
    3: "Business",
    4: "Sci/Tech",
}
CLASS_TO_LABEL: dict[str, int] = {
    label: class_id for class_id, label in LABEL_MAPPING.items()
}

TRAIN_URL: str = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/train.csv"
)
TEST_URL: str = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/test.csv"
)

EXPECTED_TRAIN_ROWS: int = 120_000
EXPECTED_TEST_ROWS: int = 7_600

DEFAULT_RANDOM_SEED: int = 42
DEFAULT_HOLDOUT_SPLIT_SIZE: float = 0.1
DEFAULT_VAL_SIZE: int = 12_000

BALANCED_CLASS_DISTRIBUTION: dict[str, float] = {
    class_name: 0.25 for class_name in AG_NEWS_CLASSES
}

ML_DIR: Path = Path(__file__).resolve().parent
REPO_ROOT: Path = ML_DIR.parent

DEFAULT_DATASET_DIR: Path = ML_DIR / "datasets"
DEFAULT_CANDIDATE_DIR: Path = ML_DIR / "artifacts" / "candidate"
DEFAULT_EVAL_REPORT_PATH: Path = DEFAULT_CANDIDATE_DIR / "eval_report.json"
DEFAULT_PRODUCTION_METRICS_PATH: Path = REPO_ROOT / "backend" / "models" / "metrics.json"
DEFAULT_REGISTRY_MANIFEST_PATH: Path = ML_DIR / "registry" / "registry_manifest.json"
DEFAULT_MLFLOW_DB_PATH: Path = ML_DIR / "mlruns.db"
DEFAULT_MLFLOW_ARTIFACTS_DIR: Path = ML_DIR / "mlruns"
DEFAULT_MLFLOW_TRACKING_URI: str = f"sqlite:///{DEFAULT_MLFLOW_DB_PATH.as_posix()}"
DEFAULT_MLFLOW_EXPERIMENT_NAME: str = "ag-news-classifier"


@dataclass(frozen=True)
class PromotionThresholds:
    """Quality and resource thresholds required before promoting a candidate model."""

    min_accuracy: float = 0.90
    min_macro_f1: float = 0.90
    max_p95_latency_ms: float = 50.0
    max_artifact_bytes: int = 5_000_000
    max_regression_delta: float = 0.0


@dataclass(frozen=True)
class TrainingConfig:
    """Hyperparameters and dataset split defaults for reproducible candidate training."""

    max_features: int = 15_000
    ngram_range: tuple[int, int] = (1, 2)
    sublinear_tf: bool = True
    dtype: str = "float32"
    c: float = 1.0
    max_iter: int = 1000
    random_seed: int = DEFAULT_RANDOM_SEED
    val_size: float | int = DEFAULT_HOLDOUT_SPLIT_SIZE
    model_version: str = "1.1.0"
    model_type: str = "TfidfVectorizer + LogisticRegression"
    dataset_name: str = "ag_news"


@dataclass(frozen=True)
class DriftThresholds:
    """Alert thresholds for prediction distribution and vocabulary OOV drift."""

    psi_threshold: float = 0.20
    tvd_threshold: float = 0.15
    oov_ratio_threshold: float = 0.35
    epsilon: float = 1e-6
