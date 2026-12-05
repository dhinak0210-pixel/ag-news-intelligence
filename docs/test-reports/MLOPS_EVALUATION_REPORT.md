# Phase 4 & 6 MLOps Training, Promotion Gate & Drift Evaluation Report

**Execution Date:** `2026-12-05`  
**Dataset:** Official AG News (`120,000` train / `7,600` held-out test across 4 balanced classes)  
**MLflow Tracking Backend:** Local SQLite store (`sqlite:///.../ml/mlruns.db`)

---

## 1. Candidate vs. Production Evaluation & Promotion Gate Runs

| Model Run | Train Split | Features / `C` | Holdout Accuracy | Macro Precision | Macro Recall | Macro F1 | p95 Inference Latency | Artifact Size | Promotion Gate vs. `1.0.0` (`backend/models/`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Production Baseline `1.0.0`** | `120,000` | `15,000` / `1.0` | `0.913289` (`91.33%`) | `0.913202` | `0.913289` | `0.913144` | `0.5652 ms` | `396,412 B` | Active Production (`backend/models/`) |
| **Candidate `1.1.0-c1`** (MLflow Run `0a11d6f285334375a842d1b1d72876b7`) | `108,000` (`12,000` val) | `15,000` / `1.0` | `0.913026` (`91.30%`) | `0.912988` | `0.913026` | `0.912891` | `0.7181 ms` | `396,564 B` | **REJECTED** (`accuracy` & `macro_f1` < production `1.0.0`) |
| **Candidate `1.2.0-25k`** | `108,000` (`12,000` val) | `25,000` / `1.2` | **`0.916316` (`91.63%`)** | **`0.916205`** | **`0.916316`** | **`0.916172`** | `0.6367 ms` | `665,761 B` | **APPROVED** (passed all 6 quality & non-regression gates) |

### Key Takeaway
The automated promotion gate (`python -m ml.registry.promote`) reliably **blocks regressions** (`1.1.0-c1` rejected with exit code `1` because holding out 12k samples slightly lowered accuracy below `120k` prod) while **approving real improvements** (`1.2.0-25k` raised accuracy by `+0.30%` to `91.63%` and passed latency `0.64 ms <= 50 ms` and size `0.63 MB <= 5 MB` thresholds). Active `backend/models/` remains on `1.0.0` until an operator explicitly targets it or syncs `1.2.0-25k` to S3.

---

## 2. Observed Drift Monitoring Runs (`ml.monitoring.drift`)

| Test Batch | Class Counts (`W/S/B/T`) | PSI (`threshold: 0.20`) | TVD (`threshold: 0.15`) | Input OOV Ratio (`threshold: 0.35`) | `drift_detected` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Balanced (`1,000` samples)** | `250 / 250 / 250 / 250` | `0.000000` | `0.000000` | `0.057143` | **`false`** (0 alerts) |
| **Skewed + High-OOV (`100` samples)** | `80 / 10 / 5 / 5` | **`1.420952`** | **`0.550000`** | **`0.625000`** | **`true`** (3 alerts triggered) |
