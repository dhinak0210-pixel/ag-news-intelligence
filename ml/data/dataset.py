"""AG News dataset ingestion, deterministic splitting, digests, and S3 sync."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import urllib.request

import boto3
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from ml.config import (
    AG_NEWS_CLASSES,
    CLASS_TO_LABEL,
    DEFAULT_DATASET_DIR,
    DEFAULT_HOLDOUT_SPLIT_SIZE,
    DEFAULT_RANDOM_SEED,
    EXPECTED_TEST_ROWS,
    EXPECTED_TRAIN_ROWS,
    LABEL_MAPPING,
    TEST_URL,
    TRAIN_URL,
)


def _load_backend_preprocess() -> Callable[[str], str]:
    """Import preprocess_text from backend.app.model_service without duplicating logic."""
    try:
        from backend.app.model_service import preprocess_text as backend_preprocess

        return backend_preprocess
    except ImportError:
        repo_root = Path(__file__).resolve().parents[2]
        backend_module = repo_root / "backend" / "app" / "model_service.py"
        if backend_module.is_file():
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            from backend.app.model_service import preprocess_text as backend_preprocess

            return backend_preprocess
        raise ImportError(
            "Unable to import backend.app.model_service.preprocess_text; "
            "ensure repository root is on PYTHONPATH."
        )


preprocess_text = _load_backend_preprocess()


@dataclass(frozen=True)
class AGNewsDatasetBundle:
    """Deterministic AG News train/val/test splits with digests and baseline distribution."""

    train_texts: list[str]
    train_labels: np.ndarray
    val_texts: list[str]
    val_labels: np.ndarray
    test_texts: list[str]
    test_labels: np.ndarray
    digests: dict[str, str]
    baseline_distribution: dict[str, float]
    split_distributions: dict[str, dict[str, Any]]


def download_file(url: str, destination: Path, timeout: int = 60) -> Path:
    """Download a remote dataset artifact to destination."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ag-news-mlops-pipeline/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        destination.write_bytes(response.read())
    return destination


def ensure_ag_news_csvs(
    data_dir: Path = DEFAULT_DATASET_DIR,
    train_url: str = TRAIN_URL,
    test_url: str = TEST_URL,
    force_download: bool = False,
) -> tuple[Path, Path]:
    """Ensure train.csv and test.csv exist locally in data_dir."""
    data_dir.mkdir(parents=True, exist_ok=True)
    train_csv = data_dir / "train.csv"
    test_csv = data_dir / "test.csv"

    if force_download or not train_csv.is_file() or train_csv.stat().st_size == 0:
        download_file(train_url, train_csv)
    if force_download or not test_csv.is_file() or test_csv.stat().st_size == 0:
        download_file(test_url, test_csv)

    return train_csv, test_csv


def load_ag_news_csv(
    csv_path: Path,
    expected_rows: int | None = None,
    preprocess: bool = True,
    require_all_classes: bool = True,
) -> tuple[list[str], np.ndarray]:
    """Load an AG News CSV split, validate schema and labels, and normalize text."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Dataset CSV not found: {csv_path}")

    df = pd.read_csv(
        csv_path,
        header=None,
        names=["label", "title", "description"],
        dtype={"label": np.int64, "title": str, "description": str},
        keep_default_na=False,
    )
    if len(df) == 0:
        raise ValueError(f"Dataset CSV {csv_path.name} is empty.")
    if expected_rows is not None and len(df) != expected_rows:
        raise ValueError(
            f"Expected {expected_rows} rows in {csv_path.name}, found {len(df)}."
        )

    labels = df["label"].to_numpy(dtype=np.int64)
    unique_labels = set(np.unique(labels).tolist())
    valid_labels = set(LABEL_MAPPING.keys())
    if not unique_labels.issubset(valid_labels):
        raise ValueError(
            f"Invalid labels in {csv_path.name}: {sorted(unique_labels - valid_labels)}"
        )
    if require_all_classes and unique_labels != valid_labels:
        raise ValueError(
            f"Missing AG News classes in {csv_path.name}: {sorted(valid_labels - unique_labels)}"
        )

    combined = (df["title"] + " " + df["description"]).tolist()
    texts = [preprocess_text(item) for item in combined] if preprocess else combined
    return texts, labels


def create_stratified_split(
    texts: Sequence[str],
    labels: Sequence[int] | np.ndarray,
    val_size: float | int = DEFAULT_HOLDOUT_SPLIT_SIZE,
    random_state: int = DEFAULT_RANDOM_SEED,
) -> tuple[list[str], np.ndarray, list[str], np.ndarray]:
    """Create deterministic stratified train/val splits from input texts and labels."""
    labels_arr = np.asarray(labels, dtype=np.int64)
    if len(texts) != len(labels_arr):
        raise ValueError(
            f"Length mismatch: got {len(texts)} texts and {len(labels_arr)} labels."
        )
    if len(texts) == 0:
        raise ValueError("Cannot split an empty dataset.")
    if val_size <= 0:
        raise ValueError(f"val_size must be positive, got {val_size}.")

    indices = np.arange(len(texts))
    train_idx, val_idx = train_test_split(
        indices,
        test_size=val_size,
        stratify=labels_arr,
        random_state=random_state,
    )

    train_texts = [texts[int(i)] for i in train_idx]
    val_texts = [texts[int(i)] for i in val_idx]
    return train_texts, labels_arr[train_idx], val_texts, labels_arr[val_idx]


def compute_dataset_digest(
    texts: Sequence[str], labels: Sequence[int] | np.ndarray
) -> str:
    """Compute deterministic SHA-256 hex digest over canonical (label, text) pairs."""
    labels_arr = np.asarray(labels, dtype=np.int64)
    if len(texts) != len(labels_arr):
        raise ValueError("texts and labels must have equal length to compute digest.")

    hasher = hashlib.sha256()
    for label, text in zip(labels_arr.tolist(), texts):
        record = json.dumps([int(label), text], separators=(",", ":"), ensure_ascii=True)
        hasher.update(record.encode("utf-8"))
        hasher.update(b"\n")
    return hasher.hexdigest()


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for a file on disk."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _normalize_label_to_class(raw_label: int | str) -> str:
    """Normalize an integer (1-4) or string AG News label to canonical class name."""
    if isinstance(raw_label, (int, np.integer)):
        label_int = int(raw_label)
        if label_int not in LABEL_MAPPING:
            raise ValueError(f"Unknown AG News label ID: {label_int}")
        return LABEL_MAPPING[label_int]

    label_str = str(raw_label)
    if label_str in CLASS_TO_LABEL:
        return label_str
    if label_str.isdigit() and int(label_str) in LABEL_MAPPING:
        return LABEL_MAPPING[int(label_str)]
    raise ValueError(f"Unknown AG News class name: {raw_label!r}")


def compute_category_distribution(
    labels: Sequence[int] | Sequence[str] | np.ndarray,
) -> dict[str, Any]:
    """Compute per-class counts and proportions across the 4 AG News categories."""
    counts_counter: Counter[str] = Counter(
        _normalize_label_to_class(item) for item in labels
    )
    total = sum(counts_counter.values())
    counts = {cls_name: int(counts_counter.get(cls_name, 0)) for cls_name in AG_NEWS_CLASSES}
    proportions = {
        cls_name: round(counts[cls_name] / total, 6) if total > 0 else 0.0
        for cls_name in AG_NEWS_CLASSES
    }
    return {
        "total": total,
        "counts": counts,
        "proportions": proportions,
    }


def prepare_ag_news_splits(
    train_csv: Path | None = None,
    test_csv: Path | None = None,
    data_dir: Path = DEFAULT_DATASET_DIR,
    val_size: float | int = DEFAULT_HOLDOUT_SPLIT_SIZE,
    random_state: int = DEFAULT_RANDOM_SEED,
    expected_train_rows: int | None = EXPECTED_TRAIN_ROWS,
    expected_test_rows: int | None = EXPECTED_TEST_ROWS,
    download_if_missing: bool = True,
) -> AGNewsDatasetBundle:
    """Load AG News train/test CSVs and build deterministic train/val/test splits."""
    resolved_train = train_csv or (data_dir / "train.csv")
    resolved_test = test_csv or (data_dir / "test.csv")

    if (not resolved_train.is_file() or not resolved_test.is_file()) and download_if_missing:
        default_train, default_test = ensure_ag_news_csvs(data_dir=data_dir)
        if train_csv is None:
            resolved_train = default_train
        if test_csv is None:
            resolved_test = default_test

    full_train_texts, full_train_labels = load_ag_news_csv(
        resolved_train, expected_rows=expected_train_rows
    )
    test_texts, test_labels = load_ag_news_csv(
        resolved_test, expected_rows=expected_test_rows
    )

    if val_size == 0:
        train_texts = full_train_texts
        train_labels = full_train_labels
        val_texts: list[str] = []
        val_labels = np.empty(0, dtype=np.int64)
    else:
        train_texts, train_labels, val_texts, val_labels = create_stratified_split(
            full_train_texts,
            full_train_labels,
            val_size=val_size,
            random_state=random_state,
        )

    train_dist = compute_category_distribution(train_labels)
    val_dist = compute_category_distribution(val_labels)
    test_dist = compute_category_distribution(test_labels)

    digests = {
        "train": compute_dataset_digest(train_texts, train_labels),
        "val": compute_dataset_digest(val_texts, val_labels),
        "test": compute_dataset_digest(test_texts, test_labels),
        "full_train": compute_dataset_digest(full_train_texts, full_train_labels),
    }

    return AGNewsDatasetBundle(
        train_texts=train_texts,
        train_labels=train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        test_texts=test_texts,
        test_labels=test_labels,
        digests=digests,
        baseline_distribution=train_dist["proportions"],
        split_distributions={
            "train": train_dist,
            "val": val_dist,
            "test": test_dist,
        },
    )


def _get_s3_client(s3_client: Any | None = None) -> Any:
    """Return provided boto3 S3 client or instantiate a default client."""
    return s3_client if s3_client is not None else boto3.client("s3")


def upload_datasets_to_s3(
    train_csv: Path,
    test_csv: Path,
    bucket: str,
    prefix: str = "datasets",
    s3_client: Any | None = None,
) -> dict[str, str]:
    """Upload train.csv and test.csv to s3://<bucket>/<prefix>/ via boto3."""
    clean_bucket = bucket.strip()
    if not clean_bucket:
        raise ValueError("S3 bucket name must be non-empty.")
    if not train_csv.is_file() or not test_csv.is_file():
        raise FileNotFoundError(
            f"Both train_csv ({train_csv}) and test_csv ({test_csv}) must exist."
        )

    client = _get_s3_client(s3_client)
    clean_prefix = prefix.strip("/")
    uploaded: dict[str, str] = {}

    for split_name, file_path in (("train", train_csv), ("test", test_csv)):
        key = f"{clean_prefix}/{file_path.name}" if clean_prefix else file_path.name
        client.upload_file(str(file_path), clean_bucket, key)
        uploaded[split_name] = f"s3://{clean_bucket}/{key}"

    return uploaded


def download_datasets_from_s3(
    bucket: str,
    destination_dir: Path,
    prefix: str = "datasets",
    s3_client: Any | None = None,
) -> tuple[Path, Path]:
    """Download train.csv and test.csv from s3://<bucket>/<prefix>/ into destination_dir."""
    clean_bucket = bucket.strip()
    if not clean_bucket:
        raise ValueError("S3 bucket name must be non-empty.")

    client = _get_s3_client(s3_client)
    destination_dir.mkdir(parents=True, exist_ok=True)
    clean_prefix = prefix.strip("/")

    train_dest = destination_dir / "train.csv"
    test_dest = destination_dir / "test.csv"
    for dest in (train_dest, test_dest):
        key = f"{clean_prefix}/{dest.name}" if clean_prefix else dest.name
        client.download_file(clean_bucket, key, str(dest))

    return train_dest, test_dest
