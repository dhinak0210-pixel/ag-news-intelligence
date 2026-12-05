"""Reproducible candidate model training with MLflow tracking and optional S3 upload."""

from ml.training.train import (
    configure_mlflow_tracking,
    train_candidate,
    upload_candidate_artifacts_to_s3,
)

__all__ = [
    "configure_mlflow_tracking",
    "train_candidate",
    "upload_candidate_artifacts_to_s3",
]
