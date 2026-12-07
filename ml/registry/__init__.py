"""Candidate vs production promotion gate and manifest management."""

from ml.registry.promote import (
    evaluate_promotion_gate,
    extract_gate_metrics,
    load_production_baseline,
    promote_candidate,
)

__all__ = [
    "evaluate_promotion_gate",
    "extract_gate_metrics",
    "load_production_baseline",
    "promote_candidate",
]
