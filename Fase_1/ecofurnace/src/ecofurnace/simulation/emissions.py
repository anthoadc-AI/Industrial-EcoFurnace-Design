"""Generate continuous-emissions-monitoring (CEMS) records for a batch.

Approach
--------
1. Compute fuel mass flow from the physics trajectory (same back-out as the
   sensor module).
2. Multiply by raw emission factors per kg of fuel → uncontrolled stack rate.
3. Apply the kiln's emissions-treatment efficiency (bag filter + scrubber on
   the eco kiln; essentially nothing on the artisanal kiln).
4. Add measurement noise. Concentrations are quantised to typical analyser
   resolution.

Outputs are sampled at 15-minute cadence and reported as:

* ``co2_kg_h``         — fuel-derived CO₂ flux
* ``pm_mg_m3``, ``nox_mg_m3``, ``so2_mg_m3``, ``voc_mg_m3``  — stack concentrations
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from ecofurnace.config import KilnConfig
from ecofurnace.simulation.kiln_physics import BatchTrajectory

# Volumetric flue-gas flow [Nm³/h] per kg of fuel burned.
# Stoichiometric for biomass at λ ≈ 1.6 → ≈ 11 Nm³/kg.
_FLUE_GAS_NM3_PER_KG_FUEL: float = 11.0


def sample_emissions_stream(
    traj: BatchTrajectory,
    cfg: KilnConfig,
    rng: np.random.Generator,
    interval_minutes: int = 15,
) -> pd.DataFrame:
    interval_s = interval_minutes * 60
    t_grid_s = np.arange(0, traj.duration_s + 1, interval_s, dtype=float)
    if t_grid_s[-1] > traj.duration_s:
        t_grid_s = t_grid_s[:-1]
    n = len(t_grid_s)
    if n == 0:
        return pd.DataFrame()

    # Re-derive fuel rate from delivered Q (the trajectory's source of truth).
    Q_burner_interp = np.interp(t_grid_s, traj.t_s, traj.Q_burner_W)
    LHV_J = cfg.fuel_LHV_MJ_per_kg * 1e6
    eff_factor = cfg.burner_efficiency * (1.0 + cfg.heat_recirc_fraction)
    fuel_kg_s = Q_burner_interp / (LHV_J * eff_factor)
    fuel_kg_h = fuel_kg_s * 3600.0

    # Stack volumetric flow (used to convert kg/h → mg/m³)
    flue_nm3_h = fuel_kg_h * _FLUE_GAS_NM3_PER_KG_FUEL

    # Treatment efficiency cuts only PM/NOx/SO2/VOC (not CO₂).
    keep = 1.0 - cfg.emissions_treatment_efficiency

    # Avoid divide-by-zero at trajectory tails (Q ≈ 0 between batches).
    safe_flue = np.where(flue_nm3_h > 1e-3, flue_nm3_h, np.nan)

    co2_kg_h = fuel_kg_h * cfg.co2_factor_kg_per_kg_fuel
    pm_kg_h = fuel_kg_h * (cfg.pm_factor_g_per_kg_fuel * 1e-3) * keep
    nox_kg_h = fuel_kg_h * (cfg.nox_factor_g_per_kg_fuel * 1e-3) * keep
    so2_kg_h = fuel_kg_h * (cfg.so2_factor_g_per_kg_fuel * 1e-3) * keep
    voc_kg_h = fuel_kg_h * (cfg.voc_factor_g_per_kg_fuel * 1e-3) * keep

    # mg/m³ = (kg/h × 1e6 mg/kg) / (m³/h)
    pm_mg_m3 = (pm_kg_h * 1e6) / safe_flue
    nox_mg_m3 = (nox_kg_h * 1e6) / safe_flue
    so2_mg_m3 = (so2_kg_h * 1e6) / safe_flue
    voc_mg_m3 = (voc_kg_h * 1e6) / safe_flue

    # Multiplicative log-normal analyser noise (lower bound on measurement)
    def _noisy(x: np.ndarray, sigma: float) -> np.ndarray:
        n_pts = len(x)
        return np.where(np.isnan(x), 0.0, x * np.exp(rng.normal(0.0, sigma, n_pts)))

    timestamps = [traj.start_ts + timedelta(seconds=float(s)) for s in t_grid_s]

    return pd.DataFrame(
        {
            "ts": timestamps,
            "kiln_id": traj.kiln_id,
            "batch_id": traj.batch_id,
            "co2_kg_h": np.round(_noisy(co2_kg_h, 0.04), 2),
            "pm_mg_m3": np.round(_noisy(pm_mg_m3, 0.10), 1),
            "nox_mg_m3": np.round(_noisy(nox_mg_m3, 0.07), 1),
            "so2_mg_m3": np.round(_noisy(so2_mg_m3, 0.08), 1),
            "voc_mg_m3": np.round(_noisy(voc_mg_m3, 0.10), 1),
        }
    )
