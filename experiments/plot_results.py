"""Generate high-DPI analytical charts in reports/figures/ from reports/results.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import seaborn as sns

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = REPO_ROOT / "reports" / "results.json"
FIGURES_DIR = REPO_ROOT / "reports" / "figures"

PALETTE = {
    "tfidf_108k": "#1f77b4",
    "tfidf_prod": "#0f4c81",
    "text_cnn": "#d95f02",
    "text_bigru": "#1b9e77",
    "train": "#4c72b0",
    "val": "#dd8452",
    "test": "#55a868",
    "accent": "#8172b3",
}


def configure_style() -> None:
    """Configure consistent publication-ready Matplotlib/Seaborn styling."""
    sns.set_theme(style="whitegrid", context="notebook")
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#cbd5e1",
            "grid.color": "#e2e8f0",
            "grid.linestyle": "--",
            "grid.linewidth": 0.7,
            "font.size": 10,
            "axes.titlesize": 11.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.edgecolor": "#cbd5e1",
        }
    )


def plot_model_comparison(results: dict[str, Any], out_dir: Path) -> Path:
    """Plot Study A accuracy, per-class F1, footprint, and latency trade-offs."""
    study_a = results["study_a_model_comparison"]
    models_ordered = [
        ("tfidf_lr_108k", "TF-IDF + LR\n(108k)", PALETTE["tfidf_108k"]),
        ("tfidf_lr_prod_120k", "TF-IDF + LR\n(Prod 120k)", PALETTE["tfidf_prod"]),
        ("text_cnn", "TextCNN\n(108k)", PALETTE["text_cnn"]),
        ("text_bigru", "TextBiGRU\n(108k)", PALETTE["text_bigru"]),
    ]
    labels = [lbl for _, lbl, _ in models_ordered]
    accs = [study_a[k]["test_metrics"]["accuracy"] * 100.0 for k, _, _ in models_ordered]
    f1s = [study_a[k]["test_metrics"]["macro_f1"] * 100.0 for k, _, _ in models_ordered]
    sizes_mb = [study_a[k]["serialized_size_mb"] for k, _, _ in models_ordered]
    params = [study_a[k]["parameter_count"] for k, _, _ in models_ordered]
    latencies = [study_a[k]["inference_latency_ms"]["mean_ms"] for k, _, _ in models_ordered]
    colors = [c for _, _, c in models_ordered]

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.5))

    # Panel A: Test Accuracy & Macro-F1
    ax = axes[0, 0]
    x = np.arange(len(labels))
    w = 0.36
    b1 = ax.bar(x - w / 2, accs, width=w, color="#2563eb", label="Test Accuracy (%)")
    b2 = ax.bar(x + w / 2, f1s, width=w, color="#0ea5e9", label="Macro F1 (%)")
    y_min = max(0.0, min(min(accs), min(f1s)) - 2.5)
    y_max = min(100.0, max(max(accs), max(f1s)) + 1.8)
    ax.set_ylim(y_min, y_max)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Score (%)")
    ax.set_title("A. Overall Test Accuracy & Macro-F1 (7,600 Test Samples)")
    ax.legend(loc="lower right")
    for bar in list(b1) + list(b2):
        h = bar.get_height()
        ax.annotate(
            f"{h:.2f}%",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.2,
        )

    # Panel B: Per-Class F1 Score (108k apples-to-apples models)
    ax = axes[0, 1]
    classes = results["dataset_stats"]["classes"]
    comp_models = [
        ("tfidf_lr_108k", "TF-IDF + LR (108k)", PALETTE["tfidf_108k"]),
        ("text_cnn", "TextCNN (108k)", PALETTE["text_cnn"]),
        ("text_bigru", "TextBiGRU (108k)", PALETTE["text_bigru"]),
    ]
    xc = np.arange(len(classes))
    wc = 0.25
    all_cf1 = []
    for idx, (m_key, m_label, m_color) in enumerate(comp_models):
        vals = [
            study_a[m_key]["test_metrics"]["per_class_f1"][cls_name] * 100.0
            for cls_name in classes
        ]
        all_cf1.extend(vals)
        bars = ax.bar(xc + (idx - 1) * wc, vals, width=wc, color=m_color, label=m_label)
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 2),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7.6,
            )
    ax.set_ylim(max(0.0, min(all_cf1) - 3.5), min(100.0, max(all_cf1) + 2.2))
    ax.set_xticks(xc)
    ax.set_xticklabels(classes)
    ax.set_ylabel("F1 Score (%)")
    ax.set_title("B. Per-Class Test F1 Comparison (Controlled 108k Split)")
    ax.legend(loc="lower right", fontsize=8.5)

    # Panel C: Serialized Model Footprint & Parameter Count
    ax = axes[1, 0]
    bars = ax.bar(x, sizes_mb, width=0.52, color=colors)
    ax.set_ylim(0, max(sizes_mb) * 1.25)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Serialized Artifact Size (MB)")
    ax.set_title("C. Serialized Footprint & Trainable Parameters")
    for bar, p_cnt in zip(bars, params):
        h = bar.get_height()
        p_str = f"{p_cnt / 1e6:.2f}M" if p_cnt >= 1e6 else f"{p_cnt / 1e3:.0f}K"
        ax.annotate(
            f"{h:.2f} MB\n({p_str} params)",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.3,
        )

    # Panel D: Accuracy vs Single-Sample CPU Latency Pareto
    ax = axes[1, 1]
    offsets = {
        "text_cnn": (10, -24, "left"),
        "tfidf_lr_prod_120k": (10, 18, "left"),
        "tfidf_lr_108k": (-12, -26, "right"),
        "text_bigru": (-6, 24, "right"),
    }
    for (k, lbl, col), lat, acc, sz in zip(models_ordered, latencies, accs, sizes_mb):
        ax.scatter(
            lat,
            acc,
            s=max(90, sz * 95),
            color=col,
            alpha=0.88,
            edgecolors="#0f172a",
            linewidth=1.1,
            zorder=4,
        )
        short_lbl = lbl.replace("\n", " ")
        dx, dy, ha = offsets[k]
        ax.annotate(
            f"{short_lbl}\n({lat:.2f} ms, {acc:.2f}%)",
            xy=(lat, acc),
            xytext=(dx, dy),
            textcoords="offset points",
            ha=ha,
            va="center",
            fontsize=8.0,
            arrowprops={"arrowstyle": "-", "color": "#64748b", "lw": 0.9},
            bbox={"boxstyle": "round,pad=0.22", "fc": "white", "ec": "#cbd5e1", "alpha": 0.94},
        )
    ax.set_xscale("log")
    ax.set_xlim(min(latencies) * 0.6, max(latencies) * 1.9)
    ax.set_ylim(y_min, y_max + 0.35)
    ax.set_xlabel("Mean Single-Sample CPU Latency (ms, log scale)")
    ax.set_ylabel("Test Accuracy (%)")
    ax.set_title("D. Accuracy vs. CPU Latency (Bubble Size ~ Artifact MB)")

    fig.suptitle(
        "AG News Model Comparison: Classical Linear vs. Neural Architectures",
        fontsize=14,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_path = out_dir / "model_comparison.png"
    fig.savefig(out_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_neural_learning_curves(results: dict[str, Any], out_dir: Path) -> Path:
    """Plot Study B epoch-by-epoch loss, accuracy, and macro-F1 for CNN and BiGRU."""
    study_a = results["study_a_model_comparison"]
    study_b = results["study_b_learning_curves"]

    specs = [
        (
            "TextCNN",
            study_b["text_cnn_epochs"],
            study_a["text_cnn"]["best_epoch"],
            study_a["text_cnn"]["best_val_f1"] * 100.0,
        ),
        (
            "TextBiGRU",
            study_b["text_bigru_epochs"],
            study_a["text_bigru"]["best_epoch"],
            study_a["text_bigru"]["best_val_f1"] * 100.0,
        ),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(13, 8.5))

    for col_idx, (name, hist, best_ep, best_f1) in enumerate(specs):
        epochs = [h["epoch"] for h in hist]
        tr_loss = [h["train_loss"] for h in hist]
        va_loss = [h["val_loss"] for h in hist]
        tr_acc = [h["train_acc"] * 100.0 for h in hist]
        va_acc = [h["val_acc"] * 100.0 for h in hist]
        va_f1 = [h["val_f1"] * 100.0 for h in hist]

        # Loss subplot
        ax_loss = axes[0, col_idx]
        ax_loss.plot(epochs, tr_loss, marker="o", lw=2, color=PALETTE["train"], label="Train Loss")
        ax_loss.plot(epochs, va_loss, marker="s", lw=2, color=PALETTE["val"], label="Val Loss")
        ax_loss.axvline(best_ep, ls="--", color="#64748b", lw=1.2, label=f"Best Epoch ({best_ep})")
        ax_loss.set_xticks(epochs)
        ax_loss.set_xlabel("Epoch")
        ax_loss.set_ylabel("Cross-Entropy Loss")
        ax_loss.set_title(f"{name}: Training vs. Validation Loss")
        ax_loss.legend(loc="upper right", fontsize=8.5)

        # Accuracy & Val F1 subplot
        ax_acc = axes[1, col_idx]
        ax_acc.plot(epochs, tr_acc, marker="o", lw=2, color=PALETTE["train"], label="Train Accuracy")
        ax_acc.plot(epochs, va_acc, marker="s", lw=2, color=PALETTE["val"], label="Val Accuracy")
        ax_acc.plot(
            epochs,
            va_f1,
            marker="^",
            lw=2,
            ls=":",
            color=PALETTE["test"],
            label="Val Macro-F1",
        )
        ax_acc.axvline(best_ep, ls="--", color="#64748b", lw=1.2)
        ax_acc.scatter([best_ep], [best_f1], color="#dc2626", s=70, zorder=5)
        ax_acc.annotate(
            f"Best Val F1: {best_f1:.2f}%",
            xy=(best_ep, best_f1),
            xytext=(0, -18),
            textcoords="offset points",
            ha="center",
            fontsize=8.3,
            bbox={"boxstyle": "round,pad=0.2", "fc": "white", "ec": "#cbd5e1"},
        )
        ax_acc.set_xticks(epochs)
        ax_acc.set_xlabel("Epoch")
        ax_acc.set_ylabel("Score (%)")
        ax_acc.set_ylim(
            max(0.0, min(min(tr_acc), min(va_acc), min(va_f1)) - 2.0),
            min(100.0, max(max(tr_acc), max(va_acc), max(va_f1)) + 1.5),
        )
        ax_acc.set_title(f"{name}: Accuracy & Validation Macro-F1")
        ax_acc.legend(loc="lower right", fontsize=8.5)

    fig.suptitle(
        "Neural Training Dynamics (108k Train / 12k Val, AdamW lr=2e-3 + CosineAnnealingLR)",
        fontsize=13.5,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_path = out_dir / "neural_learning_curves.png"
    fig.savefig(out_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_tfidf_learning_curve(results: dict[str, Any], out_dir: Path) -> Path:
    """Plot Study B TF-IDF + LR sample-size scaling curve."""
    curve = results["study_b_learning_curves"]["tfidf_lr_sample_sizes"]
    prod_acc = (
        results["study_a_model_comparison"]["tfidf_lr_prod_120k"]["test_metrics"]["accuracy"]
        * 100.0
    )

    n_samples = [pt["train_samples"] for pt in curve]
    tr_acc = [pt["train_acc"] * 100.0 for pt in curve]
    va_acc = [pt["val_acc"] * 100.0 for pt in curve]
    te_acc = [pt["test_acc"] * 100.0 for pt in curve]
    te_f1 = [pt["test_f1"] * 100.0 for pt in curve]
    gaps = [tr - va for tr, va in zip(tr_acc, va_acc)]
    times = [pt["train_time_s"] for pt in curve]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2))

    x_idx = np.arange(len(n_samples))
    x_labels = [f"{n // 1000}k" for n in n_samples]

    ax1.plot(x_idx, tr_acc, marker="o", lw=2, color=PALETTE["train"], label="Train Accuracy")
    ax1.plot(x_idx, va_acc, marker="s", lw=2, color=PALETTE["val"], label="Val Accuracy (12k)")
    ax1.plot(x_idx, te_acc, marker="^", lw=2, color=PALETTE["test"], label="Test Accuracy (7.6k)")
    ax1.plot(
        x_idx, te_f1, marker="d", lw=1.8, ls="--", color=PALETTE["accent"], label="Test Macro-F1"
    )
    ax1.axhline(
        prod_acc,
        ls=":",
        color="#0f172a",
        lw=1.3,
        label=f"Prod 120k Test Acc ({prod_acc:.2f}%)",
    )
    for xi, acc_val in zip(x_idx, te_acc):
        ax1.annotate(
            f"{acc_val:.2f}%",
            xy=(xi, acc_val),
            xytext=(0, -14),
            textcoords="offset points",
            ha="center",
            fontsize=8,
        )
    ax1.set_xticks(x_idx)
    ax1.set_xticklabels(x_labels)
    ax1.set_xlabel("Training Set Size (Stratified Subsample)")
    ax1.set_ylabel("Score (%)")
    ax1.set_ylim(min(min(te_acc), min(va_acc)) - 3.0, min(100.5, max(tr_acc) + 1.5))
    ax1.set_title("A. Sample-Size Learning Curve (TF-IDF + LR)")
    ax1.legend(loc="lower right", fontsize=8.3)

    color_gap = "#dc2626"
    color_time = "#0284c7"
    l1 = ax2.plot(
        x_idx,
        gaps,
        marker="o",
        lw=2,
        color=color_gap,
        label="Train - Val Accuracy Gap (pp)",
    )
    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(x_labels)
    ax2.set_xlabel("Training Set Size (Stratified Subsample)")
    ax2.set_ylabel("Generalization Gap (percentage points)", color=color_gap)
    ax2.tick_params(axis="y", labelcolor=color_gap)

    ax2_r = ax2.twinx()
    l2 = ax2_r.plot(
        x_idx,
        times,
        marker="s",
        lw=2,
        ls="--",
        color=color_time,
        label="Fit + Vectorize Time (s)",
    )
    ax2_r.set_ylabel("Training Time (s)", color=color_time)
    ax2_r.tick_params(axis="y", labelcolor=color_time)
    ax2_r.grid(False)

    lines = l1 + l2
    ax2.legend(lines, [line.get_label() for line in lines], loc="upper center", fontsize=8.5)
    ax2.set_title("B. Generalization Gap & Training Speed vs. Sample Count")

    fig.suptitle(
        "TF-IDF + LogisticRegression Data Efficiency Scaling",
        fontsize=13.5,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out_path = out_dir / "tfidf_learning_curve.png"
    fig.savefig(out_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_vocab_seq_study(results: dict[str, Any], out_dir: Path) -> Path:
    """Plot Study C vocabulary size sweep and sequence length sweep."""
    study_c = results["study_c_ablation_sweeps"]
    v_tfidf = study_c["vocab_size_tfidf_lr"]
    v_cnn = study_c["vocab_size_text_cnn"]
    seq_cnn = study_c["seq_length_text_cnn"]

    vocab_sizes = [e["vocab_size"] for e in v_tfidf]
    vx = np.arange(len(vocab_sizes))
    v_labels = [f"{v // 1000}k" for v in vocab_sizes]

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.0))

    # Top-Left: Vocab Size vs Test Accuracy & Macro-F1
    ax = axes[0, 0]
    tf_acc = [e["test_accuracy"] * 100.0 for e in v_tfidf]
    cnn_acc = [e["test_accuracy"] * 100.0 for e in v_cnn]
    tf_f1 = [e["test_macro_f1"] * 100.0 for e in v_tfidf]
    cnn_f1 = [e["test_macro_f1"] * 100.0 for e in v_cnn]

    ax.plot(vx, tf_acc, marker="o", lw=2, color=PALETTE["tfidf_108k"], label="TF-IDF + LR Acc")
    ax.plot(
        vx, tf_f1, marker="o", lw=1.5, ls="--", color="#60a5fa", label="TF-IDF + LR F1"
    )
    ax.plot(vx, cnn_acc, marker="s", lw=2, color=PALETTE["text_cnn"], label="TextCNN (4 ep) Acc")
    ax.plot(
        vx, cnn_f1, marker="s", lw=1.5, ls="--", color="#fdba74", label="TextCNN (4 ep) F1"
    )
    prod_idx = vocab_sizes.index(15000)
    ax.axvline(prod_idx, ls=":", color="#0f172a", lw=1.2, label="Prod Config (15k)")
    for xi, a_tf, a_cn in zip(vx, tf_acc, cnn_acc):
        tf_dy = 7 if a_tf >= a_cn else -13
        cn_dy = -13 if a_tf >= a_cn else 7
        ax.annotate(f"{a_tf:.2f}%", (xi, a_tf), xytext=(0, tf_dy), textcoords="offset points", ha="center", fontsize=7.8)
        ax.annotate(f"{a_cn:.2f}%", (xi, a_cn), xytext=(0, cn_dy), textcoords="offset points", ha="center", fontsize=7.8)
    ax.set_xticks(vx)
    ax.set_xticklabels(v_labels)
    ax.set_xlabel("Vocabulary / Feature Cap")
    ax.set_ylabel("Test Score (%)")
    ax.set_ylim(min(min(tf_acc), min(cnn_acc)) - 2.2, max(max(tf_acc), max(cnn_acc)) + 1.5)
    ax.set_title("A. Vocabulary Size vs. Test Accuracy & Macro-F1")
    ax.legend(loc="lower right", fontsize=8.0, ncol=2)

    # Top-Right: Vocab Size vs Model Size (MB) & OOV Rate (%)
    ax = axes[0, 1]
    tf_sz = [e["model_size_mb"] for e in v_tfidf]
    cnn_sz = [e["model_size_mb"] for e in v_cnn]
    oov_pct = [e["oov_pct_test"] for e in v_cnn]

    w = 0.35
    b1 = ax.bar(vx - w / 2, tf_sz, width=w, color=PALETTE["tfidf_108k"], label="TF-IDF + LR Size (MB)")
    b2 = ax.bar(vx + w / 2, cnn_sz, width=w, color=PALETTE["text_cnn"], label="TextCNN Size (MB)")
    ax.set_xticks(vx)
    ax.set_xticklabels(v_labels)
    ax.set_xlabel("Vocabulary / Feature Cap")
    ax.set_ylabel("Serialized Size (MB)")
    ax.set_ylim(0, max(cnn_sz) * 1.28)

    ax_r = ax.twinx()
    l_oov = ax_r.plot(
        vx, oov_pct, marker="^", lw=2, color="#dc2626", label="TextCNN Test OOV Rate (%)"
    )
    ax_r.set_ylabel("Test OOV Token Rate (%)", color="#dc2626")
    ax_r.tick_params(axis="y", labelcolor="#dc2626")
    ax_r.set_ylim(0, max(oov_pct) * 1.25)
    ax_r.grid(False)

    for xi, ov in zip(vx, oov_pct):
        ax_r.annotate(f"{ov:.1f}%", (xi, ov), xytext=(8, 7), textcoords="offset points", ha="center", fontsize=7.8, color="#dc2626", bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": 0.75})

    handles1, labels1 = ax.get_legend_handles_labels()
    handles2, labels2 = ax_r.get_legend_handles_labels()
    ax.legend(handles1 + handles2, labels1 + labels2, loc="upper center", fontsize=8.0)
    ax.set_title("B. Vocabulary Size vs. Artifact Footprint & OOV Rate")

    # Bottom-Left: Sequence Length vs Accuracy & Truncation Rate
    ax = axes[1, 0]
    seq_lens = [e["max_len"] for e in seq_cnn]
    sx = np.arange(len(seq_lens))
    s_labels = [str(L) for L in seq_lens]
    s_acc = [e["test_accuracy"] * 100.0 for e in seq_cnn]
    s_f1 = [e["test_macro_f1"] * 100.0 for e in seq_cnn]
    trunc_pct = [e["truncation_pct_test"] for e in seq_cnn]

    l_sa = ax.plot(sx, s_acc, marker="o", lw=2, color=PALETTE["text_cnn"], label="TextCNN Test Acc (%)")
    l_sf = ax.plot(sx, s_f1, marker="d", lw=1.6, ls="--", color="#ea580c", label="TextCNN Macro-F1 (%)")
    ax.set_xticks(sx)
    ax.set_xticklabels(s_labels)
    ax.set_xlabel("Max Sequence Length (tokens)")
    ax.set_ylabel("Test Score (%)")
    ax.set_ylim(min(s_acc) - 2.5, max(s_acc) + 1.5)
    for xi, val in zip(sx, s_acc):
        ax.annotate(f"{val:.2f}%", (xi, val), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=8.0)

    ax_tr = ax.twinx()
    l_tr = ax_tr.plot(
        sx, trunc_pct, marker="s", lw=2, color="#7c3aed", label="Test Docs Truncated (%)"
    )
    ax_tr.set_ylabel("Truncated Documents (%)", color="#7c3aed")
    ax_tr.tick_params(axis="y", labelcolor="#7c3aed")
    ax_tr.set_ylim(-5, max(trunc_pct) * 1.18)
    ax_tr.grid(False)

    h1, lb1 = ax.get_legend_handles_labels()
    h2, lb2 = ax_tr.get_legend_handles_labels()
    ax.legend(h1 + h2, lb1 + lb2, loc="center right", fontsize=8.2)
    ax.set_title("C. Sequence Length vs. Accuracy & Truncation Rate")

    # Bottom-Right: Sequence Length vs CPU Latency & Training Time
    ax = axes[1, 1]
    lat_ms = [e["avg_latency_ms"] for e in seq_cnn]
    tr_s = [e["train_time_s"] for e in seq_cnn]

    l_lat = ax.plot(
        sx, lat_ms, marker="o", lw=2, color="#0d9488", label="Single-Sample Latency (ms)"
    )
    ax.set_xticks(sx)
    ax.set_xticklabels(s_labels)
    ax.set_xlabel("Max Sequence Length (tokens)")
    ax.set_ylabel("Mean CPU Latency (ms)", color="#0d9488")
    ax.tick_params(axis="y", labelcolor="#0d9488")
    ax.set_ylim(0, max(lat_ms) * 1.25)

    ax_tm = ax.twinx()
    l_tm = ax_tm.plot(
        sx, tr_s, marker="^", lw=2, ls="--", color="#2563eb", label="4-Epoch Train Time (s)"
    )
    ax_tm.set_ylabel("Training Time (s)", color="#2563eb")
    ax_tm.tick_params(axis="y", labelcolor="#2563eb")
    ax_tm.set_ylim(0, max(tr_s) * 1.25)
    ax_tm.grid(False)

    for xi, lm in zip(sx, lat_ms):
        ax.annotate(f"{lm:.2f}ms", (xi, lm), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=7.8, color="#0d9488")

    h1, lb1 = ax.get_legend_handles_labels()
    h2, lb2 = ax_tm.get_legend_handles_labels()
    ax.legend(h1 + h2, lb1 + lb2, loc="upper left", fontsize=8.3)
    ax.set_title("D. Sequence Length vs. Latency & Training Time")

    fig.suptitle(
        "Capacity & Context Ablations: Vocabulary Size and Sequence Length",
        fontsize=13.8,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_path = out_dir / "vocab_seq_study.png"
    fig.savefig(out_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_confusion_matrices(results: dict[str, Any], out_dir: Path) -> Path:
    """Plot 4x4 confusion matrices across all benchmarked models."""
    study_a = results["study_a_model_comparison"]
    classes = results["dataset_stats"]["classes"]

    specs = [
        ("tfidf_lr_108k", "TF-IDF + LR (Controlled 108k)"),
        ("tfidf_lr_prod_120k", "TF-IDF + LR (Production 120k)"),
        ("text_cnn", "TextCNN (108k)"),
        ("text_bigru", "TextBiGRU (108k)"),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(12.5, 10.2))
    for ax, (key, title) in zip(axes.flat, specs):
        metrics = study_a[key]["test_metrics"]
        cm = np.array(metrics["confusion_matrix"], dtype=np.int64)
        row_sums = cm.sum(axis=1, keepdims=True)
        pct = cm / np.maximum(row_sums, 1) * 100.0

        annot = np.empty_like(cm, dtype=object)
        for i in range(4):
            for j in range(4):
                annot[i, j] = f"{cm[i, j]}\n({pct[i, j]:.1f}%)"

        sns.heatmap(
            pct,
            annot=annot,
            fmt="",
            cmap="Blues",
            vmin=0,
            vmax=100,
            cbar=False,
            xticklabels=classes,
            yticklabels=classes,
            linewidths=0.8,
            linecolor="#e2e8f0",
            ax=ax,
        )
        acc = metrics["accuracy"] * 100.0
        f1 = metrics["macro_f1"] * 100.0
        ax.set_title(f"{title}\nAcc: {acc:.2f}% | Macro-F1: {f1:.2f}%")
        ax.set_xlabel("Predicted Class")
        ax.set_ylabel("True Class")

    fig.suptitle(
        "Test Set Confusion Matrices (7,600 Official Test Samples, 1,900/Class)",
        fontsize=13.8,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_path = out_dir / "confusion_matrices.png"
    fig.savefig(out_path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_path


def main() -> None:
    """Load reports/results.json and write all 5 figures to reports/figures/."""
    configure_style()
    results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    paths = [
        plot_model_comparison(results, FIGURES_DIR),
        plot_neural_learning_curves(results, FIGURES_DIR),
        plot_tfidf_learning_curve(results, FIGURES_DIR),
        plot_vocab_seq_study(results, FIGURES_DIR),
        plot_confusion_matrices(results, FIGURES_DIR),
    ]
    for path in paths:
        print(f"Saved figure: {path} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
