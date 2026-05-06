"""Headline KPI chart for the README — artisanal vs eco, by query.

The figure is computed *from the Bronze parquet* via DuckDB rather than
re-running the simulator, which means the numbers in the README are the
exact same numbers anyone reading the data layer would compute.
"""
from __future__ import annotations

import duckdb
import matplotlib.pyplot as plt
import numpy as np

from ecofurnace.config import BRONZE_DIR, REPORTS_DIR

OUT = REPORTS_DIR / "figures" / "kpi_before_after.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

con = duckdb.connect()
batches = con.sql(f"""
    SELECT
        kiln_label,
        AVG(duration_h)                               AS avg_duration_h,
        AVG(ac_output_kg)                             AS avg_ac_kg_batch,
        AVG(fuel_consumed_kg)                         AS avg_fuel_kg_batch,
        AVG(fuel_consumed_kg) / AVG(ac_output_kg)     AS fuel_per_kg_ac,
        AVG(ac_output_kg) / AVG(duration_h)           AS throughput_kg_h
    FROM '{BRONZE_DIR}/batches/**/*.parquet'
    GROUP BY kiln_label
    ORDER BY kiln_label
""").df()

emissions = con.sql(f"""
    SELECT
        kiln_id,
        AVG(pm_mg_m3)  AS avg_pm,
        AVG(nox_mg_m3) AS avg_nox,
        AVG(co2_kg_h)  AS avg_co2_kg_h
    FROM '{BRONZE_DIR}/emissions/**/*.parquet'
    GROUP BY kiln_id
    ORDER BY kiln_id
""").df()

art = batches[batches.kiln_label == "artisanal_pre"].iloc[0]
eco = batches[batches.kiln_label == "eco_post"].iloc[0]
em_art = emissions[emissions.kiln_id == "K-01-ART"].iloc[0]
em_eco = emissions[emissions.kiln_id == "K-02-ECO"].iloc[0]

# CO₂ intensity: kg CO₂/h × duration / kg AC
co2_per_kg_art = em_art.avg_co2_kg_h * art.avg_duration_h / art.avg_ac_kg_batch
co2_per_kg_eco = em_eco.avg_co2_kg_h * eco.avg_duration_h / eco.avg_ac_kg_batch

kpis = [
    ("Throughput\n[kg AC / h]",        art.throughput_kg_h, eco.throughput_kg_h, "higher"),
    ("Fuel intensity\n[kg fuel / kg AC]", art.fuel_per_kg_ac, eco.fuel_per_kg_ac, "lower"),
    ("CO₂ intensity\n[kg CO₂ / kg AC]",  co2_per_kg_art, co2_per_kg_eco, "lower"),
    ("Particulate matter\n[mg / m³]",     em_art.avg_pm, em_eco.avg_pm, "lower"),
    ("NOₓ\n[mg / m³]",                    em_art.avg_nox, em_eco.avg_nox, "lower"),
]

fig, axes = plt.subplots(1, 5, figsize=(15, 4.2), sharey=False)
for ax, (label, v_art, v_eco, better) in zip(axes, kpis, strict=True):
    bars = ax.bar(
        ["Artisanal", "Eco"],
        [v_art, v_eco],
        color=["#993C1D", "#0F6E56"],
        edgecolor="white",
        width=0.65,
    )
    # Annotate bars
    for b, v in zip(bars, [v_art, v_eco], strict=True):
        ax.text(
            b.get_x() + b.get_width() / 2,
            b.get_height(),
            f"{v:.1f}" if v < 100 else f"{v:.0f}",
            ha="center", va="bottom", fontsize=9.5, fontweight="bold",
        )
    # Compute delta
    if better == "lower":
        delta = (v_art - v_eco) / v_art * 100.0
        verb = "↓"
    else:
        delta = (v_eco - v_art) / v_art * 100.0
        verb = "↑"
    ax.set_title(label, fontsize=10.5, fontweight="bold")
    ax.text(
        0.5, -0.18,
        f"{verb} {abs(delta):.0f} %",
        transform=ax.transAxes, ha="center",
        fontsize=12, fontweight="bold",
        color="#0F6E56" if (better == "lower" and delta > 0) or (better == "higher" and delta > 0) else "#993C1D",
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="x", labelsize=10)
    ax.tick_params(axis="y", labelsize=9)
    ax.grid(axis="y", alpha=0.25, linewidth=0.6)
    ax.set_ylim(0, max(v_art, v_eco) * 1.20)

fig.suptitle(
    "Industrial EcoFurnace · Before / After KPI summary  ·  computed from data/bronze/",
    fontsize=12.5, fontweight="bold", y=1.04,
)
fig.tight_layout()
fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved: {OUT}")
