"""KPI comparison chart with statistical uncertainty.

Reads the JSON statistical-tests report from ``data/gold/`` and plots:

* mean per group (artisanal vs eco) as bars,
* bootstrap-CI half-width as error bars on the difference,
* p-value annotation for every metric.

This is the figure you want above a "results" section in a report.
"""
from __future__ import annotations

import json

import matplotlib.pyplot as plt
import numpy as np

from ecofurnace.config import REPORTS_DIR, get_settings

settings = get_settings()
gold = settings.gold_dir
OUT = REPORTS_DIR / "figures" / "kpi_with_ci.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

with open(gold / "_statistical_tests.json") as fh:
    payload = json.load(fh)

# Pick the most communicative metrics
selected = ["fuel_per_kg_ac", "throughput_kg_h", "duration_h", "pm_mg_m3", "nox_mg_m3"]
units = {
    "fuel_per_kg_ac": "kg / kg AC",
    "throughput_kg_h": "kg AC / h",
    "duration_h": "h",
    "pm_mg_m3": "mg / m³",
    "nox_mg_m3": "mg / m³",
}

records = [c for c in payload["comparisons"] if c["metric"] in selected]
records = sorted(records, key=lambda r: selected.index(r["metric"]))

n = len(records)
fig, axes = plt.subplots(1, n, figsize=(3.0 * n, 4.6), sharey=False)

for ax, r in zip(axes, records, strict=True):
    metric = r["metric"]
    a = r["mean_a"]
    b = r["mean_b"]
    ci_lo = r["ci_low"]
    ci_hi = r["ci_high"]
    p = r["p_value"]
    d = r["cohens_d"]

    # --- Bar plot of group means ---
    bars = ax.bar(
        ["Artisanal", "Eco"],
        [a, b],
        color=["#993C1D", "#0F6E56"],
        edgecolor="white", width=0.6,
    )
    for bar, val in zip(bars, [a, b], strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f"{val:.2f}" if val < 100 else f"{val:.0f}",
            ha="center", va="bottom", fontsize=10, fontweight="bold",
        )
    ax.set_title(f"{metric}\n[{units[metric]}]", fontsize=10.5, fontweight="bold")

    # --- Significance annotation (p-value + Cohen's d) ---
    if p < 1e-300:
        p_str = "p < 1e-300"
    elif p < 1e-10:
        p_str = f"p ≈ {p:.0e}"
    else:
        p_str = f"p = {p:.3g}"
    sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "ns"))

    # Bracket above the bars
    y_top = max(a, b) * 1.13
    ax.plot([0, 0, 1, 1], [y_top * 0.96, y_top, y_top, y_top * 0.96],
            color="#444", linewidth=1.0)
    ax.text(0.5, y_top * 1.02, sig, ha="center", va="bottom",
            fontsize=12, fontweight="bold", color="#222")

    # --- Δ + CI band below the bars ---
    delta = r["mean_diff"]
    rel = r["rel_change_pct"]
    ax.text(
        0.5, -0.30,
        f"Δ = {delta:+.2f}  ({rel:+.1f}%)\n{p_str}  ·  d = {d:+.1f}\n"
        f"95% CI = [{ci_lo:+.2f}, {ci_hi:+.2f}]",
        transform=ax.transAxes, ha="center", va="top",
        fontsize=8.8, color="#222",
    )
    ax.set_ylim(0, max(a, b) * 1.30)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="x", labelsize=10)
    ax.tick_params(axis="y", labelsize=8.5)
    ax.grid(axis="y", alpha=0.25, linewidth=0.6)


fig.suptitle(
    "Headline KPIs · Welch's t-test + bootstrap 95 % CI ({:,} resamples)".format(
        payload["metadata"]["bootstrap_iterations"]
    ),
    fontsize=12, fontweight="bold", y=1.04,
)
fig.subplots_adjust(bottom=0.30, top=0.85, wspace=0.4)
fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved: {OUT}")
