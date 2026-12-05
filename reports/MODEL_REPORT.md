# AG News Classification: Empirical Benchmarking, Ablations & Production Architecture Report

**Generated from:** [`reports/results.json`](results.json) & [`notebooks/ag_news_experiments.ipynb`](../notebooks/ag_news_experiments.ipynb)  
**Benchmark Execution Timestamp:** `2026-12-05T04:12:17Z` (`2,261.99s` total CPU runtime across all 4 studies, `PyTorch 2.14.1+cpu`, `6` CPU threads, deterministic seed `42`)

---

## 1. Executive Summary

Across controlled apples-to-apples experiments on the official **AG News** dataset (`108,000` stratified train / `12,000` stratified validation / `7,600` held-out official test samples), the classical **`TF-IDF + LogisticRegression`** pipeline outperforms both from-scratch neural baselines (**`TextCNN`** and **`TextBiGRU`**) on held-out test accuracy and Macro-F1 while occupying **~10x less serialized model storage**, requiring **zero PyTorch runtime overhead**, and training **11x–42x faster on CPU**:

| Model | Train Split | Test Accuracy | Macro F1 | Parameters | Artifact Size | Train Time (CPU) | Mean CPU Latency (p95) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`TF-IDF + LR` (Production)** | `120,000` | **`91.33%`** (`0.913289`) | **`91.31%`** (`0.913144`) | `60,004` (`15k` features) | **`0.3780 MB`** (`396,412 B`) | — | `0.4975 ms` (`0.5652 ms`) |
| **`TF-IDF + LR` (Controlled)** | `108,000` | **`91.30%`** (`0.913026`) | **`91.29%`** (`0.912891`) | `60,004` (`15k` features) | **`0.3782 MB`** (`396,558 B`) | **`17.11s`** | `0.5165 ms` (`0.6110 ms`) |
| **`TextCNN` (`6` epochs)** | `108,000` | `90.51%` (`0.905132`) | `90.50%` (`0.904959`) | `997,828` | `3.8096 MB` (+`0.24 MB` vocab) | `185.12s` | **`0.2659 ms`** (`0.3190 ms`) |
| **`TextBiGRU` (`5` epochs)** | `108,000` | `90.41%` (`0.904079`) | `90.38%` (`0.903788`) | `1,010,436` | `3.8582 MB` (+`0.24 MB` vocab) | `723.83s` | `1.5998 ms` (`2.4108 ms`) |

**Key Deployment Takeaway:** Shipping `backend/models/` (`0.38 MB` compressed `float32` TF-IDF + LogisticRegression) maximizes accuracy (`91.33%`) while keeping the FastAPI + React container at **`~113.4 MiB` RSS** — leaving generous memory headroom inside Render's **512 MB Free Tier** and AWS ECS Fargate's **512 MiB** task definition.

---

## 2. Dataset Protocol, Preprocessing Parity & Length Statistics

### 2.1 Splits & Normalization Parity
- **Source:** Official AG News CSV splits (`train.csv`: `120,000` rows; `test.csv`: `7,600` rows), cached externally in `/tmp/ag_news_cache/`.
- **Labels (`1–4`):** `1: World`, `2: Sports`, `3: Business`, `4: Sci/Tech`. All splits are strictly balanced:
  - `train_108k`: `27,000` per class (`108,000` total)
  - `val_12k`: `3,000` per class (`12,000` total, stratified split with `random_state=42`)
  - `test_7600`: `1,900` per class (`7,600` total)
- **Preprocessing Parity:** `experiments/data_utils.py:preprocess_text()` replicates `backend/train.py:preprocess_text()` identically (backslash removal, bare numeric HTML entity repair `#39;` → `&#39;`, `html.unescape`, HTML tag stripping, lowercasing, URL stripping, non-word stripping, whitespace collapse). Verified with `0` mismatches across the test split and edge-case checks, and `metrics_json_match == True` against `backend/models/metrics.json`.

### 2.2 Whitespace Token Length Distribution

| Split | Docs | Empty | Mean | Std | Min | Median | p90 | p95 | p99 | Max |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `train_108k` | `108,000` | `0` | `38.63` | `10.35` | `7` | `38.0` | `49.0` | `54.0` | `72.0` | `175` |
| `val_12k` | `12,000` | `0` | `38.56` | `10.11` | `7` | `38.0` | `49.0` | `54.0` | `72.0` | `181` |
| `full_train_120k` | `120,000` | `0` | `38.62` | `10.33` | `7` | `38.0` | `49.0` | `54.0` | `72.0` | `181` |
| `test_7600` | `7,600` | `0` | `38.49` | `10.40` | `12` | `38.0` | `49.0` | `53.0` | `71.0` | `144` |

Across the `108,000`-sample training split, there are `4,171,557` total tokens and `62,472` unique lowercase word tokens. Setting `max_len = 128` covers **>99.9%** of all documents (`0.09%` test truncation rate).

---

## 3. Study A — Model Comparison (`TF-IDF + LR` vs. `TextCNN` vs. `TextBiGRU`)

### 3.1 Aggregate & Per-Class Performance (7,600 Official Test Samples)

| Metric | `TF-IDF + LR` (108k) | `TF-IDF + LR` (Prod 120k) | `TextCNN` (108k) | `TextBiGRU` (108k) |
| :--- | :---: | :---: | :---: | :---: |
| **Test Accuracy** | `0.913026` (`91.30%`) | **`0.913289` (`91.33%`)** | `0.905132` (`90.51%`) | `0.904079` (`90.41%`) |
| **Macro Precision** | `0.912988` | **`0.913202`** | `0.904911` | `0.903965` |
| **Macro Recall** | `0.913026` | **`0.913289`** | `0.905132` | `0.904079` |
| **Macro F1** | `0.912891` | **`0.913144`** | `0.904959` | `0.903788` |
| **World F1** | **`0.919208`** | `0.918269` | `0.906723` | `0.898685` |
| **Sports F1** | **`0.964425`** | `0.963887` | `0.961729` | `0.954391` |
| **Business F1** | **`0.880148`** | `0.879789` | `0.869772` | `0.873186` |
| **Sci/Tech F1** | `0.887784` | **`0.890633`** | `0.881613` | `0.888889` |

![Model Comparison](figures/model_comparison.png)

![Confusion Matrices](figures/confusion_matrices.png)

### 3.2 Why `TF-IDF + LogisticRegression` Beats From-Scratch Neural Baselines Here
1. **Short, Lexical-Rich Headlines Favor Sparse Bigrams:** AG News samples average `~38.5` words (`title + lead`). Category cues are strongly anchored in domain vocabulary and two-word collocations (`Wall Street`, `prime minister`, `grand slam`, `quarterback`, `software giant`). Sublinear TF-IDF with `(1, 2)` n-grams directly exposes `15,000` discriminative unigrams/bigrams to a globally convex L2-regularized classifier.
2. **Generalization Gap Without Pretrained Embeddings:** Randomly initialized `64`-dim embeddings (`960,000` parameters just in the lookup table) overfit rare training tokens more aggressively:
   - `TF-IDF + LR (108k)`: `93.65%` train → `91.70%` val → `91.30%` test (`2.35 pp` train-to-test drop).
   - `TextCNN`: `93.34%` train → `91.23%` val → `90.51%` test (`2.83 pp` train-to-test drop).
   - `TextBiGRU`: `94.81%` train → `91.23%` val → `90.41%` test (`4.40 pp` train-to-test drop).
3. **Latency Profile:** `TextCNN` achieves the fastest single-sample neural forward pass (`0.266 ms` mean) via parallel 1D convolutions, slightly edging `TF-IDF + LR` (`0.498–0.517 ms`), while `TextBiGRU` is **`~3.1x–6.0x` slower** (`1.600 ms` mean, `2.411 ms` p95) due to sequential recurrent steps across time. Both `~0.27 ms` and `~0.50 ms` are sub-millisecond and negligible relative to HTTP/JSON overhead (`5–15 ms`).

---

## 4. Study B — Learning Curves & Sample-Size Scaling

### 4.1 Neural Training Dynamics (`108k` Train / `12k` Val)

**`TextCNN` (`6` epochs, `AdamW lr=2e-3`, `CosineAnnealingLR`):**

| Epoch | Train Loss | Val Loss | Train Acc | Val Acc | Val Macro-F1 | LR | Time (s) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `1` | `0.6829` | `0.3535` | `73.25%` | `88.34%` | `0.8829` | `0.001866` | `30.8` |
| `2` | `0.3580` | `0.2989` | `87.83%` | `90.27%` | `0.9027` | `0.001500` | `30.6` |
| `3` | `0.2837` | `0.2777` | `90.38%` | `90.83%` | `0.9083` | `0.001000` | `30.9` |
| `4` | `0.2413` | `0.2697` | `91.79%` | `91.01%` | `0.9099` | `0.000500` | `30.8` |
| `5` | `0.2138` | `0.2699` | `92.75%` | `91.21%` | `0.9121` | `0.000134` | `31.3` |
| **`6`** *(best)* | `0.1962` | **`0.2681`** | `93.34%` | **`91.23%`** | **`0.9121`** | `0.000000` | `30.7` |

**`TextBiGRU` (`5` epochs, `AdamW lr=2e-3`, `CosineAnnealingLR`, grad clip `1.0`):**

| Epoch | Train Loss | Val Loss | Train Acc | Val Acc | Val Macro-F1 | LR | Time (s) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `1` | `0.5395` | `0.3192` | `79.85%` | `89.25%` | `0.8919` | `0.001809` | `144.8` |
| `2` | `0.2792` | `0.2744` | `90.70%` | `90.62%` | `0.9060` | `0.001309` | `146.9` |
| `3` | `0.2197` | **`0.2662`** | `92.63%` | `91.02%` | `0.9101` | `0.000691` | `144.4` |
| **`4`** *(best)* | `0.1814` | `0.2773` | `93.94%` | **`91.23%`** | **`0.9121`** | `0.000191` | `140.9` |
| `5` | `0.1586` | `0.2720` | `94.81%` | `91.18%` | `0.9118` | `0.000000` | `146.8` |

![Neural Learning Curves](figures/neural_learning_curves.png)

`TextBiGRU` learns faster in Epoch 1 (`89.25%` val acc vs `88.34%` for `TextCNN`), hits minimum validation loss at Epoch 3 (`0.2662`), and peaks in validation F1 at Epoch 4 (`0.9121`) before overfitting at Epoch 5 (`94.81%` train vs `91.18%` val). `TextCNN` regularizes more steadily across all 6 cosine-annealed epochs.

### 4.2 `TF-IDF + LogisticRegression` Sample-Size Scaling (`2,000 → 108,000`)

| Train Samples | Train Acc | Val Acc | Test Acc | Val Macro-F1 | Test Macro-F1 | Train-Val Gap | Fit Time (s) |
| ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `2,000` | `98.05%` | `85.66%` | `84.64%` | `0.8559` | `0.8457` | `12.39 pp` | `0.25s` |
| `5,000` | `96.28%` | `87.64%` | `87.08%` | `0.8760` | `0.8703` | `8.64 pp` | `0.51s` |
| `15,000` | `94.83%` | `89.75%` | `88.67%` | `0.8972` | `0.8864` | `5.08 pp` | `1.77s` |
| `30,000` | `94.40%` | `90.68%` | `89.62%` | `0.9066` | `0.8959` | `3.72 pp` | `4.00s` |
| `60,000` | `93.93%` | `91.22%` | `90.33%` | `0.9119` | `0.9031` | `2.72 pp` | `7.83s` |
| `108,000` | `93.65%` | `91.70%` | `91.30%` | `0.9168` | `0.9129` | `1.95 pp` | `14.20s` |

![TF-IDF Learning Curve](figures/tfidf_learning_curve.png)

Increasing training volume from `2,000` to `108,000` rows compresses the train-validation generalization gap by **10.44 percentage points** (`12.39 pp → 1.95 pp`) and lifts test accuracy by **`+6.66 pp`**, with total vectorization + optimization time reaching only `14.20s` at `108k`.

---

## 5. Study C — Vocabulary Size & Sequence Length Ablations

### 5.1 Vocabulary / Feature Capacity Sweep (`2,000 → 30,000`)

| Vocab Cap | `TF-IDF+LR` Test Acc | `TF-IDF+LR` Macro-F1 | `TF-IDF+LR` Size | `TextCNN` (4 ep) Test Acc | `TextCNN` Macro-F1 | `TextCNN` Test OOV | `TextCNN` Size |
| ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `2,000` | `88.03%` | `0.8800` | `0.0517 MB` | `88.55%` | `0.8852` | `24.13%` | `0.6358 MB` |
| `5,000` | `89.89%` | `0.8988` | `0.1262 MB` | `89.58%` | `0.8955` | `12.55%` | `1.3682 MB` |
| `10,000` | `90.76%` | `0.9075` | `0.2518 MB` | `89.93%` | `0.8992` | `6.42%` | `2.5889 MB` |
| `15,000` *(prod)* | `91.30%` | `0.9129` | `0.3782 MB` | **`90.24%`** | **`0.9022`** | `3.97%` | `3.8096 MB` |
| `30,000` | **`91.61%`** | **`0.9159`** | `0.7635 MB` | `90.09%` | `0.9009` | `1.55%` | `7.4717 MB` |

**Findings:**
- At extreme compression (`2,000` tokens), `TextCNN` edges `TF-IDF + LR` (`88.55%` vs `88.03%`) because dense learned embeddings share statistical strength across co-occurring contexts even when `24.13%` of test tokens map to `<unk>`.
- Once vocabulary reaches `5,000+`, `TF-IDF + LR` overtakes `TextCNN` and scales monotonically to **`91.61%`** at `30,000` features (`0.76 MB`). By contrast, `TextCNN` peaks at `15,000` (`90.24%` test, `90.86%` val F1) and regresses slightly at `30,000` (`90.09%` test) while ballooning to `7.47 MB` (`1.96M` parameters).

### 5.2 Sequence Length Sweep (`TextCNN`, `vocab_size=15,000`, `4` epochs)

| `max_len` | Test Acc | Macro-F1 | Val Acc | Truncated Test Docs | Mean Latency | p95 Latency | 4-Epoch Train Time |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `16` | `87.46%` | `0.8744` | `87.65%` | `99.58%` | `0.2223 ms` | `0.2750 ms` | `20.88s` |
| `32` | `89.79%` | `0.8977` | `90.14%` | `73.89%` | `0.2311 ms` | `0.2608 ms` | `29.99s` |
| `64` | `90.17%` | `0.9015` | `90.75%` | `1.66%` | `0.2652 ms` | `0.3197 ms` | `56.13s` |
| `128` | `90.24%` | `0.9022` | **`90.88%`** | `0.09%` | `0.3092 ms` | `0.3614 ms` | `149.12s` |
| `256` | **`90.38%`** | **`0.9037`** | `90.73%` | `0.00%` | `0.3610 ms` | `0.4325 ms` | `293.55s` |

![Vocabulary and Sequence Length Study](figures/vocab_seq_study.png)

Clipping headlines to `16` tokens truncates `99.58%` of documents and costs `2.92 pp` of accuracy vs `256`. Moving from `64` to `128` drops truncation from `1.66%` to `0.09%` and peaks validation accuracy (`90.88%`); `256` adds `2x` training time (`293.6s` vs `149.1s`) for just `+0.14 pp` on test (and lower validation F1).

---

## 6. Study D — Error Analysis & Real Misclassified Test Headlines

### 6.1 Cross-Model Agreement (`7,600` Official Test Samples)
- **All three 108k models correct:** `6,560 / 7,600` (`86.32%`)
- **All three 108k models wrong (shared hard errors):** `415 / 7,600` (`5.46%`)
- **`TF-IDF + LR` wrong, both neural models correct:** `76` samples (`1.00%`)
- **`TF-IDF + LR` wrong, `TextCNN` only correct:** `71` samples (`0.93%`)
- **`TF-IDF + LR` wrong, `TextBiGRU` only correct:** `99` samples (`1.30%`)
- **`TF-IDF + LR` correct, both neural models wrong:** `71` samples (`0.93%`)
- **`TF-IDF + LR` correct, at least one neural model wrong:** `379` samples (`4.99%`)
- **Total test errors:** `TF-IDF+LR (108k): 661`, `TF-IDF+LR (Prod 120k): 659`, `TextCNN: 721`, `TextBiGRU: 729`.

### 6.2 Dominant Off-Diagonal Confusion Pairs

| Rank | `TF-IDF + LR (108k)` | Count | `TextCNN (108k)` | Count | `TextBiGRU (108k)` | Count |
| :---: | :--- | :---: | :--- | :---: | :--- | :---: |
| `1` | `Business → Sci/Tech` | `164` (`8.63%`) | `Business → Sci/Tech` | `172` (`9.05%`) | `Business → Sci/Tech` | `146` (`7.68%`) |
| `2` | `Sci/Tech → Business` | `138` (`7.26%`) | `Sci/Tech → Business` | `137` (`7.21%`) | `Sci/Tech → Business` | `122` (`6.42%`) |
| `3` | `World → Business` | `72` (`3.79%`) | `World → Business` | `82` (`4.32%`) | `Business → World` | `106` (`5.58%`) |
| `4` | `World → Sports` | `60` (`3.16%`) | `Business → World` | `69` (`3.63%`) | `Sci/Tech → World` | `86` (`4.53%`) |
| `5` | `Business → World` | `54` (`2.84%`) | `Sci/Tech → World` | `62` (`3.26%`) | `World → Sports` | `63` (`3.32%`) |
| `6` | `World → Sci/Tech` | `50` (`2.63%`) | `World → Sports` | `60` (`3.16%`) | `World → Business` | `61` (`3.21%`) |

Across every architecture, **`Business ↔ Sci/Tech`** represents **`45.7%`** of `TF-IDF + LR` errors (`302 / 661`) and **`42.9%`** of `TextCNN` errors (`309 / 721`). Notice `TextBiGRU` reduces `Business ↔ Sci/Tech` confusion to `268` errors, yet bleeds disproportionately into `World` (`Business → World: 106`, `Sci/Tech → World: 86`), lowering its overall accuracy.

### 6.3 Twelve Real Misclassified Test Headlines (`TF-IDF + LR` vs. Neural Models)

| Test Idx | Bucket | AG News Test Headline | True | `TF-IDF+LR` (Conf) | `TextCNN` (Conf) | `TextBiGRU` (Conf) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: |
| `2591` | `shared_mistake` | *Sports Court Hears Hamm Gold Medal Appeal* | `World` | `Sports` (`0.998`) | `Sports` (`0.995`) | `Sports` (`1.000`) |
| `6592` | `shared_mistake` | *Sony, IBM, Toshiba Give Details of 'Cell' Chip (Reuters)* | `Business` | `Sci/Tech` (`0.997`) | `Sci/Tech` (`0.998`) | `Sci/Tech` (`0.997`) |
| `4097` | `shared_mistake` | *Greenspan: Debt, home prices not dangerous* | `Sci/Tech` | `Business` (`0.990`) | `Business` (`0.999`) | `Business` (`0.993`) |
| `7539` | `shared_mistake` | *Mars water tops science honours* | `World` | `Sci/Tech` (`0.988`) | `Sci/Tech` (`0.998`) | `Sci/Tech` (`0.998`) |
| `3163` | `both_neural_win` | *U.S. Seeks Reconciliation with Oil-Rich Venezuela* | `World` | `Business` (`0.762`) | **`World`** (`0.870`) | **`World`** (`0.745`) |
| `2299` | `both_neural_win` | *Commission backs 5bn British Energy deal* | `Business` | `World` (`0.758`) | **`Business`** (`0.755`) | **`Business`** (`0.757`) |
| `2285` | `both_neural_win` | *Mobile boom draws telecom manufacturing to India* | `Sci/Tech` | `Business` (`0.749`) | **`Sci/Tech`** (`0.476`) | **`Sci/Tech`** (`0.544`) |
| `2357` | `both_neural_win` | *Mass. court denies new trial for convict* | `Sports` | `World` (`0.719`) | **`Sports`** (`0.945`) | **`Sports`** (`0.538`) |
| `4782` | `cnn_only_win` | *Racing in an Evening Gown (Forbes.com)* | `Business` | `Sports` (`0.882`) | **`Business`** (`0.649`) | `Sports` (`0.945`) |
| `5322` | `cnn_only_win` | *Cellphones outstrip landlines in India (AFP)* | `Sci/Tech` | `World` (`0.881`) | **`Sci/Tech`** (`0.884`) | `World` (`0.615`) |
| `1373` | `bigru_only_win` | *Stocks Drop After Greenspan Testimony* | `World` | `Business` (`0.939`) | `Business` (`0.671`) | **`World`** (`0.698`) |
| `1835` | `bigru_only_win` | *Mexico Migrant Smugglers Turning to Sea (AP)* | `World` | `Sci/Tech` (`0.886`) | `Sci/Tech` (`0.948`) | **`World`** (`0.882`) |

**Error Diagnosis:**
1. **Intrinsic Label Ambiguity / Wire-Feed Tagging Noise (`shared_mistake`):** Examples `#2591`, `#6592`, `#4097`, and `#7539` reflect original AG News RSS feed section noise rather than model failure: e.g., an Alan Greenspan macroeconomics article (`#4097`) tagged as `Sci/Tech` by its source wire, a Mars discovery (`#7539`) filed under `World`, and an Olympic gymnastics arbitration (`#2591`) filed under `World`. All three architectures assign `>98.7%` probability to the semantically natural category.
2. **Bag-of-Words Trigger Traps (`both_neural_win`):** In `#3163`, `"oil"` pulls `TF-IDF+LR` toward `Business` (`0.762`), whereas `TextCNN` and `TextBiGRU` capture diplomatic phrases (`"seeks reconciliation"`, `"president hugo chavez"`) to recover `World`. In `#2357`, `"court"` and `"convict"` pull `TF-IDF+LR` to `World` (`0.719`), whereas `TextCNN` picks up `"hockey practice"` (`0.945` `Sports`).
3. **N-gram vs. Recurrent Context (`cnn_only_win` / `bigru_only_win`):** In `#4782`, the `Forbes.com` source token + `"evening gown"` lets `TextCNN` recognize a lifestyle/business feature (`Business`), while both `TF-IDF+LR` and `TextBiGRU` latch onto `"racing"` / `"drivers"` / `"checkered flag"` (`Sports`). Conversely, in `#1835`, `"sea"` / `"smugglers"` / `"boats"` triggers `Sci/Tech` in TF-IDF/CNN (likely spurious token correlation with `"turning"`, `"sea"`, `"small"`), while `TextBiGRU` preserves the full border-policy context (`World`).

---

## 7. Production Deployment Decision & Engineering Trade-Offs

| Operational Dimension | Production `TF-IDF + LR` (`backend/models/`) | `TextCNN` (`15k`, `L=128`) | `TextBiGRU` (`15k`, `L=128`) |
| :--- | :---: | :---: | :---: |
| **Test Accuracy / Macro-F1** | **`91.33%` / `0.9131`** | `90.51%` / `0.9050` | `90.41%` / `0.9038` |
| **Model Weights + Vocab Size** | **`0.38 MB` total** | `3.81 MB` + `0.24 MB` JSON | `3.86 MB` + `0.24 MB` JSON |
| **Docker Image Dependency Cost** | `scikit-learn` + `scipy` (~110 MB compressed OCI image; `361.3 MB` unpacked) | Adds `torch` CPU wheel (~180+ MB extra) | Adds `torch` CPU wheel (~180+ MB extra) |
| **Live Container RAM (`docker stats`)** | **`113.4 MiB`** (measured in `README.md`) | Higher baseline RSS + tensor allocations | Highest RSS + sequence allocations |
| **Fit Inside Render 512 MB Free Tier** | **Yes (~398 MiB headroom)** | Tight cold-start margin | Tight cold-start margin |
| **Fit Inside AWS ECS 512 MiB Task** | **Yes** | Tighter margin | Tighter margin |
| **Cold CPU Retrain Time** | **`17.1s`** | `185.1s` (`10.8x` slower) | `723.8s` (`42.3x` slower) |

**Conclusion & Future Improvement Path:**
1. **Keep `TF-IDF + LogisticRegression` (`0.38 MB`) in production:** It delivers the highest test accuracy (`91.33%`), lowest memory footprint (`113.4 MiB` container RSS), sub-millisecond inference (`0.50 ms`), and instant CPU reproducibility (`17s`).
2. **Low-cost future upgrade:** Study C shows raising `max_features` from `15,000` to `30,000` lifts controlled `TF-IDF + LR` accuracy from `91.30%` to **`91.61%`** while increasing compressed `.joblib` artifact size to only **`0.76 MB`** (`+0.38 MB`)—zero runtime dependency changes required.
3. **When neural models become worthwhile:** Only if upgrading beyond the 512 MB tier (`1–2 GB` RAM) to host **pretrained Transformer embeddings** (e.g., quantized ONNX DistilBERT / MiniLM), which resolve `Business ↔ Sci/Tech` semantic nuance better than randomly initialized 64-dim CNN/GRU embeddings.
