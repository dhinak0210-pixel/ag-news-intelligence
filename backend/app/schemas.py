"""Pydantic v2 request and response schemas for the AG News API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PredictRequest(BaseModel):
    """Request payload for classifying a news headline."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {"headline": "Apple unveils new M4 chip with faster neural engine"}
            ]
        },
    )

    headline: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="News headline text to classify into World, Sports, Business, or Sci/Tech.",
    )


class PredictResponse(BaseModel):
    """Response payload returning the predicted category and class probabilities."""

    model_config = ConfigDict(protected_namespaces=())

    headline: str
    predicted_category: str
    confidence: float
    probabilities: dict[str, float]
    model_version: str


class HealthResponse(BaseModel):
    """Response payload describing service health, model state, and metrics."""

    model_config = ConfigDict(protected_namespaces=())

    status: str
    model_loaded: bool
    model_version: str | None = None
    model_type: str | None = None
    classes: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
