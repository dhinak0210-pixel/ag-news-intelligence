"""Model inference and batch job processing logic for the AG News worker."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

import joblib

EXPECTED_CLASSES: tuple[str, ...] = ("World", "Sports", "Business", "Sci/Tech")
MAX_RECEIVE_COUNT = 3

_BARE_NUMERIC_ENTITY_RE = re.compile(r"(?<!&)#(\d+);")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_NON_WORD_RE = re.compile(r"[^\w\s]|_")
_WHITESPACE_RE = re.compile(r"\s+")


class ModelNotLoadedError(RuntimeError):
    """Raised when model artifacts are missing, invalid, or not yet loaded."""


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with Z suffix."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON to target_path via a same-directory temporary file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.stem}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def preprocess_text(text: str) -> str:
    """Clean and normalize raw news headline text identically to training."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)

    # AG News CSV encodes line breaks as literal backslashes between words.
    text = text.replace("\\", " ")
    # Repair numeric HTML entities missing a leading ampersand (e.g. '#39;').
    text = _BARE_NUMERIC_ENTITY_RE.sub(r"&#\1;", text)
    text = html.unescape(text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = text.lower()
    text = _URL_RE.sub(" ", text)
    text = _NON_WORD_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def resolve_model_dir(model_dir: Path | str | None = None) -> Path:
    """Resolve model directory across explicit arg, MODEL_DIR, /app/models, or backend/models."""
    if model_dir is not None:
        return Path(model_dir)

    env_dir = os.getenv("MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir)

    container_models = Path(__file__).resolve().parents[1] / "models"
    if container_models.is_dir():
        return container_models

    repo_models = Path(__file__).resolve().parents[2] / "backend" / "models"
    if repo_models.is_dir():
        return repo_models

    return container_models


class ModelService:
    """Manages loading TF-IDF/LogisticRegression artifacts and running single or batch inference."""

    def __init__(self, model_dir: Path | str | None = None) -> None:
        self.model_dir = resolve_model_dir(model_dir)
        self._vectorizer: Any = None
        self._model: Any = None
        self._metadata: dict[str, Any] = {}
        self._label_mapping: dict[str, str] = {}
        self._loaded: bool = False

    @property
    def is_loaded(self) -> bool:
        """Return True when vectorizer, classifier, and metadata are loaded."""
        return self._loaded

    @property
    def model_version(self) -> str | None:
        """Return the loaded model version string, or None if unavailable."""
        return self._metadata.get("model_version") if self._loaded else None

    @property
    def model_type(self) -> str | None:
        """Return the loaded model architecture string, or None if unavailable."""
        return self._metadata.get("model_type") if self._loaded else None

    @property
    def classes(self) -> list[str]:
        """Return ordered class labels for the loaded model."""
        if not self._loaded:
            return []
        return list(self._metadata.get("classes", EXPECTED_CLASSES))

    def _reset(self) -> None:
        self._vectorizer = None
        self._model = None
        self._metadata = {}
        self._label_mapping = {}
        self._loaded = False

    def load(self) -> None:
        """Load vectorizer, classifier, and metrics metadata from disk."""
        self._reset()

        required_files = {
            "vectorizer": self.model_dir / "vectorizer.joblib",
            "model": self.model_dir / "model.joblib",
            "metrics": self.model_dir / "metrics.json",
        }
        missing = [
            path.name for path in required_files.values() if not path.is_file()
        ]
        if missing:
            raise ModelNotLoadedError(
                f"Missing model artifact(s) in '{self.model_dir}': {', '.join(missing)}"
            )

        try:
            metadata = json.loads(required_files["metrics"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelNotLoadedError(
                f"Failed to read metrics metadata from '{required_files['metrics']}': {exc}"
            ) from exc

        if not isinstance(metadata, dict) or "label_mapping" not in metadata:
            raise ModelNotLoadedError(
                f"Invalid metrics metadata in '{required_files['metrics']}'."
            )

        try:
            vectorizer = joblib.load(required_files["vectorizer"])
            model = joblib.load(required_files["model"])
        except Exception as exc:
            raise ModelNotLoadedError(
                f"Failed to load serialized model artifacts from '{self.model_dir}': {exc}"
            ) from exc

        label_mapping = {str(k): str(v) for k, v in metadata["label_mapping"].items()}
        model_classes = [str(int(cls_id)) for cls_id in model.classes_]
        unmapped = [cls_id for cls_id in model_classes if cls_id not in label_mapping]
        if unmapped:
            raise ModelNotLoadedError(
                f"Model class IDs {unmapped} missing from label_mapping in metrics.json."
            )

        self._vectorizer = vectorizer
        self._model = model
        self._metadata = metadata
        self._label_mapping = label_mapping
        self._loaded = True

    def _format_prediction(self, headline: str, raw_probs: Any) -> dict[str, Any]:
        raw_by_label: dict[str, float] = {}
        for cls_id, prob in zip(self._model.classes_, raw_probs):
            label = self._label_mapping[str(int(cls_id))]
            raw_by_label[label] = float(prob)

        ordered_labels = self.classes or list(EXPECTED_CLASSES)
        probabilities = {
            label: round(raw_by_label.get(label, 0.0), 6) for label in ordered_labels
        }
        predicted_category = max(
            ordered_labels,
            key=lambda label: (probabilities[label], raw_by_label.get(label, 0.0)),
        )
        confidence = probabilities[predicted_category]

        return {
            "headline": headline,
            "predicted_category": predicted_category,
            "confidence": confidence,
            "probabilities": probabilities,
            "model_version": str(self.model_version or "unknown"),
        }

    def predict(self, headline: str) -> dict[str, Any]:
        """Classify a single news headline."""
        return self.predict_batch([headline])[0]

    def predict_batch(self, headlines: Sequence[str]) -> list[dict[str, Any]]:
        """Classify a batch of news headlines with vectorized TF-IDF transformation."""
        if not self._loaded or self._vectorizer is None or self._model is None:
            raise ModelNotLoadedError("Model artifacts are not loaded.")

        headline_list = list(headlines)
        if not headline_list:
            return []

        cleaned_list = [preprocess_text(item) for item in headline_list]
        features = self._vectorizer.transform(cleaned_list)
        probs_matrix = self._model.predict_proba(features)

        return [
            self._format_prediction(headline, raw_probs)
            for headline, raw_probs in zip(headline_list, probs_matrix)
        ]


class BatchProcessor:
    """Executes inference over a batch of headlines and computes category distributions."""

    def __init__(self, model_service: ModelService) -> None:
        self.model_service = model_service

    def process(self, *, job_id: str, headlines: Sequence[str]) -> dict[str, Any]:
        """Run model inference for all headlines and assemble the result payload."""
        results = self.model_service.predict_batch(headlines)
        ordered_labels = self.model_service.classes or list(EXPECTED_CLASSES)
        category_counts: dict[str, int] = {label: 0 for label in ordered_labels}
        for item in results:
            category = item["predicted_category"]
            category_counts[category] = category_counts.get(category, 0) + 1

        return {
            "job_id": job_id,
            "model_version": str(self.model_service.model_version or "unknown"),
            "category_counts": category_counts,
            "results": results,
            "completed_at": utc_now_iso(),
        }
