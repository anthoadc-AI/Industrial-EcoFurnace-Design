"""Generate a physics-validation figure for ``docs/images/``.

Plots a single batch trajectory for each kiln configuration on a shared
time axis: temperature, char mass, and burner power. The figure is a
deliberate **sanity check artifact** — if the medallion data is wrong,
this is where it shows.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from ecofurnace.config import ARTISANAL_PRE, ECO_POST, KELVIN, REPORTS_DIR
from ecofurnace.simulation.kiln_physics import KilnBatchSimulator

OUT = REPORTS_DIR / "figures" / "physics_validation.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

fig, axes = plt.subplots(3, 1, figsize=(10, 8.5), sharex=True)
colors = {"artisanal_pre": "#993C1D", "eco_post": "#0F6E56"}
labels = {"artisanal_pre": "Artisanal kiln (pre-2019)",
          "eco_post": "Eco kiln (post-retrofit)"}

for cfg in (ARTISANAL_PRE, ECO_POST):
    sim = KilnBatchSimulator(cfg, np.random.default_rng(42))
    traj = sim.simulate_batch(start_ts=datetime(2019, 5, 1, 8, 0), batch_id="DEMO")
    t_h = traj.t_s / 3600.0
    c = colors[cfg.label]
    lbl = labels[cfg.label]

    axes[0].plot(t_h, traj.T_K - KELVIN, color=c, linewidth=1.6, label=lbl)
    axes[0].axhline(cfg.setpoint_T_C, color=c, linestyle=":", alpha=0.5, linewidth=1)

    axes[1].plot(t_h, traj.m_char_kg, color=c, linewidth=1.6, label=lbl)

    axes[2].plot(t_h, traj.Q_burner_W / 1e3, color=c, linewidth=1.6, label=lbl)

axes[0].set_ylabel("Temperature [°C]")
axes[0].set_title("Single-batch physics trajectory · Arrhenius + energy balance",
                  fontsize=12, fontweight="bold", loc="left")
axes[0].grid(alpha=0.3)
axes[0].legend(loc="lower right", frameon=False)

axes[1].set_ylabel("Char mass [kg]")
axes[1].grid(alpha=0.3)

axes[2].set_ylabel("Burner power delivered [kW]")
axes[2].set_xlabel("Time since batch start [h]")
axes[2].grid(alpha=0.3)

# Annotation: setpoints
axes[0].text(0.01, 0.95, "Dotted line = operating setpoint",
             transform=axes[0].transAxes, fontsize=9,
             color="#444", verticalalignment="top")

fig.tight_layout()
fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved: {OUT}")
