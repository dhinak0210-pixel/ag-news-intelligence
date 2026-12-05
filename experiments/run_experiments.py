"""Run controlled AG News benchmarking, learning curves, ablations, and error analysis."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import random
import sys
import tempfile
import time
from typing import Any

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
import torch
import torch.nn as nn

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.data_utils import (
    CLASSES,
    LABEL_MAPPING,
    RANDOM_SEED,
    AGNewsDataBundle,
    Vocabulary,
    compute_token_length_stats,
    compute_truncation_rate,
    load_datasets,
    make_dataloader,
    preprocess_text,
)
from experiments.models import (
    TextBiGRU,
    TextCNN,
    count_trainable_parameters,
    estimate_serialized_size_bytes,
)

RESULTS_PATH = REPO_ROOT / "reports" / "results.json"
BACKEND_MODEL_DIR = REPO_ROOT / "backend" / "models"

NUM_THREADS = 6
BATCH_SIZE = 256
NEURAL_LR = 2e-3
DEFAULT_VOCAB_SIZE = 15_000
DEFAULT_MAX_LEN = 128


def set_deterministic(seed: int = RANDOM_SEED) -> None:
    """Fix Python, NumPy, and PyTorch CPU seeds for reproducible runs."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def compute_classification_metrics(
    y_true: np.ndarray, y_pred: np.ndarray
) -> dict[str, Any]:
    """Compute overall, macro, per-class F1, and 4x4 confusion matrix metrics."""
    labels = [1, 2, 3, 4]
    per_class_f1_vals = f1_score(
        y_true, y_pred, labels=labels, average=None, zero_division=0
    )
    per_class_prec_vals = precision_score(
        y_true, y_pred, labels=labels, average=None, zero_division=0
    )
    per_class_rec_vals = recall_score(
        y_true, y_pred, labels=labels, average=None, zero_division=0
    )

    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 6),
        "macro_precision": round(
            float(precision_score(y_true, y_pred, average="macro", zero_division=0)), 6
        ),
        "macro_recall": round(
            float(recall_score(y_true, y_pred, average="macro", zero_division=0)), 6
        ),
        "macro_f1": round(
            float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 6
        ),
        "per_class_f1": {
            CLASSES[i]: round(float(per_class_f1_vals[i]), 6) for i in range(4)
        },
        "per_class_precision": {
            CLASSES[i]: round(float(per_class_prec_vals[i]), 6) for i in range(4)
        },
        "per_class_recall": {
            CLASSES[i]: round(float(per_class_rec_vals[i]), 6) for i in range(4)
        },
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
    }


def measure_tfidf_serialized_bytes(
    vectorizer: TfidfVectorizer, classifier: LogisticRegression
) -> dict[str, int]:
    """Measure compressed joblib artifact sizes identically to backend/train.py."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        vec_path = tmp_path / "vectorizer.joblib"
        cls_path = tmp_path / "model.joblib"
        joblib.dump(vectorizer, vec_path, compress=3)
        joblib.dump(classifier, cls_path, compress=3)
        vec_bytes = vec_path.stat().st_size
        cls_bytes = cls_path.stat().st_size
    return {
        "vectorizer_bytes": vec_bytes,
        "classifier_bytes": cls_bytes,
        "total_bytes": vec_bytes + cls_bytes,
    }


def measure_tfidf_latency_ms(
    vectorizer: TfidfVectorizer,
    classifier: LogisticRegression,
    raw_texts: list[str],
    n_samples: int = 500,
    n_warmup: int = 50,
) -> dict[str, float]:
    """Benchmark single-sample CPU latency (preprocess -> TF-IDF -> predict_proba)."""
    warmup_texts = raw_texts[:n_warmup]
    bench_texts = raw_texts[:n_samples]

    for text in warmup_texts:
        cleaned = preprocess_text(text)
        vec = vectorizer.transform([cleaned])
        _ = classifier.predict_proba(vec)

    latencies_ms: list[float] = []
    for text in bench_texts:
        t0 = time.perf_counter()
        cleaned = preprocess_text(text)
        vec = vectorizer.transform([cleaned])
        _ = classifier.predict_proba(vec)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    arr = np.array(latencies_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(np.mean(arr)), 4),
        "median_ms": round(float(np.median(arr)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "n_samples": n_samples,
    }


def measure_neural_latency_ms(
    model: nn.Module,
    vocab: Vocabulary,
    max_len: int,
    raw_texts: list[str],
    n_samples: int = 500,
    n_warmup: int = 50,
) -> dict[str, float]:
    """Benchmark single-sample CPU latency (preprocess -> encode -> forward -> softmax)."""
    model.eval()
    warmup_texts = raw_texts[:n_warmup]
    bench_texts = raw_texts[:n_samples]

    with torch.no_grad():
        for text in warmup_texts:
            cleaned = preprocess_text(text)
            arr = vocab.encode(cleaned, max_len)
            tensor = torch.from_numpy(arr).unsqueeze(0)
            _ = torch.softmax(model(tensor), dim=1)

        latencies_ms: list[float] = []
        for text in bench_texts:
            t0 = time.perf_counter()
            cleaned = preprocess_text(text)
            arr = vocab.encode(cleaned, max_len)
            tensor = torch.from_numpy(arr).unsqueeze(0)
            _ = torch.softmax(model(tensor), dim=1)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    arr_ms = np.array(latencies_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(np.mean(arr_ms)), 4),
        "median_ms": round(float(np.median(arr_ms)), 4),
        "p95_ms": round(float(np.percentile(arr_ms, 95)), 4),
        "n_samples": n_samples,
    }


def train_and_eval_tfidf_lr(
    train_texts: list[str],
    train_labels: np.ndarray,
    val_texts: list[str],
    val_labels: np.ndarray,
    test_texts: list[str],
    test_labels: np.ndarray,
    max_features: int = DEFAULT_VOCAB_SIZE,
    c_val: float = 1.0,
) -> tuple[dict[str, Any], TfidfVectorizer, LogisticRegression, np.ndarray, np.ndarray]:
    """Fit TF-IDF + LogisticRegression and return summary metrics plus artifacts."""
    t0 = time.perf_counter()
    vectorizer = TfidfVectorizer(
        max_features=max_features,
        ngram_range=(1, 2),
        dtype=np.float32,
        sublinear_tf=True,
    )
    x_train = vectorizer.fit_transform(train_texts)
    classifier = LogisticRegression(
        max_iter=1000,
        C=c_val,
        random_state=RANDOM_SEED,
    )
    classifier.fit(x_train, train_labels)
    train_time_s = time.perf_counter() - t0

    x_val = vectorizer.transform(val_texts)
    x_test = vectorizer.transform(test_texts)

    train_pred = classifier.predict(x_train)
    val_pred = classifier.predict(x_val)
    test_pred = classifier.predict(x_test)
    test_probs = classifier.predict_proba(x_test)

    size_info = measure_tfidf_serialized_bytes(vectorizer, classifier)
    param_count = int(classifier.coef_.size + classifier.intercept_.size)
    val_metrics = compute_classification_metrics(val_labels, val_pred)
    test_metrics = compute_classification_metrics(test_labels, test_pred)

    summary = {
        "model_name": "TF-IDF + LogisticRegression",
        "train_samples": len(train_texts),
        "max_features": max_features,
        "actual_features": int(len(vectorizer.vocabulary_)),
        "parameter_count": param_count,
        "serialized_size_bytes": size_info["total_bytes"],
        "serialized_size_mb": round(size_info["total_bytes"] / (1024 * 1024), 4),
        "artifact_breakdown_bytes": size_info,
        "train_time_s": round(train_time_s, 4),
        "train_accuracy": round(float(accuracy_score(train_labels, train_pred)), 6),
        "val_accuracy": val_metrics["accuracy"],
        "val_macro_f1": val_metrics["macro_f1"],
        "test_metrics": test_metrics,
    }
    return summary, vectorizer, classifier, test_pred, test_probs


def evaluate_neural_split(
    model: nn.Module,
    loader: torch.utils.data.DataLoader,
    criterion: nn.Module,
) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate a neural classifier on a DataLoader and return loss, y_true, y_pred, probs."""
    model.eval()
    total_loss = 0.0
    total_items = 0
    all_targets: list[np.ndarray] = []
    all_preds: list[np.ndarray] = []
    all_probs: list[np.ndarray] = []

    with torch.no_grad():
        for xb, yb in loader:
            logits = model(xb)
            loss = criterion(logits, yb)
            bs = yb.size(0)
            total_loss += float(loss.item()) * bs
            total_items += bs

            probs = torch.softmax(logits, dim=1)
            preds = torch.argmax(probs, dim=1)
            all_targets.append((yb + 1).numpy())
            all_preds.append((preds + 1).numpy())
            all_probs.append(probs.numpy())

    y_true = np.concatenate(all_targets)
    y_pred = np.concatenate(all_preds)
    probs_arr = np.concatenate(all_probs, axis=0)
    avg_loss = total_loss / max(total_items, 1)
    return avg_loss, y_true, y_pred, probs_arr


def train_and_eval_neural(
    model_name: str,
    model: nn.Module,
    train_encoded: np.ndarray,
    train_labels: np.ndarray,
    val_encoded: np.ndarray,
    val_labels: np.ndarray,
    test_encoded: np.ndarray,
    test_labels: np.ndarray,
    epochs: int,
    lr: float = NEURAL_LR,
    grad_clip: float | None = None,
    batch_size: int = BATCH_SIZE,
    seed: int = RANDOM_SEED,
) -> tuple[dict[str, Any], nn.Module, np.ndarray, np.ndarray]:
    """Train a PyTorch model with CosineAnnealingLR and restore best val macro-F1 epoch."""
    set_deterministic(seed)
    val_loader = make_dataloader(val_encoded, val_labels, batch_size=512, shuffle=False)
    test_loader = make_dataloader(test_encoded, test_labels, batch_size=512, shuffle=False)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    criterion = nn.CrossEntropyLoss()

    best_val_f1 = -1.0
    best_epoch = 1
    best_state = copy.deepcopy(model.state_dict())
    history: list[dict[str, Any]] = []

    train_t0 = time.perf_counter()
    for epoch in range(1, epochs + 1):
        epoch_t0 = time.perf_counter()
        train_loader = make_dataloader(
            train_encoded,
            train_labels,
            batch_size=batch_size,
            shuffle=True,
            seed=seed + epoch,
        )

        model.train()
        running_loss = 0.0
        correct = 0
        total = 0

        for xb, yb in train_loader:
            optimizer.zero_grad()
            logits = model(xb)
            loss = criterion(logits, yb)
            loss.backward()
            if grad_clip is not None:
                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=grad_clip)
            optimizer.step()

            bs = yb.size(0)
            running_loss += float(loss.item()) * bs
            preds = torch.argmax(logits, dim=1)
            correct += int((preds == yb).sum().item())
            total += bs

        scheduler.step()

        train_loss = running_loss / max(total, 1)
        train_acc = correct / max(total, 1)

        val_loss, y_val_true, y_val_pred, _ = evaluate_neural_split(
            model, val_loader, criterion
        )
        val_acc = float(accuracy_score(y_val_true, y_val_pred))
        val_f1 = float(f1_score(y_val_true, y_val_pred, average="macro", zero_division=0))
        epoch_time = time.perf_counter() - epoch_t0

        if val_f1 > best_val_f1:
            best_val_f1 = val_f1
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())

        epoch_record = {
            "epoch": epoch,
            "train_loss": round(train_loss, 6),
            "val_loss": round(val_loss, 6),
            "train_acc": round(train_acc, 6),
            "val_acc": round(val_acc, 6),
            "val_f1": round(val_f1, 6),
            "lr": round(float(optimizer.param_groups[0]["lr"]), 8),
            "epoch_time_s": round(epoch_time, 3),
        }
        history.append(epoch_record)
        print(
            f"  [{model_name}] epoch {epoch}/{epochs} | "
            f"train_loss={train_loss:.4f} train_acc={train_acc:.4f} | "
            f"val_loss={val_loss:.4f} val_acc={val_acc:.4f} val_f1={val_f1:.4f} | "
            f"{epoch_time:.1f}s",
            flush=True,
        )

    total_train_time = time.perf_counter() - train_t0
    model.load_state_dict(best_state)

    _, y_val_true, y_val_pred, _ = evaluate_neural_split(model, val_loader, criterion)
    val_metrics = compute_classification_metrics(y_val_true, y_val_pred)

    _, y_test_true, y_test_pred, test_probs = evaluate_neural_split(
        model, test_loader, criterion
    )
    test_metrics = compute_classification_metrics(y_test_true, y_test_pred)

    size_bytes = estimate_serialized_size_bytes(model)
    param_count = count_trainable_parameters(model)

    summary = {
        "model_name": model_name,
        "epochs": epochs,
        "best_epoch": best_epoch,
        "best_val_f1": round(best_val_f1, 6),
        "val_accuracy": val_metrics["accuracy"],
        "val_macro_f1": val_metrics["macro_f1"],
        "parameter_count": param_count,
        "serialized_size_bytes": size_bytes,
        "serialized_size_mb": round(size_bytes / (1024 * 1024), 4),
        "train_time_s": round(total_train_time, 4),
        "history": history,
        "test_metrics": test_metrics,
    }
    return summary, model, y_test_pred, test_probs


def evaluate_production_model(bundle: AGNewsDataBundle) -> dict[str, Any]:
    """Load and evaluate the committed 120k production model from backend/models/."""
    vec_path = BACKEND_MODEL_DIR / "vectorizer.joblib"
    cls_path = BACKEND_MODEL_DIR / "model.joblib"
    metrics_path = BACKEND_MODEL_DIR / "metrics.json"

    vectorizer = joblib.load(vec_path)
    classifier = joblib.load(cls_path)
    prod_meta = json.loads(metrics_path.read_text(encoding="utf-8"))

    x_test = vectorizer.transform(bundle.test_texts)
    y_pred = classifier.predict(x_test)
    test_metrics = compute_classification_metrics(bundle.test_labels, y_pred)

    raw_test_texts = [
        f"{t} {d}" for t, d in zip(bundle.test_titles, bundle.test_descriptions)
    ]
    latency = measure_tfidf_latency_ms(vectorizer, classifier, raw_test_texts)

    total_bytes = vec_path.stat().st_size + cls_path.stat().st_size
    return {
        "model_name": "TF-IDF + LogisticRegression (Production 120k)",
        "train_samples": int(prod_meta.get("train_samples", 120_000)),
        "max_features": 15000,
        "actual_features": int(len(vectorizer.vocabulary_)),
        "parameter_count": int(classifier.coef_.size + classifier.intercept_.size),
        "serialized_size_bytes": total_bytes,
        "serialized_size_mb": round(total_bytes / (1024 * 1024), 4),
        "artifact_sizes_bytes": prod_meta.get("artifact_sizes_bytes", {}),
        "trained_at": prod_meta.get("trained_at"),
        "metrics_json_match": (
            test_metrics["accuracy"] == prod_meta["metrics"]["accuracy"]
            and test_metrics["macro_f1"] == prod_meta["metrics"]["macro_f1"]
            and test_metrics["confusion_matrix"] == prod_meta["metrics"]["confusion_matrix"]
        ),
        "test_metrics": test_metrics,
        "inference_latency_ms": latency,
    }


def extract_confusion_pairs(cm: list[list[int]]) -> list[dict[str, Any]]:
    """Return all off-diagonal confusion pairs sorted descending by error count."""
    pairs = []
    for i, true_name in enumerate(CLASSES):
        row_total = sum(cm[i])
        for j, pred_name in enumerate(CLASSES):
            if i == j:
                continue
            count = int(cm[i][j])
            pairs.append(
                {
                    "true_class": true_name,
                    "pred_class": pred_name,
                    "count": count,
                    "pct_of_true_class": round(100.0 * count / row_total, 2)
                    if row_total > 0
                    else 0.0,
                }
            )
    pairs.sort(key=lambda item: (-item["count"], item["true_class"], item["pred_class"]))
    return pairs


def build_error_analysis(
    bundle: AGNewsDataBundle,
    tfidf_pred: np.ndarray,
    tfidf_probs: np.ndarray,
    cnn_pred: np.ndarray,
    cnn_probs: np.ndarray,
    gru_pred: np.ndarray,
    gru_probs: np.ndarray,
    n_examples: int = 12,
) -> dict[str, Any]:
    """Extract confusion pairs, cross-model agreement, and 12 real misclassified headlines."""
    y_true = bundle.test_labels

    tfidf_ok = tfidf_pred == y_true
    cnn_ok = cnn_pred == y_true
    gru_ok = gru_pred == y_true

    agreement = {
        "total_test_samples": int(len(y_true)),
        "all_three_correct": int(np.sum(tfidf_ok & cnn_ok & gru_ok)),
        "all_three_wrong": int(np.sum(~tfidf_ok & ~cnn_ok & ~gru_ok)),
        "tfidf_wrong_both_neural_correct": int(np.sum(~tfidf_ok & cnn_ok & gru_ok)),
        "tfidf_wrong_cnn_only_correct": int(np.sum(~tfidf_ok & cnn_ok & ~gru_ok)),
        "tfidf_wrong_gru_only_correct": int(np.sum(~tfidf_ok & ~cnn_ok & gru_ok)),
        "tfidf_correct_both_neural_wrong": int(np.sum(tfidf_ok & ~cnn_ok & ~gru_ok)),
        "tfidf_correct_at_least_one_neural_wrong": int(
            np.sum(tfidf_ok & (~cnn_ok | ~gru_ok))
        ),
        "tfidf_total_errors": int(np.sum(~tfidf_ok)),
        "text_cnn_total_errors": int(np.sum(~cnn_ok)),
        "text_bigru_total_errors": int(np.sum(~gru_ok)),
    }

    # Deterministically sample 12 diverse real misclassified TF-IDF+LR examples:
    # 4 shared mistakes (all 3 wrong), 4 neural wins (both neural right),
    # 2 CNN-only wins, and 2 BiGRU-only wins, ordered by TF-IDF confidence descending
    # while diversifying true->pred confusion pairs.
    wrong_indices = np.where(~tfidf_ok)[0]
    buckets: dict[str, list[int]] = {
        "shared_mistake": [],
        "both_neural_win": [],
        "cnn_only_win": [],
        "bigru_only_win": [],
    }
    for idx in wrong_indices:
        c_ok = bool(cnn_ok[idx])
        g_ok = bool(gru_ok[idx])
        if not c_ok and not g_ok:
            buckets["shared_mistake"].append(int(idx))
        elif c_ok and g_ok:
            buckets["both_neural_win"].append(int(idx))
        elif c_ok and not g_ok:
            buckets["cnn_only_win"].append(int(idx))
        else:
            buckets["bigru_only_win"].append(int(idx))

    def select_diverse(indices: list[int], k: int) -> list[int]:
        ranked = sorted(
            indices,
            key=lambda i: (-float(tfidf_probs[i, tfidf_pred[i] - 1]), i),
        )
        chosen: list[int] = []
        seen_pairs: set[tuple[int, int]] = set()
        for i in ranked:
            pair = (int(y_true[i]), int(tfidf_pred[i]))
            if pair not in seen_pairs:
                chosen.append(i)
                seen_pairs.add(pair)
                if len(chosen) == k:
                    return chosen
        for i in ranked:
            if i not in chosen:
                chosen.append(i)
                if len(chosen) == k:
                    break
        return chosen

    selected_specs = [
        ("shared_mistake", select_diverse(buckets["shared_mistake"], 4)),
        ("both_neural_win", select_diverse(buckets["both_neural_win"], 4)),
        ("cnn_only_win", select_diverse(buckets["cnn_only_win"], 2)),
        ("bigru_only_win", select_diverse(buckets["bigru_only_win"], 2)),
    ]

    examples: list[dict[str, Any]] = []
    chosen_indices: set[int] = set()
    for bucket_name, idxs in selected_specs:
        for idx in idxs:
            chosen_indices.add(idx)
            t_label = int(y_true[idx])
            tf_label = int(tfidf_pred[idx])
            cnn_label = int(cnn_pred[idx])
            gru_label = int(gru_pred[idx])
            examples.append(
                {
                    "test_index": int(idx),
                    "error_bucket": bucket_name,
                    "title": bundle.test_titles[idx],
                    "description": bundle.test_descriptions[idx],
                    "cleaned_text": bundle.test_texts[idx],
                    "true_label": LABEL_MAPPING[t_label],
                    "tfidf_pred": LABEL_MAPPING[tf_label],
                    "tfidf_confidence": round(float(tfidf_probs[idx, tf_label - 1]), 4),
                    "tfidf_true_prob": round(float(tfidf_probs[idx, t_label - 1]), 4),
                    "text_cnn_pred": LABEL_MAPPING[cnn_label],
                    "text_cnn_confidence": round(float(cnn_probs[idx, cnn_label - 1]), 4),
                    "text_cnn_correct": bool(cnn_label == t_label),
                    "text_bigru_pred": LABEL_MAPPING[gru_label],
                    "text_bigru_confidence": round(float(gru_probs[idx, gru_label - 1]), 4),
                    "text_bigru_correct": bool(gru_label == t_label),
                }
            )

    if len(examples) < n_examples:
        for idx in wrong_indices:
            i = int(idx)
            if i in chosen_indices:
                continue
            chosen_indices.add(i)
            t_label = int(y_true[i])
            tf_label = int(tfidf_pred[i])
            cnn_label = int(cnn_pred[i])
            gru_label = int(gru_pred[i])
            examples.append(
                {
                    "test_index": i,
                    "error_bucket": "other_tfidf_error",
                    "title": bundle.test_titles[i],
                    "description": bundle.test_descriptions[i],
                    "cleaned_text": bundle.test_texts[i],
                    "true_label": LABEL_MAPPING[t_label],
                    "tfidf_pred": LABEL_MAPPING[tf_label],
                    "tfidf_confidence": round(float(tfidf_probs[i, tf_label - 1]), 4),
                    "tfidf_true_prob": round(float(tfidf_probs[i, t_label - 1]), 4),
                    "text_cnn_pred": LABEL_MAPPING[cnn_label],
                    "text_cnn_confidence": round(float(cnn_probs[i, cnn_label - 1]), 4),
                    "text_cnn_correct": bool(cnn_label == t_label),
                    "text_bigru_pred": LABEL_MAPPING[gru_label],
                    "text_bigru_confidence": round(float(gru_probs[i, gru_label - 1]), 4),
                    "text_bigru_correct": bool(gru_label == t_label),
                }
            )
            if len(examples) == n_examples:
                break

    examples = examples[:n_examples]
    return {
        "agreement_summary": agreement,
        "misclassified_examples": examples,
    }


def main() -> None:
    """Execute Studies A, B, C, and D and write reports/results.json."""
    suite_t0 = time.perf_counter()
    torch.set_num_threads(NUM_THREADS)
    set_deterministic(RANDOM_SEED)

    print("Loading official AG News dataset from /tmp/ag_news_cache/...", flush=True)
    bundle = load_datasets()
    raw_test_texts = [
        f"{t} {d}" for t, d in zip(bundle.test_titles, bundle.test_descriptions)
    ]

    dataset_stats = {
        "train_split_size": len(bundle.train_texts),
        "val_split_size": len(bundle.val_texts),
        "full_train_size": len(bundle.full_train_texts),
        "test_size": len(bundle.test_texts),
        "classes": CLASSES,
        "label_mapping": {str(k): v for k, v in LABEL_MAPPING.items()},
        "class_counts": {
            "train_108k": {
                CLASSES[i]: int(np.sum(bundle.train_labels == (i + 1)))
                for i in range(4)
            },
            "val_12k": {
                CLASSES[i]: int(np.sum(bundle.val_labels == (i + 1))) for i in range(4)
            },
            "test_7600": {
                CLASSES[i]: int(np.sum(bundle.test_labels == (i + 1)))
                for i in range(4)
            },
        },
        "token_length_stats": {
            "train_108k": compute_token_length_stats(bundle.train_texts),
            "val_12k": compute_token_length_stats(bundle.val_texts),
            "full_train_120k": compute_token_length_stats(bundle.full_train_texts),
            "test_7600": compute_token_length_stats(bundle.test_texts),
        },
    }

    print("\n=== Study A: Model Comparison ===", flush=True)
    prod_summary = evaluate_production_model(bundle)
    print(
        f"  [Production 120k TF-IDF+LR] test_acc={prod_summary['test_metrics']['accuracy']:.6f} "
        f"test_f1={prod_summary['test_metrics']['macro_f1']:.6f} "
        f"matches_metrics_json={prod_summary['metrics_json_match']}",
        flush=True,
    )

    tfidf_108k_summary, tfidf_vec, tfidf_cls, tfidf_pred, tfidf_probs = (
        train_and_eval_tfidf_lr(
            bundle.train_texts,
            bundle.train_labels,
            bundle.val_texts,
            bundle.val_labels,
            bundle.test_texts,
            bundle.test_labels,
            max_features=DEFAULT_VOCAB_SIZE,
        )
    )
    tfidf_108k_summary["inference_latency_ms"] = measure_tfidf_latency_ms(
        tfidf_vec, tfidf_cls, raw_test_texts
    )
    print(
        f"  [108k TF-IDF+LR] test_acc={tfidf_108k_summary['test_metrics']['accuracy']:.6f} "
        f"test_f1={tfidf_108k_summary['test_metrics']['macro_f1']:.6f} "
        f"train_time={tfidf_108k_summary['train_time_s']:.2f}s "
        f"latency={tfidf_108k_summary['inference_latency_ms']['mean_ms']:.3f}ms",
        flush=True,
    )

    vocab_15k = Vocabulary.build(bundle.train_texts, DEFAULT_VOCAB_SIZE)
    vocab_15k_json_bytes = len(json.dumps(vocab_15k.token_to_idx).encode("utf-8"))
    dataset_stats["unique_train_tokens_108k"] = vocab_15k.unique_train_tokens
    dataset_stats["total_train_tokens_108k"] = vocab_15k.total_train_tokens
    dataset_stats["vocab_15k_json_bytes"] = vocab_15k_json_bytes

    train_enc_128 = vocab_15k.encode_batch(bundle.train_texts, DEFAULT_MAX_LEN)
    val_enc_128 = vocab_15k.encode_batch(bundle.val_texts, DEFAULT_MAX_LEN)
    test_enc_128 = vocab_15k.encode_batch(bundle.test_texts, DEFAULT_MAX_LEN)

    cnn_model = TextCNN(vocab_size=len(vocab_15k))
    cnn_summary, cnn_model, cnn_pred, cnn_probs = train_and_eval_neural(
        model_name="TextCNN",
        model=cnn_model,
        train_encoded=train_enc_128,
        train_labels=bundle.train_labels,
        val_encoded=val_enc_128,
        val_labels=bundle.val_labels,
        test_encoded=test_enc_128,
        test_labels=bundle.test_labels,
        epochs=6,
        lr=NEURAL_LR,
        grad_clip=None,
    )
    cnn_summary["vocab_size"] = len(vocab_15k)
    cnn_summary["max_len"] = DEFAULT_MAX_LEN
    cnn_summary["oov_rate_test"] = round(vocab_15k.oov_rate(bundle.test_texts), 6)
    cnn_summary["inference_latency_ms"] = measure_neural_latency_ms(
        cnn_model, vocab_15k, DEFAULT_MAX_LEN, raw_test_texts
    )
    print(
        f"  [TextCNN] best_epoch={cnn_summary['best_epoch']} "
        f"test_acc={cnn_summary['test_metrics']['accuracy']:.6f} "
        f"test_f1={cnn_summary['test_metrics']['macro_f1']:.6f} "
        f"latency={cnn_summary['inference_latency_ms']['mean_ms']:.3f}ms",
        flush=True,
    )

    bigru_model = TextBiGRU(vocab_size=len(vocab_15k))
    bigru_summary, bigru_model, gru_pred, gru_probs = train_and_eval_neural(
        model_name="TextBiGRU",
        model=bigru_model,
        train_encoded=train_enc_128,
        train_labels=bundle.train_labels,
        val_encoded=val_enc_128,
        val_labels=bundle.val_labels,
        test_encoded=test_enc_128,
        test_labels=bundle.test_labels,
        epochs=5,
        lr=NEURAL_LR,
        grad_clip=1.0,
    )
    bigru_summary["vocab_size"] = len(vocab_15k)
    bigru_summary["max_len"] = DEFAULT_MAX_LEN
    bigru_summary["oov_rate_test"] = round(vocab_15k.oov_rate(bundle.test_texts), 6)
    bigru_summary["inference_latency_ms"] = measure_neural_latency_ms(
        bigru_model, vocab_15k, DEFAULT_MAX_LEN, raw_test_texts
    )
    print(
        f"  [TextBiGRU] best_epoch={bigru_summary['best_epoch']} "
        f"test_acc={bigru_summary['test_metrics']['accuracy']:.6f} "
        f"test_f1={bigru_summary['test_metrics']['macro_f1']:.6f} "
        f"latency={bigru_summary['inference_latency_ms']['mean_ms']:.3f}ms",
        flush=True,
    )

    print("\n=== Study B: Learning Curves ===", flush=True)
    sample_sizes = [2000, 5000, 15000, 30000, 60000, 108000]
    tfidf_learning_curve: list[dict[str, Any]] = []
    train_idx_all = np.arange(len(bundle.train_texts))
    for n_samples in sample_sizes:
        if n_samples < len(bundle.train_texts):
            sub_idx, _ = train_test_split(
                train_idx_all,
                train_size=n_samples,
                stratify=bundle.train_labels,
                random_state=RANDOM_SEED,
            )
            sub_texts = [bundle.train_texts[i] for i in sub_idx]
            sub_labels = bundle.train_labels[sub_idx]
        else:
            sub_texts = bundle.train_texts
            sub_labels = bundle.train_labels

        run_summary, _, _, _, _ = train_and_eval_tfidf_lr(
            sub_texts,
            sub_labels,
            bundle.val_texts,
            bundle.val_labels,
            bundle.test_texts,
            bundle.test_labels,
            max_features=DEFAULT_VOCAB_SIZE,
        )
        point = {
            "train_samples": n_samples,
            "train_acc": run_summary["train_accuracy"],
            "val_acc": run_summary["val_accuracy"],
            "test_acc": run_summary["test_metrics"]["accuracy"],
            "val_f1": run_summary["val_macro_f1"],
            "test_f1": run_summary["test_metrics"]["macro_f1"],
            "actual_features": run_summary["actual_features"],
            "train_time_s": run_summary["train_time_s"],
        }
        tfidf_learning_curve.append(point)
        print(
            f"  [TF-IDF+LR n={n_samples:>6d}] train_acc={point['train_acc']:.4f} "
            f"val_acc={point['val_acc']:.4f} test_acc={point['test_acc']:.4f} "
            f"test_f1={point['test_f1']:.4f}",
            flush=True,
        )

    print("\n=== Study C: Vocabulary Size & Sequence Length Sweeps ===", flush=True)
    vocab_sizes = [2000, 5000, 10000, 15000, 30000]
    vocab_sweep_tfidf: list[dict[str, Any]] = []
    vocab_sweep_cnn: list[dict[str, Any]] = []

    for v_size in vocab_sizes:
        tf_res, _, _, _, _ = train_and_eval_tfidf_lr(
            bundle.train_texts,
            bundle.train_labels,
            bundle.val_texts,
            bundle.val_labels,
            bundle.test_texts,
            bundle.test_labels,
            max_features=v_size,
        )
        tf_entry = {
            "vocab_size": v_size,
            "actual_features": tf_res["actual_features"],
            "parameter_count": tf_res["parameter_count"],
            "test_accuracy": tf_res["test_metrics"]["accuracy"],
            "test_macro_f1": tf_res["test_metrics"]["macro_f1"],
            "val_accuracy": tf_res["val_accuracy"],
            "val_macro_f1": tf_res["val_macro_f1"],
            "model_size_mb": tf_res["serialized_size_mb"],
            "train_time_s": tf_res["train_time_s"],
        }
        vocab_sweep_tfidf.append(tf_entry)
        print(
            f"  [Vocab Sweep TF-IDF v={v_size:>5d}] test_acc={tf_entry['test_accuracy']:.4f} "
            f"test_f1={tf_entry['test_macro_f1']:.4f} size={tf_entry['model_size_mb']:.4f}MB",
            flush=True,
        )

        vocab_v = Vocabulary.build(bundle.train_texts, v_size)
        tr_v = vocab_v.encode_batch(bundle.train_texts, DEFAULT_MAX_LEN)
        va_v = vocab_v.encode_batch(bundle.val_texts, DEFAULT_MAX_LEN)
        te_v = vocab_v.encode_batch(bundle.test_texts, DEFAULT_MAX_LEN)

        cnn_v = TextCNN(vocab_size=len(vocab_v))
        cnn_v_res, _, _, _ = train_and_eval_neural(
            model_name=f"TextCNN(vocab={v_size})",
            model=cnn_v,
            train_encoded=tr_v,
            train_labels=bundle.train_labels,
            val_encoded=va_v,
            val_labels=bundle.val_labels,
            test_encoded=te_v,
            test_labels=bundle.test_labels,
            epochs=4,
            lr=NEURAL_LR,
            grad_clip=None,
        )
        oov_train = vocab_v.oov_rate(bundle.train_texts)
        oov_test = vocab_v.oov_rate(bundle.test_texts)
        cnn_entry = {
            "vocab_size": v_size,
            "test_accuracy": cnn_v_res["test_metrics"]["accuracy"],
            "test_macro_f1": cnn_v_res["test_metrics"]["macro_f1"],
            "val_accuracy": cnn_v_res["val_accuracy"],
            "val_macro_f1": cnn_v_res["val_macro_f1"],
            "oov_rate_train": round(oov_train, 6),
            "oov_rate_test": round(oov_test, 6),
            "oov_pct_test": round(oov_test * 100.0, 2),
            "parameter_count": cnn_v_res["parameter_count"],
            "model_size_mb": cnn_v_res["serialized_size_mb"],
            "train_time_s": cnn_v_res["train_time_s"],
            "best_epoch": cnn_v_res["best_epoch"],
        }
        vocab_sweep_cnn.append(cnn_entry)
        print(
            f"  [Vocab Sweep TextCNN v={v_size:>5d}] test_acc={cnn_entry['test_accuracy']:.4f} "
            f"test_f1={cnn_entry['test_macro_f1']:.4f} oov={cnn_entry['oov_pct_test']:.2f}% "
            f"size={cnn_entry['model_size_mb']:.4f}MB",
            flush=True,
        )

    seq_lengths = [16, 32, 64, 128, 256]
    seq_len_sweep_cnn: list[dict[str, Any]] = []
    for max_len in seq_lengths:
        tr_l = vocab_15k.encode_batch(bundle.train_texts, max_len)
        va_l = vocab_15k.encode_batch(bundle.val_texts, max_len)
        te_l = vocab_15k.encode_batch(bundle.test_texts, max_len)

        cnn_l = TextCNN(vocab_size=len(vocab_15k))
        cnn_l_res, cnn_l_trained, _, _ = train_and_eval_neural(
            model_name=f"TextCNN(max_len={max_len})",
            model=cnn_l,
            train_encoded=tr_l,
            train_labels=bundle.train_labels,
            val_encoded=va_l,
            val_labels=bundle.val_labels,
            test_encoded=te_l,
            test_labels=bundle.test_labels,
            epochs=4,
            lr=NEURAL_LR,
            grad_clip=None,
        )
        lat_l = measure_neural_latency_ms(
            cnn_l_trained, vocab_15k, max_len, raw_test_texts
        )
        trunc_train = compute_truncation_rate(bundle.train_texts, max_len)
        trunc_test = compute_truncation_rate(bundle.test_texts, max_len)
        seq_entry = {
            "max_len": max_len,
            "test_accuracy": cnn_l_res["test_metrics"]["accuracy"],
            "test_macro_f1": cnn_l_res["test_metrics"]["macro_f1"],
            "val_accuracy": cnn_l_res["val_accuracy"],
            "val_macro_f1": cnn_l_res["val_macro_f1"],
            "truncation_rate_train": round(trunc_train, 6),
            "truncation_rate_test": round(trunc_test, 6),
            "truncation_pct_test": round(trunc_test * 100.0, 2),
            "avg_latency_ms": lat_l["mean_ms"],
            "median_latency_ms": lat_l["median_ms"],
            "p95_latency_ms": lat_l["p95_ms"],
            "train_time_s": cnn_l_res["train_time_s"],
            "best_epoch": cnn_l_res["best_epoch"],
        }
        seq_len_sweep_cnn.append(seq_entry)
        print(
            f"  [Seq Sweep TextCNN L={max_len:>3d}] test_acc={seq_entry['test_accuracy']:.4f} "
            f"test_f1={seq_entry['test_macro_f1']:.4f} trunc={seq_entry['truncation_pct_test']:.2f}% "
            f"lat={seq_entry['avg_latency_ms']:.3f}ms",
            flush=True,
        )

    print("\n=== Study D: Error Analysis ===", flush=True)
    error_analysis = build_error_analysis(
        bundle=bundle,
        tfidf_pred=tfidf_pred,
        tfidf_probs=tfidf_probs,
        cnn_pred=cnn_pred,
        cnn_probs=cnn_probs,
        gru_pred=gru_pred,
        gru_probs=gru_probs,
        n_examples=12,
    )
    error_analysis["confusion_pairs"] = {
        "tfidf_lr_108k": extract_confusion_pairs(
            tfidf_108k_summary["test_metrics"]["confusion_matrix"]
        ),
        "tfidf_lr_prod_120k": extract_confusion_pairs(
            prod_summary["test_metrics"]["confusion_matrix"]
        ),
        "text_cnn": extract_confusion_pairs(
            cnn_summary["test_metrics"]["confusion_matrix"]
        ),
        "text_bigru": extract_confusion_pairs(
            bigru_summary["test_metrics"]["confusion_matrix"]
        ),
    }

    total_suite_time_s = time.perf_counter() - suite_t0
    results = {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_runtime_s": round(total_suite_time_s, 2),
            "torch_version": torch.__version__,
            "torch_num_threads": NUM_THREADS,
            "random_seed": RANDOM_SEED,
            "device": "cpu",
            "batch_size": BATCH_SIZE,
            "neural_lr": NEURAL_LR,
        },
        "dataset_stats": dataset_stats,
        "study_a_model_comparison": {
            "tfidf_lr_prod_120k": prod_summary,
            "tfidf_lr_108k": tfidf_108k_summary,
            "text_cnn": cnn_summary,
            "text_bigru": bigru_summary,
        },
        "study_b_learning_curves": {
            "text_cnn_epochs": cnn_summary["history"],
            "text_bigru_epochs": bigru_summary["history"],
            "tfidf_lr_sample_sizes": tfidf_learning_curve,
        },
        "study_c_ablation_sweeps": {
            "vocab_size_tfidf_lr": vocab_sweep_tfidf,
            "vocab_size_text_cnn": vocab_sweep_cnn,
            "seq_length_text_cnn": seq_len_sweep_cnn,
        },
        "study_d_error_analysis": error_analysis,
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nSaved complete benchmark results to {RESULTS_PATH} "
        f"(total runtime: {total_suite_time_s:.1f}s)",
        flush=True,
    )


if __name__ == "__main__":
    main()
