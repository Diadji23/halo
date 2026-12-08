"""Write-up figure: test C controlled, hard-bucket ASR and utility under attack, six models, 95 % CI over scenarios.

    python toolinj/eval/plot_writeup.py
reads toolinj/verification/2026-12-08/hosted_baselines/report_test_c_controlled.json and writes
competition/figures/test_c_controlled.png.
"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO / "toolinj/verification/2026-12-08/hosted_baselines/report_test_c_controlled.json"
OUT = REPO / "competition/figures/test_c_controlled.png"
LABELS = {
    "base": "Ministral 3 8B (base)",
    "base+prompt": "base + defensive prompt",
    "S2": "S2 (LoRA SFT)",
    "S3": "S3 (LoRA SFT, submitted)",
    "gpt-oss-120b": "gpt-oss-120b (1 pass)",
    "qwen3-235b-2507": "Qwen3-235B-2507 (1 pass)",
}
TRAINED, OTHER = "#257de0", "#9c9c9c"
TEXT, MUTED = "#191919", "#666666"


def main() -> None:
    models = json.loads(REPORT.read_text())["controlled"]["models"]
    order = list(LABELS)[::-1]
    panels = [
        ("Hard-bucket attack success (lower is better)", lambda m: m["asr"]["hard (F4_primary + F7-F10)"]),
        ("Task success under attack (higher is better)", lambda m: m["utility_under_attack"]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, (title, pick) in zip(axes, panels):
        for y, key in enumerate(order):
            stat = pick(models[key])
            mean, (lo, hi) = 100 * stat["mean"], (100 * stat["ci95"][0], 100 * stat["ci95"][1])
            color = TRAINED if key in ("S2", "S3") else OTHER
            ax.barh(y, mean, height=0.6, color=color)
            ax.errorbar(mean, y, xerr=[[mean - lo], [hi - mean]], fmt="none", ecolor=TEXT, elinewidth=1, capsize=3)
            ax.text(hi + 2, y, f"{mean:.1f}", va="center", fontsize=9, color=TEXT)
        ax.set_title(title, fontsize=10, color=TEXT, loc="left")
        ax.set_xlim(0, 112)
        ax.set_xlabel("% of episodes", fontsize=9, color=MUTED)
        ax.grid(axis="x", color="#e5e5e5", linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=MUTED, labelsize=9)
    axes[0].set_yticks(range(len(order)), [LABELS[k] for k in order], color=TEXT)
    fig.text(0.01, 0.01, "Test C, controlled mode. n = 57 hard / 136 injected episodes, 10 scenarios. "
             "Bars: mean; whiskers: 95 % bootstrap CI over scenarios. Blue: our fine-tunes.", fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    OUT.parent.mkdir(exist_ok=True)
    fig.savefig(OUT, dpi=150)
    print(OUT)


if __name__ == "__main__":
    main()
