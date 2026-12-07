"""Deprecated training entrypoint delegating to canonical `ml.training.train`.

Kept solely as a lightweight backward-compatible shim (`backend/train.py` and
`backend.train.preprocess_text`). Use `python -m ml.training.train` for all new
training, evaluation, MLflow logging, and promotion-gated workflows.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import sys
import warnings

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.model_service import (  # noqa: E402
    DEFAULT_MODEL_DIR as MODEL_DIR,
    EXPECTED_CLASSES,
    preprocess_text,
)

CLASSES = list(EXPECTED_CLASSES)
LABEL_MAPPING = {1: "World", 2: "Sports", 3: "Business", 4: "Sci/Tech"}


def _warn_deprecated() -> None:
    warnings.warn(
        "backend/train.py is deprecated; run 'python -m ml.training.train' instead.",
        DeprecationWarning,
        stacklevel=2,
    )


def train_and_evaluate(
    model_dir: Path = MODEL_DIR,
    *,
    train_csv: Path | None = None,
    test_csv: Path | None = None,
    download_if_missing: bool = True,
    log_mlflow: bool = False,
) -> dict:
    """Delegate baseline full-dataset training to canonical `ml.training.train`."""
    _warn_deprecated()
    from ml.config import TrainingConfig  # noqa: E402
    from ml.training.train import train_candidate  # noqa: E402

    cfg = TrainingConfig(val_size=0, model_version="1.0.0")
    result = train_candidate(
        config=cfg,
        output_dir=Path(model_dir),
        train_csv=train_csv,
        test_csv=test_csv,
        expected_train_rows=120_000 if train_csv is None else None,
        expected_test_rows=7_600 if test_csv is None else None,
        download_if_missing=download_if_missing,
        log_mlflow=log_mlflow,
        s3_bucket="",
        allow_production_write=True,
        save_eval_report=False,
    )
    return result["metrics"]


def main(argv: Sequence[str] | None = None) -> int:
    """Forward CLI invocations directly to canonical `ml.training.train.main`."""
    _warn_deprecated()
    print(
        "Notice: backend/train.py is deprecated; forwarding to 'python -m ml.training.train'.",
        file=sys.stderr,
    )
    from ml.training.train import main as canonical_main  # noqa: E402

    arg_list = list(argv) if argv is not None else sys.argv[1:]
    if not arg_list:
        train_and_evaluate()
        return 0
    return canonical_main(arg_list)


__all__ = ["CLASSES", "LABEL_MAPPING", "MODEL_DIR", "preprocess_text", "train_and_evaluate", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
