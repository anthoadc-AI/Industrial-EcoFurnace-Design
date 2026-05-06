"""Sample a :class:`BatchTrajectory` at instrumentation cadence with realistic noise.

The physics module produces continuous-time arrays. Real sensors sample at fixed
intervals (5 min for thermocouples, 15 min for stack analysers) and contribute
several noise sources:

* **Thermocouple jitter** — independent Gaussian, σ ≈ 1.5 °C class-1 type-K.
* **Process drift** — slow AR(1) (φ ≈ 0.85) on internal T, mimicking
  refractory expansion and burner-air-ratio shifts.
* **Pressure / O₂** — derived signals with their own AR(1) processes anchored
  to operating regime (heat-up vs hold).
* **Quantization** — instruments report at 1 °C / 0.1 kPa resolution.

All sensor records carry ``kiln_id``, ``batch_id`` and a wall-clock ``ts`` so
downstream silver joins are unambiguous.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from ecofurnace.config import KELVIN, KilnConfig
from ecofurnace.simulation.kiln_physics import BatchTrajectory


def _ar1_noise(n: int, phi: float, sigma: float, rng: np.random.Generator) -> np.ndarray:
    """First-order autoregressive noise — captures persistence in process drift."""
    eps = rng.normal(0.0, sigma, size=n)
    x = np.empty(n)
    x[0] = eps[0] / np.sqrt(1.0 - phi**2)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + eps[i]
    return x


def sample_sensor_stream(
    traj: BatchTrajectory,
    cfg: KilnConfig,
    rng: np.random.Generator,
    interval_seconds: int = 300,
) -> pd.DataFrame:
    """Produce a 5-minute sensor record DataFrame for a batch.

    Columns
    -------
    ts                   : wall-clock timestamp (UTC-naive, batch start tz)
    kiln_id, batch_id    : foreign keys for downstream joins
    T_internal_C         : thermocouple reading (with noise + quantisation)
    T_external_C         : skin temperature (single AR(1) process)
    pressure_kPa         : differential pressure across kiln draft
    O2_pct               : flue-gas O₂ (combustion control proxy)
    fuel_flow_kg_h       : burner mass flow inferred from Q_burner
    """

    # --- Resample physics trajectory at the sensor cadence ---
    t_grid_s = np.arange(0, traj.duration_s + 1, interval_seconds, dtype=float)
    if t_grid_s[-1] > traj.duration_s:
        t_grid_s = t_grid_s[:-1]
    n = len(t_grid_s)
    if n == 0:
        return pd.DataFrame()

    T_K_interp = np.interp(t_grid_s, traj.t_s, traj.T_K)
    T_int_C = T_K_interp - KELVIN
    Q_burner_interp = np.interp(t_grid_s, traj.t_s, traj.Q_burner_W)

    # --- Noise channels ---
    drift = _ar1_noise(n, phi=0.85, sigma=2.0, rng=rng)
    tc_noise = rng.normal(0.0, 1.5, size=n)  # type-K class-1
    T_int_obs = T_int_C + drift + tc_noise

    # External (skin) temperature — proportional to internal with its own drift.
    # Eco kiln has thicker insulation → much lower skin T.
    T_amb = cfg.ambient_T_C
    skin_factor = 0.05 + 0.20 * (cfg.overall_U_W_m2K / 5.0)
    T_ext_obs = T_amb + skin_factor * (T_int_C - T_amb) + _ar1_noise(n, 0.7, 1.2, rng)

    # Pressure — slight negative draft, jitter from fan dynamics.
    p_base = -0.5  # kPa relative to atmosphere
    p_obs = p_base + _ar1_noise(n, 0.9, 0.08, rng) + rng.normal(0.0, 0.04, size=n)

    # Flue-gas O₂ — artisanal runs lean+leaky, eco is tightly controlled.
    o2_setpoint = 9.5 if cfg.label == "artisanal_pre" else 4.5
    o2_obs = (
        o2_setpoint
        + _ar1_noise(n, 0.92, 0.4 if cfg.label == "artisanal_pre" else 0.15, rng)
        + rng.normal(0, 0.2, size=n)
    )
    o2_obs = np.clip(o2_obs, 0.5, 21.0)

    # Fuel flow [kg/h] from delivered Q (back-out raw fuel rate).
    LHV_J_per_kg = cfg.fuel_LHV_MJ_per_kg * 1e6
    eff_factor = cfg.burner_efficiency * (1.0 + cfg.heat_recirc_fraction)
    fuel_kg_s = Q_burner_interp / (LHV_J_per_kg * eff_factor)
    fuel_kg_h = fuel_kg_s * 3600.0
    fuel_kg_h_obs = fuel_kg_h * (1.0 + rng.normal(0, 0.03, size=n))  # ±3% meter

    timestamps = [traj.start_ts + timedelta(seconds=float(s)) for s in t_grid_s]

    return pd.DataFrame(
        {
            "ts": timestamps,
            "kiln_id": traj.kiln_id,
            "batch_id": traj.batch_id,
            # Quantised to instrument resolution
            "T_internal_C": np.round(T_int_obs, 1),
            "T_external_C": np.round(T_ext_obs, 1),
            "pressure_kPa": np.round(p_obs, 2),
            "O2_pct": np.round(o2_obs, 2),
            "fuel_flow_kg_h": np.round(np.maximum(fuel_kg_h_obs, 0.0), 2),
        }
    )
