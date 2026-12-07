# ADR-002: Ship Float32 TF-IDF + LogisticRegression as the Production Model

- **Status:** Accepted  
- **Date:** 2026-12-05

## Context
We benchmarked classical sparse linear models against from-scratch PyTorch neural baselines (**`TextCNN`** and **`TextBiGRU`**) on the official AG News dataset (`120,000` train / `7,600` held-out test headlines across 4 balanced classes).

## Decision
Deploy serialized `float32` `TfidfVectorizer` (`15,000` 1–2 gram features) + `LogisticRegression` (`C=1.0`, `backend/models/`) as the active production model, while exposing a reproducible `ml/` training + MLflow + promotion pipeline for future candidate models (such as `25k` features / `C=1.2`).

## Empirical Evidence (`reports/MODEL_REPORT.md` & `ml.training.train`)
- **Held-out Accuracy & Macro-F1 (7,600 test set):**
  - Production `TF-IDF + LR` (`120k`): **`91.33%`** (`0.9131` Macro-F1)
  - Controlled `TF-IDF + LR` (`108k`): **`91.30%`** (`0.9129` Macro-F1) in `17.11s` CPU train time
  - Enhanced Candidate `1.2.0-25k` (`108k`, `25k` features, `C=1.2`): **`91.63%`** (`0.9162` Macro-F1)
  - `TextCNN` (`6` epochs): `90.51%` (`185.12s` train time)
  - `TextBiGRU` (`5` epochs): `90.41%` (`723.83s` train time)
- **Footprint & Runtime Memory:** `0.38 MB` serialized (`396,412 B`), allowing the running FastAPI API container to operate at **`114.8 MiB` RSS** without PyTorch CPU dependencies (`docker stats`), fitting comfortably inside Render's 512 MB Free Tier and 0.25 vCPU / 512 MiB AWS Fargate tasks.
- **Latency:** Sub-millisecond model scoring (`0.64–0.72 ms` model p95) and **`3.75 ms`–`78.08 ms` end-to-end HTTP p95** across 5–50 VUs under `k6` load testing.

## Consequences
- **Positive:** Highest accuracy/cost efficiency, instant container cold starts, and `1,000`-headline async batch throughput under 1 second.
- **Negative:** Vocabulary is fixed at train time; mitigated by `ml/monitoring/drift.py` tracking input OOV ratio alongside prediction PSI/TVD.
