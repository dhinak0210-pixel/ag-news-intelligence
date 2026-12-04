"""Train and evaluate the lightweight AG News TF-IDF + LogisticRegression classifier."""

from __future__ import annotations

from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
import tempfile
import urllib.request

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

TRAIN_URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/train.csv"
)
TEST_URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/test.csv"
)

EXPECTED_TRAIN_ROWS = 120_000
EXPECTED_TEST_ROWS = 7_600

CLASSES = ["World", "Sports", "Business", "Sci/Tech"]
LABEL_MAPPING = {1: "World", 2: "Sports", 3: "Business", 4: "Sci/Tech"}

MODEL_VERSION = "1.0.0"
MODEL_TYPE = "TfidfVectorizer + LogisticRegression"
DATASET_NAME = "ag_news"

MODEL_DIR = Path(__file__).resolve().parent / "models"

_BARE_NUMERIC_ENTITY_RE = re.compile(r"(?<!&)#(\d+);")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_NON_WORD_RE = re.compile(r"[^\w\s]|_")
_WHITESPACE_RE = re.compile(r"\s+")


def preprocess_text(text: str) -> str:
    """Clean and normalize raw news headline/article text for TF-IDF vectorization."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)

    # AG News CSV encodes line breaks as literal backslashes between words.
    text = text.replace("\\", " ")
    # Fix AG News numeric entities missing a leading ampersand (e.g. '#39;', '#36;').
    text = _BARE_NUMERIC_ENTITY_RE.sub(r"&#\1;", text)
    text = html.unescape(text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = text.lower()
    text = _URL_RE.sub(" ", text)
    text = _NON_WORD_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def download_file(url: str, destination: Path, timeout: int = 60) -> None:
    """Download a dataset file to a temporary path."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ag-news-classifier-trainer/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        destination.write_bytes(response.read())


def load_ag_news_split(csv_path: Path, expected_rows: int) -> tuple[list[str], np.ndarray]:
    """Load an AG News CSV split, validate schema/counts, and preprocess combined text."""
    df = pd.read_csv(
        csv_path,
        header=None,
        names=["label", "title", "description"],
        dtype={"label": np.int64, "title": str, "description": str},
        keep_default_na=False,
    )
    if len(df) != expected_rows:
        raise ValueError(
            f"Expected {expected_rows} rows in {csv_path.name}, found {len(df)}."
        )

    labels = df["label"].to_numpy(dtype=np.int64)
    unique_labels = set(np.unique(labels).tolist())
    if unique_labels != set(LABEL_MAPPING.keys()):
        raise ValueError(
            f"Unexpected labels in {csv_path.name}: {sorted(unique_labels)}"
        )

    combined = (df["title"] + " " + df["description"]).tolist()
    texts = [preprocess_text(item) for item in combined]
    return texts, labels


def train_and_evaluate(model_dir: Path = MODEL_DIR) -> dict:
    """Fetch AG News, train TF-IDF + LogisticRegression, evaluate, and save artifacts."""
    model_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        train_csv = tmp_path / "train.csv"
        test_csv = tmp_path / "test.csv"

        print(f"Downloading training split from {TRAIN_URL}...")
        download_file(TRAIN_URL, train_csv)
        print(f"Downloading test split from {TEST_URL}...")
        download_file(TEST_URL, test_csv)

        x_train_text, y_train = load_ag_news_split(train_csv, EXPECTED_TRAIN_ROWS)
        x_test_text, y_test = load_ag_news_split(test_csv, EXPECTED_TEST_ROWS)

    print(f"Loaded {len(x_train_text)} training samples and {len(x_test_text)} test samples.")

    vectorizer = TfidfVectorizer(
        max_features=15000,
        ngram_range=(1, 2),
        dtype=np.float32,
        sublinear_tf=True,
    )
    x_train = vectorizer.fit_transform(x_train_text)
    x_test = vectorizer.transform(x_test_text)

    classifier = LogisticRegression(
        max_iter=1000,
        C=1.0,
        random_state=42,
    )
    classifier.fit(x_train, y_train)

    y_pred = classifier.predict(x_test)

    accuracy = float(accuracy_score(y_test, y_pred))
    macro_precision = float(precision_score(y_test, y_pred, average="macro"))
    macro_recall = float(recall_score(y_test, y_pred, average="macro"))
    macro_f1 = float(f1_score(y_test, y_pred, average="macro"))
    cm = confusion_matrix(y_test, y_pred, labels=[1, 2, 3, 4]).tolist()

    print("\n=== Test Evaluation Metrics (7,600 samples) ===")
    print(f"Accuracy:        {accuracy:.6f}")
    print(f"Macro Precision: {macro_precision:.6f}")
    print(f"Macro Recall:    {macro_recall:.6f}")
    print(f"Macro F1:        {macro_f1:.6f}")
    print("\nConfusion Matrix (rows=true, cols=pred; [World, Sports, Business, Sci/Tech]):")
    for idx, row in enumerate(cm):
        print(f"  {CLASSES[idx]:<10s} {row}")
    print("\nClassification Report:")
    print(
        classification_report(
            y_test,
            y_pred,
            labels=[1, 2, 3, 4],
            target_names=CLASSES,
            digits=4,
        )
    )

    vectorizer_path = model_dir / "vectorizer.joblib"
    model_path = model_dir / "model.joblib"
    metrics_path = model_dir / "metrics.json"

    joblib.dump(vectorizer, vectorizer_path, compress=3)
    joblib.dump(classifier, model_path, compress=3)

    vectorizer_bytes = vectorizer_path.stat().st_size
    model_bytes = model_path.stat().st_size
    total_bytes = vectorizer_bytes + model_bytes

    payload = {
        "model_version": MODEL_VERSION,
        "model_type": MODEL_TYPE,
        "dataset": DATASET_NAME,
        "train_samples": len(x_train_text),
        "test_samples": len(x_test_text),
        "classes": CLASSES,
        "label_mapping": {str(k): v for k, v in LABEL_MAPPING.items()},
        "metrics": {
            "accuracy": round(accuracy, 6),
            "macro_precision": round(macro_precision, 6),
            "macro_recall": round(macro_recall, 6),
            "macro_f1": round(macro_f1, 6),
            "confusion_matrix": cm,
        },
        "artifact_sizes_bytes": {
            "vectorizer.joblib": vectorizer_bytes,
            "model.joblib": model_bytes,
            "total_bytes": total_bytes,
        },
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    metrics_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(f"Saved artifacts to {model_dir}:")
    print(f"  vectorizer.joblib: {vectorizer_bytes:,} bytes")
    print(f"  model.joblib:      {model_bytes:,} bytes")
    print(f"  total_bytes:       {total_bytes:,} bytes ({total_bytes / (1024 * 1024):.2f} MB)")
    print(f"  metrics.json:      {metrics_path.stat().st_size:,} bytes")

    return payload


if __name__ == "__main__":
    train_and_evaluate()
