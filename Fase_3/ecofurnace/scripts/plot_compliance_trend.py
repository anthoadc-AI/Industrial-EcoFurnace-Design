"""Daily emissions-compliance trend per kiln.

Shows the percentage of 15-minute CEMS readings that fell within the
permit limits, day by day. Reads from the Gold mart so the chart is
trivially regenerable as the dataset grows.
"""
from __future__ import annotations

import duckdb
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from ecofurnace.config import REPORTS_DIR, get_settings

settings = get_settings()
db = settings.gold_dir / "marts.duckdb"
OUT = REPORTS_DIR / "figures" / "compliance_trend.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

con = duckdb.connect(str(db), read_only=True)
df = con.sql(
    "SELECT * FROM kpi_emissions_compliance ORDER BY date, kiln_id"
).df()
con.close()

df["date"] = pd.to_datetime(df["date"])

fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True)

# --- Top: PM compliance ---
ax = axes[0]
for label, color, marker in [("artisanal_pre", "#993C1D", "o"),
                              ("eco_post", "#0F6E56", "s")]:
    sub = df[df["kiln_label"] == label]
    if sub.empty:
        continue
    ax.plot(sub["date"], sub["pm_compliance_pct"], color=color, alpha=0.55,
            linewidth=1.0, marker=marker, markersize=3.5, label=label.replace("_", " "))
    # 7-day rolling mean
    if len(sub) >= 7:
        rolling = sub.set_index("date")["pm_compliance_pct"].rolling("7D").mean()
        ax.plot(rolling.index, rolling.values, color=color, linewidth=2.4, alpha=0.95)
ax.axhline(95, color="#444", linestyle=":", linewidth=1, alpha=0.6)
ax.text(df["date"].min(), 96, "95 % target", fontsize=8, color="#666")
ax.set_ylabel("PM compliance [%]", fontsize=10)
ax.set_title("Daily emissions compliance · % of 15-min readings within permit limits",
             fontsize=11, fontweight="bold", loc="left")
ax.set_ylim(-5, 110)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.grid(alpha=0.3, linewidth=0.6)
ax.legend(loc="center right", frameon=False, fontsize=9)

# --- Bottom: NOx compliance ---
ax = axes[1]
for label, color, marker in [("artisanal_pre", "#993C1D", "o"),
                              ("eco_post", "#0F6E56", "s")]:
    sub = df[df["kiln_label"] == label]
    if sub.empty:
        continue
    ax.plot(sub["date"], sub["nox_compliance_pct"], color=color, alpha=0.55,
            linewidth=1.0, marker=marker, markersize=3.5, label=label.replace("_", " "))
    if len(sub) >= 7:
        rolling = sub.set_index("date")["nox_compliance_pct"].rolling("7D").mean()
        ax.plot(rolling.index, rolling.values, color=color, linewidth=2.4, alpha=0.95)
ax.axhline(95, color="#444", linestyle=":", linewidth=1, alpha=0.6)
ax.set_ylabel("NOₓ compliance [%]", fontsize=10)
ax.set_xlabel("Date", fontsize=10)
ax.set_ylim(-5, 110)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.grid(alpha=0.3, linewidth=0.6)
ax.xaxis.set_major_locator(mdates.MonthLocator(interval=1))
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
plt.setp(ax.get_xticklabels(), rotation=0, ha="center")

# Annotate the retrofit boundary
boundary = pd.Timestamp("2019-06-30")
for ax in axes:
    ax.axvline(boundary, color="#666", linestyle="--", linewidth=1, alpha=0.5)
axes[0].text(
    boundary, 50, "  retrofit\n  cutover",
    fontsize=8.5, color="#666", va="center",
    bbox={"facecolor": "white", "edgecolor": "#999", "alpha": 0.9, "pad": 2.5},
)

fig.tight_layout()
fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved: {OUT}")
