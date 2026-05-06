"""Headline payback curve for the Gold layer.

Cumulative savings vs. CAPEX, with the break-even month annotated. Real
months are shown solid; projected months (extrapolated at the average
observed savings rate) are dashed.
"""
from __future__ import annotations

import duckdb
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from ecofurnace.config import REPORTS_DIR, get_settings

settings = get_settings()
db = settings.gold_dir / "marts.duckdb"
OUT = REPORTS_DIR / "figures" / "payback_curve.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

con = duckdb.connect(str(db), read_only=True)
df = con.sql(
    "SELECT * FROM financial_payback ORDER BY months_since_start"
).df()
con.close()

fig, ax = plt.subplots(figsize=(11, 5.5))

real = df[~df["is_projected"]]
proj = df[df["is_projected"]]

# Cumulative savings line
ax.plot(real["months_since_start"], real["cumulative_savings_USD"],
        marker="o", color="#0F6E56", linewidth=2.4, markersize=6,
        label="Cumulative savings (observed)")
if not proj.empty:
    # Connect last real to first projected for a clean line
    bridge_x = [real["months_since_start"].iloc[-1], proj["months_since_start"].iloc[0]]
    bridge_y = [real["cumulative_savings_USD"].iloc[-1], proj["cumulative_savings_USD"].iloc[0]]
    ax.plot(bridge_x, bridge_y, color="#0F6E56", linewidth=2.0, linestyle="--", alpha=0.7)
    ax.plot(proj["months_since_start"], proj["cumulative_savings_USD"],
            marker="o", color="#0F6E56", linewidth=2.0, markersize=4,
            linestyle="--", alpha=0.7,
            label="Cumulative savings (projected at avg rate)")

# CAPEX horizontal line
capex = float(df["capex_USD"].iloc[0])
ax.axhline(capex, color="#993C1D", linestyle=":", linewidth=2,
           label=f"CAPEX threshold = ${capex:,.0f}")

# Shade pre/post payback
ax.fill_between(df["months_since_start"], 0, df["cumulative_savings_USD"],
                where=df["cumulative_savings_USD"] <= capex,
                color="#993C1D", alpha=0.08)
ax.fill_between(df["months_since_start"], capex, df["cumulative_savings_USD"],
                where=df["cumulative_savings_USD"] > capex,
                color="#0F6E56", alpha=0.10)

# Payback marker
payback_row = df[df["is_payback_month"]]
if not payback_row.empty:
    pb = payback_row.iloc[0]
    ax.axvline(pb["months_since_start"], color="#444", linestyle="-.", linewidth=1)
    ax.scatter([pb["months_since_start"]], [pb["cumulative_savings_USD"]],
               s=180, color="#FFB300", edgecolor="black", linewidth=1.4, zorder=10)
    annotation = (
        f"Payback: month {int(pb['months_since_start'])}\n"
        f"({pb['month_start'].strftime('%b %Y')})\n"
        f"net position: +${pb['net_position_USD']:,.0f}"
    )
    ax.annotate(
        annotation,
        xy=(pb["months_since_start"], pb["cumulative_savings_USD"]),
        xytext=(pb["months_since_start"] - 5, capex + 18000),
        fontsize=10, fontweight="bold", color="#222",
        ha="center",
        arrowprops={"arrowstyle": "->", "color": "#444", "lw": 1.2},
        bbox={"boxstyle": "round,pad=0.5", "facecolor": "#FFF8DC", "edgecolor": "#999"},
    )

ax.set_xlabel("Months since retrofit commissioning", fontsize=11)
ax.set_ylabel("USD", fontsize=11)
ax.set_title("EcoFurnace retrofit payback curve", fontsize=13, fontweight="bold", loc="left")
ax.set_xlim(0.5, df["months_since_start"].max() + 0.5)
ax.set_ylim(0, max(df["cumulative_savings_USD"].max(), capex) * 1.18)
ax.grid(alpha=0.3, linewidth=0.6)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.legend(loc="upper left", frameon=False, fontsize=10)

# Annotation: avg monthly savings
avg_savings = float(real["monthly_savings_USD"].mean())
ax.text(
    0.99, 0.04,
    f"Avg observed savings: ${avg_savings:,.0f}/month\n(fuel + maintenance + avoided fines)",
    transform=ax.transAxes, ha="right", va="bottom",
    fontsize=9, color="#444",
    bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "#ccc"},
)

fig.tight_layout()
fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved: {OUT}")
