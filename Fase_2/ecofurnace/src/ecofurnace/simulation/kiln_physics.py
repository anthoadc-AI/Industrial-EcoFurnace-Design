"""Physics-rigorous batch simulation of an activated-carbon kiln.

The model resolves a coupled energy + mass-balance ODE for a single batch:

    Energy:   m_th · dT/dt = Q_burner_eff(T) − Q_loss(T) − r · ΔH_rxn
    Mass  :   dm_char/dt   = − r
    where     r = k(T) · m_char        (first-order in remaining char)
              k(T) = A · exp(−Eₐ / R T)  (Arrhenius)

Inputs come from :class:`ecofurnace.config.KilnConfig`. The integrator is
`scipy.integrate.solve_ivp` with the LSODA method (auto-switches between
non-stiff and stiff regimes — robust across the heat-up + hold transition).

A batch ends when the operator-targeted burn-off is reached **or** when the
maximum residence time elapses, whichever comes first. The simulator exposes
the full trajectory, which downstream modules (:mod:`sensor_streams`,
:mod:`emissions`) sample to produce realistic measurement records.

References
----------
* Marsh, H. & Rodríguez-Reinoso, F. *Activated Carbon* (Elsevier, 2006).
* Smith, I. W. *Combustion and Flame* 17:303-314 (1978).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy.integrate import solve_ivp

from ecofurnace.config import KELVIN, R_GAS, KilnConfig

# --- Numerical knobs ----------------------------------------------
_MAX_STEP_S: float = 30.0      # 30-second integrator cap → smooth event detection
_RTOL: float = 1e-6
_ATOL: float = 1e-3


@dataclass(slots=True)
class BatchTrajectory:
    """Continuous-time output of a single batch simulation.

    Time is stored in **seconds since batch start**. Convert to wall-clock
    using :attr:`start_ts` when emitting downstream records.
    """

    start_ts: datetime
    kiln_id: str
    batch_id: str

    # Trajectory arrays (1-D, same length)
    t_s: np.ndarray
    T_K: np.ndarray
    m_char_kg: np.ndarray
    Q_burner_W: np.ndarray
    Q_loss_W: np.ndarray
    Q_rxn_W: np.ndarray

    # Closed-form derived
    char_charge_kg: float = field(default=0.0)

    @property
    def duration_s(self) -> float:
        return float(self.t_s[-1])

    @property
    def burn_off_fraction(self) -> float:
        return float(1.0 - self.m_char_kg[-1] / self.char_charge_kg)

    @property
    def ac_output_kg(self) -> float:
        """Activated-carbon mass remaining after burn-off."""
        return float(self.m_char_kg[-1])

    @property
    def end_ts(self) -> datetime:
        return self.start_ts + timedelta(seconds=self.duration_s)

    def fuel_consumed_kg(
        self,
        fuel_LHV_MJ_per_kg: float,
        efficiency: float,
        heat_recirc_fraction: float = 0.0,
    ) -> float:
        """Integrate burner power over time → fuel mass consumed [kg].

        ``Q_burner_W`` already includes both burner efficiency and the
        flue-gas heat-recirculation bonus (it is the heat *delivered to the
        kiln envelope*). To back out raw fuel mass we therefore divide by
        both factors before dividing by the lower heating value::

            ṁ_fuel = Q_in_kiln / (LHV · η · (1 + f_recirc))
        """
        # Trapezoidal integration of Q_burner_W (J/s) → energy [J]
        E_delivered_J = float(np.trapezoid(self.Q_burner_W, self.t_s))
        E_fuel_J = E_delivered_J / (efficiency * (1.0 + heat_recirc_fraction))
        return E_fuel_J / (fuel_LHV_MJ_per_kg * 1e6)


class KilnBatchSimulator:
    """Stateful simulator for a single kiln configuration.

    Uses an internal :class:`numpy.random.Generator` so that batch-to-batch
    variability (initial T, charge mass, ramp jitter) is reproducible.
    """

    # Proportional gain for burner control [W / K]. Tuned so that the
    # burner saturates at Q_max while T < T_setpoint − ΔT_band.
    _CONTROL_BAND_K: float = 25.0

    def __init__(self, config: KilnConfig, rng: np.random.Generator) -> None:
        self.cfg = config
        self.rng = rng
        # Effective burner gain so Kp · band ≈ Q_max
        self._Kp_W_per_K = (self.cfg.burner_max_Q_kW * 1_000.0) / self._CONTROL_BAND_K

    # ------------------------------------------------------------------
    # Physics primitives
    # ------------------------------------------------------------------
    def _arrhenius_k(self, T_K: float | np.ndarray) -> float | np.ndarray:
        """Arrhenius rate constant [1/s]."""
        return self.cfg.arrhenius_A * np.exp(
            -self.cfg.arrhenius_Ea_J_per_mol / (R_GAS * T_K)
        )

    def _heat_loss_W(self, T_K: float) -> float:
        """Lumped heat loss to ambient through walls [W]."""
        T_amb_K = self.cfg.ambient_T_C + KELVIN
        return self.cfg.overall_U_W_m2K * self.cfg.wall_area_m2 * (T_K - T_amb_K)

    def _burner_power_W(self, T_K: float) -> float:
        """Delivered thermal power [W] under proportional control with saturation.

        The flue-gas recirculation of the eco kiln is modeled as a
        multiplicative boost on the *delivered* heat for the same fuel.
        """
        T_set_K = self.cfg.setpoint_T_C + KELVIN
        Q_demand_W = self._Kp_W_per_K * (T_set_K - T_K)
        Q_max_W = self.cfg.burner_max_Q_kW * 1_000.0
        Q_in_W = float(np.clip(Q_demand_W, 0.0, Q_max_W))
        # Heat recirculation: same fuel, more delivered heat.
        return Q_in_W * (1.0 + self.cfg.heat_recirc_fraction)

    def _reaction_rate_kg_s(self, T_K: float, m_char_kg: float) -> float:
        return float(self._arrhenius_k(T_K)) * max(m_char_kg, 0.0)

    # ------------------------------------------------------------------
    # ODE right-hand side
    # ------------------------------------------------------------------
    def _rhs(self, t: float, y: np.ndarray) -> np.ndarray:
        T_K, m_char = float(y[0]), float(y[1])
        r_kg_s = self._reaction_rate_kg_s(T_K, m_char)

        Q_in = self._burner_power_W(T_K)
        Q_loss = self._heat_loss_W(T_K)
        # Heat sink from endothermic reaction:
        #   ΔH [MJ/kg C] · 1e6 · r [kg/s] → W
        Q_rxn = self.cfg.delta_H_rxn_MJ_per_kg_C * 1e6 * r_kg_s

        dT_dt = (Q_in - Q_loss - Q_rxn) / self.cfg.thermal_mass_J_per_K
        dm_dt = -r_kg_s
        return np.array([dT_dt, dm_dt])

    # ------------------------------------------------------------------
    # Simulation entry point
    # ------------------------------------------------------------------
    def simulate_batch(
        self,
        start_ts: datetime,
        batch_id: str,
        T_initial_C: float | None = None,
        charge_kg: float | None = None,
    ) -> BatchTrajectory:
        """Run a single batch from ``start_ts`` until burn-off target or timeout."""

        # --- Initial conditions with realistic operator/process jitter ---
        if T_initial_C is None:
            # Idle T sits 200–280 °C below setpoint depending on dwell time
            T_initial_C = float(
                self.cfg.setpoint_T_C - self.rng.uniform(220.0, 290.0)
            )
        if charge_kg is None:
            charge_kg = float(
                self.cfg.char_charge_kg_per_batch
                * self.rng.normal(loc=1.0, scale=0.025)  # ±2.5% mass jitter
            )

        T0_K = T_initial_C + KELVIN
        y0 = np.array([T0_K, charge_kg])

        # --- Stop conditions (events) ---
        target_remaining = (1.0 - self.cfg.target_burn_off) * charge_kg

        def _burn_off_event(_t: float, y: np.ndarray) -> float:
            return float(y[1] - target_remaining)

        _burn_off_event.terminal = True
        _burn_off_event.direction = -1  # crossing from above

        t_max_s = self.cfg.max_residence_h * 3600.0

        # --- Integrate ---
        sol = solve_ivp(
            fun=self._rhs,
            t_span=(0.0, t_max_s),
            y0=y0,
            method="LSODA",
            events=_burn_off_event,
            max_step=_MAX_STEP_S,
            rtol=_RTOL,
            atol=_ATOL,
            dense_output=False,
        )
        if not sol.success:
            raise RuntimeError(f"ODE solver failed: {sol.message}")

        t_s = sol.t
        T_K = sol.y[0]
        m_char = sol.y[1]

        # --- Post-compute Q channels for downstream sensor sampling ---
        Q_burner = np.array([self._burner_power_W(t) for t in T_K])
        Q_loss = np.array([self._heat_loss_W(t) for t in T_K])
        rates = np.array(
            [self._reaction_rate_kg_s(t, m) for t, m in zip(T_K, m_char, strict=True)]
        )
        Q_rxn = self.cfg.delta_H_rxn_MJ_per_kg_C * 1e6 * rates

        return BatchTrajectory(
            start_ts=start_ts,
            kiln_id=self.cfg.kiln_id,
            batch_id=batch_id,
            t_s=t_s,
            T_K=T_K,
            m_char_kg=m_char,
            Q_burner_W=Q_burner,
            Q_loss_W=Q_loss,
            Q_rxn_W=Q_rxn,
            char_charge_kg=charge_kg,
        )


# ----------------------------------------------------------------------
# Convenience helpers for downstream modules / notebooks
# ----------------------------------------------------------------------
def trajectory_to_dataframe(traj: BatchTrajectory) -> pd.DataFrame:
    """Flatten a :class:`BatchTrajectory` into a tidy DataFrame.

    One row per integrator step; columns include wall-clock timestamp and
    derived quantities (Celsius temperature, burn-off fraction).
    """
    timestamps = [traj.start_ts + timedelta(seconds=float(t)) for t in traj.t_s]
    return pd.DataFrame(
        {
            "ts": timestamps,
            "kiln_id": traj.kiln_id,
            "batch_id": traj.batch_id,
            "t_elapsed_s": traj.t_s,
            "T_internal_C": traj.T_K - KELVIN,
            "m_char_kg": traj.m_char_kg,
            "burn_off_fraction": 1.0 - (traj.m_char_kg / traj.char_charge_kg),
            "Q_burner_W": traj.Q_burner_W,
            "Q_loss_W": traj.Q_loss_W,
            "Q_rxn_W": traj.Q_rxn_W,
        }
    )
