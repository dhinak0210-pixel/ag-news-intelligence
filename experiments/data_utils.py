"""Dataset downloading, exact preprocessing parity, splits, and sequence encoding for AG News."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import html
from pathlib import Path
import re
from typing import Sequence
import urllib.request

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
import torch
from torch.utils.data import DataLoader, Dataset

TRAIN_URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/train.csv"
)
TEST_URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/master/data/ag_news_csv/test.csv"
)

CACHE_DIR = Path("/tmp/ag_news_cache")
EXPECTED_TRAIN_ROWS = 120_000
EXPECTED_TEST_ROWS = 7_600
VAL_SIZE = 12_000
RANDOM_SEED = 42

CLASSES: list[str] = ["World", "Sports", "Business", "Sci/Tech"]
LABEL_MAPPING: dict[int, str] = {1: "World", 2: "Sports", 3: "Business", 4: "Sci/Tech"}

PAD_TOKEN = "<pad>"
UNK_TOKEN = "<unk>"
PAD_IDX = 0
UNK_IDX = 1

_BARE_NUMERIC_ENTITY_RE = re.compile(r"(?<!&)#(\d+);")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_NON_WORD_RE = re.compile(r"[^\w\s]|_")
_WHITESPACE_RE = re.compile(r"\s+")


def preprocess_text(text: str) -> str:
    """Clean and normalize raw news headline/article text identically to backend/train.py."""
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
    """Download a dataset file to a temporary cache path."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ag-news-classifier-research/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        destination.write_bytes(response.read())


def ensure_ag_news_csvs(cache_dir: Path = CACHE_DIR) -> tuple[Path, Path]:
    """Ensure official AG News train.csv and test.csv exist in /tmp/ag_news_cache/."""
    train_csv = cache_dir / "train.csv"
    test_csv = cache_dir / "test.csv"

    if not train_csv.is_file() or train_csv.stat().st_size == 0:
        download_file(TRAIN_URL, train_csv)
    if not test_csv.is_file() or test_csv.stat().st_size == 0:
        download_file(TEST_URL, test_csv)

    return train_csv, test_csv


def load_ag_news_split(
    csv_path: Path, expected_rows: int
) -> tuple[list[str], list[str], list[str], np.ndarray]:
    """Load an AG News CSV split, validate schema/counts, and return cleaned and raw fields."""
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

    titles = df["title"].tolist()
    descriptions = df["description"].tolist()
    combined = (df["title"] + " " + df["description"]).tolist()
    cleaned_texts = [preprocess_text(item) for item in combined]
    return cleaned_texts, titles, descriptions, labels


@dataclass
class AGNewsDataBundle:
    """Container holding deterministic train/val/test splits and raw test metadata."""

    train_texts: list[str]
    train_labels: np.ndarray
    val_texts: list[str]
    val_labels: np.ndarray
    test_texts: list[str]
    test_labels: np.ndarray
    test_titles: list[str]
    test_descriptions: list[str]
    full_train_texts: list[str]
    full_train_labels: np.ndarray


def load_datasets(
    cache_dir: Path = CACHE_DIR,
    val_size: int = VAL_SIZE,
    random_state: int = RANDOM_SEED,
) -> AGNewsDataBundle:
    """Download/load AG News and create deterministic 108k/12k stratified train/val split."""
    train_csv, test_csv = ensure_ag_news_csvs(cache_dir)
    full_train_texts, _, _, full_train_labels = load_ag_news_split(
        train_csv, EXPECTED_TRAIN_ROWS
    )
    test_texts, test_titles, test_descriptions, test_labels = load_ag_news_split(
        test_csv, EXPECTED_TEST_ROWS
    )

    indices = np.arange(len(full_train_texts))
    train_idx, val_idx = train_test_split(
        indices,
        test_size=val_size,
        stratify=full_train_labels,
        random_state=random_state,
    )

    train_texts = [full_train_texts[i] for i in train_idx]
    train_labels = full_train_labels[train_idx]
    val_texts = [full_train_texts[i] for i in val_idx]
    val_labels = full_train_labels[val_idx]

    return AGNewsDataBundle(
        train_texts=train_texts,
        train_labels=train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        test_texts=test_texts,
        test_labels=test_labels,
        test_titles=test_titles,
        test_descriptions=test_descriptions,
        full_train_texts=full_train_texts,
        full_train_labels=full_train_labels,
    )


def compute_token_length_stats(texts: Sequence[str]) -> dict[str, float | int]:
    """Compute whitespace-tokenized length summary statistics across a text collection."""
    lengths = np.array([len(text.split()) for text in texts], dtype=np.int64)
    return {
        "count": int(len(lengths)),
        "empty_count": int(np.sum(lengths == 0)),
        "mean": round(float(np.mean(lengths)), 4),
        "std": round(float(np.std(lengths)), 4),
        "min": int(np.min(lengths)),
        "median": round(float(np.median(lengths)), 4),
        "p90": round(float(np.percentile(lengths, 90)), 4),
        "p95": round(float(np.percentile(lengths, 95)), 4),
        "p99": round(float(np.percentile(lengths, 99)), 4),
        "max": int(np.max(lengths)),
    }


def compute_truncation_rate(texts: Sequence[str], max_len: int) -> float:
    """Return the fraction (0.0-1.0) of documents exceeding max_len tokens."""
    if not texts:
        return 0.0
    truncated = sum(1 for text in texts if len(text.split()) > max_len)
    return float(truncated / len(texts))


class Vocabulary:
    """Frequency-capped token vocabulary with <pad>=0 and <unk>=1."""

    def __init__(
        self,
        token_to_idx: dict[str, int],
        idx_to_token: list[str],
        total_train_tokens: int,
        unique_train_tokens: int,
    ) -> None:
        self.token_to_idx = token_to_idx
        self.idx_to_token = idx_to_token
        self.total_train_tokens = total_train_tokens
        self.unique_train_tokens = unique_train_tokens

    def __len__(self) -> int:
        return len(self.idx_to_token)

    @classmethod
    def build(cls, texts: Sequence[str], max_size: int) -> Vocabulary:
        """Build vocabulary from training texts keeping top (max_size - 2) tokens."""
        if max_size < 2:
            raise ValueError(f"max_size must be >= 2, got {max_size}")

        counts: Counter[str] = Counter()
        total_tokens = 0
        for text in texts:
            tokens = text.split()
            counts.update(tokens)
            total_tokens += len(tokens)

        sorted_tokens = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        kept = [tok for tok, _ in sorted_tokens[: max_size - 2]]

        idx_to_token = [PAD_TOKEN, UNK_TOKEN, *kept]
        token_to_idx = {tok: idx for idx, tok in enumerate(idx_to_token)}
        return cls(
            token_to_idx=token_to_idx,
            idx_to_token=idx_to_token,
            total_train_tokens=total_tokens,
            unique_train_tokens=len(counts),
        )

    def encode(self, text: str, max_len: int) -> np.ndarray:
        """Encode a single preprocessed text into a fixed-length padded int64 array."""
        arr = np.zeros(max_len, dtype=np.int64)
        tokens = text.split()[:max_len]
        mapping = self.token_to_idx
        for idx, tok in enumerate(tokens):
            arr[idx] = mapping.get(tok, UNK_IDX)
        return arr

    def encode_batch(self, texts: Sequence[str], max_len: int) -> np.ndarray:
        """Encode a sequence of preprocessed texts into shape (N, max_len) int64 array."""
        encoded = np.zeros((len(texts), max_len), dtype=np.int64)
        mapping = self.token_to_idx
        for row_idx, text in enumerate(texts):
            tokens = text.split()[:max_len]
            for col_idx, tok in enumerate(tokens):
                encoded[row_idx, col_idx] = mapping.get(tok, UNK_IDX)
        return encoded

    def oov_rate(self, texts: Sequence[str]) -> float:
        """Compute token-level out-of-vocabulary rate (<unk> fraction) over texts."""
        total = 0
        oov = 0
        mapping = self.token_to_idx
        for text in texts:
            tokens = text.split()
            total += len(tokens)
            for tok in tokens:
                if tok not in mapping:
                    oov += 1
        return float(oov / total) if total > 0 else 0.0


class AGNewsSequenceDataset(Dataset):
    """PyTorch Dataset wrapping pre-encoded token IDs and 0-indexed class targets."""

    def __init__(self, encoded_x: np.ndarray, labels_1_to_4: np.ndarray) -> None:
        self.x = torch.from_numpy(encoded_x).long()
        self.y = torch.from_numpy(labels_1_to_4 - 1).long()

    def __len__(self) -> int:
        return int(self.x.size(0))

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, torch.Tensor]:
        return self.x[idx], self.y[idx]


def make_dataloader(
    encoded_x: np.ndarray,
    labels_1_to_4: np.ndarray,
    batch_size: int = 256,
    shuffle: bool = False,
    seed: int = RANDOM_SEED,
) -> DataLoader:
    """Create a deterministic DataLoader for sequence classification."""
    dataset = AGNewsSequenceDataset(encoded_x, labels_1_to_4)
    generator = None
    if shuffle:
        generator = torch.Generator()
        generator.manual_seed(seed)
    return DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        generator=generator,
        num_workers=0,
        pin_memory=False,
    )
