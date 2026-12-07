"""Model loading, text preprocessing, and inference service for AG News."""

from __future__ import annotations

from collections.abc import Sequence
import html
import json
import os
from pathlib import Path
import re
from typing import Any

import joblib

EXPECTED_CLASSES: tuple[str, ...] = ("World", "Sports", "Business", "Sci/Tech")
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[1] / "models"

_BARE_NUMERIC_ENTITY_RE = re.compile(r"(?<!&)#(\d+);")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_NON_WORD_RE = re.compile(r"[^\w\s]|_")
_WHITESPACE_RE = re.compile(r"\s+")


class ModelNotLoadedError(RuntimeError):
    """Raised when model artifacts are missing, invalid, or not yet loaded."""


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
    """Resolve the directory holding trained model artifacts."""
    if model_dir is not None:
        return Path(model_dir)
    env_dir = os.getenv("MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return DEFAULT_MODEL_DIR


class ModelService:
    """Manages loading TF-IDF/LogisticRegression artifacts and running inference."""

    def __init__(self, model_dir: Path | str | None = None) -> None:
        """Initialize service pointing to the configured model directory."""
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

    @property
    def metrics(self) -> dict[str, Any]:
        """Return evaluation metrics dictionary from metrics.json."""
        if not self._loaded:
            return {}
        return dict(self._metadata.get("metrics", {}))

    def _reset(self) -> None:
        """Clear loaded artifacts and metadata."""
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
        """Format raw model probability vector into a validated prediction payload."""
        raw_by_label: dict[str, float] = {}
        for cls_id, prob in zip(self._model.classes_, raw_probs):
            label = self._label_mapping[str(int(cls_id))]
            raw_by_label[label] = float(prob)

        ordered_labels = self.classes or list(EXPECTED_CLASSES)
        probabilities = {
            label: round(raw_by_label.get(label, 0.0), 6) for label in ordered_labels
        }

        # Derive predicted_category and confidence from the same rounded probabilities
        # while breaking any rounding tie using the unrounded score.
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
        """Classify a single news headline and return category and class probabilities."""
        return self.predict_batch([headline])[0]

    def predict_batch(self, headlines: Sequence[str]) -> list[dict[str, Any]]:
        """Classify a sequence of headlines with a single vectorized TF-IDF pass."""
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

    def health_status(self) -> dict[str, Any]:
        """Return a structured summary of model load status and evaluation metrics."""
        if not self._loaded:
            return {
                "status": "degraded",
                "model_loaded": False,
                "model_version": None,
                "model_type": None,
                "classes": [],
                "metrics": {},
            }

        return {
            "status": "healthy",
            "model_loaded": True,
            "model_version": self.model_version,
            "model_type": self.model_type,
            "classes": self.classes,
            "metrics": self.metrics,
        }
