"""AWS Lambda ASGI entrypoint for the AG News Classifier FastAPI backend."""

from __future__ import annotations

import logging
import os
from typing import Any

from mangum import Mangum

from app.batch_store import create_batch_store
from app.main import app
from app.model_service import ModelNotLoadedError, ModelService


def _configure_lambda_logging() -> None:
    """Ensure application and structured access logs appear cleanly in CloudWatch Logs."""
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO"
    level = getattr(logging, level_name, logging.INFO)
    logging.getLogger().setLevel(level)
    logging.getLogger("app").setLevel(level)
    logging.getLogger("ag_news").setLevel(level)


def _ensure_warm_state() -> None:
    """Initialize model and batch store once per Lambda container (not per request)."""
    if getattr(app.state, "model_service", None) is None:
        service = ModelService()
        try:
            service.load()
            logging.getLogger(__name__).info(
                "Loaded AG News model version %s from %s",
                service.model_version,
                service.model_dir,
            )
        except ModelNotLoadedError as exc:
            logging.getLogger(__name__).error(
                "Model artifacts unavailable at cold start: %s", exc
            )
        app.state.model_service = service

    if getattr(app.state, "batch_store", None) is None:
        app.state.batch_store = create_batch_store()


_configure_lambda_logging()
_ensure_warm_state()

# lifespan="off" keeps preloaded ML artifacts warm in memory across requests (~3ms vs ~180ms).
_mangum_handler = Mangum(app, lifespan="off")


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """AWS Lambda Function URL entrypoint."""
    _ensure_warm_state()
    return _mangum_handler(event, context)
