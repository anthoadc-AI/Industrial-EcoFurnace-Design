"""Property-based & deterministic tests for the kiln physics simulator.

Every assertion encodes a physical invariant that must hold *regardless
of the parametrisation* — so when someone tweaks Arrhenius or insulation
constants, these tests still pass (or fail loudly with a real reason).
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from ecofurnace.config import (
    ARTISANAL_PRE,
    ECO_POST,
    KELVIN,
    KilnConfig,
)
from ecofurnace.simulation.kiln_physics import (
    KilnBatchSimulator,
    trajectory_to_dataframe,
)

CONFIGS = [ARTISANAL_PRE, ECO_POST]


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(20190718)


# ----------------------------------------------------------------------
# Invariants of a single batch
# ----------------------------------------------------------------------
@pytest.mark.parametrize("cfg", CONFIGS, ids=lambda c: c.label)
def test_mass_monotonic_decreasing(cfg: KilnConfig, rng: np.random.Generator) -> None:
    """Char mass must be strictly non-increasing — no carbon spawns."""
    sim = KilnBatchSimulator(cfg, rng)
    traj = sim.simulate_batch(start_ts=datetime(2019, 5, 1, 8, 0), batch_id="T1")
    diffs = np.diff(traj.m_char_kg)
    assert (diffs <= 1e-6).all(), "Char mass increased between integrator steps"


@pytest.mark.parametrize("cfg", CONFIGS, ids=lambda c: c.label)
def test_temperature_bounded(cfg: KilnConfig, rng: np.random.Generator) -> None:
    """T should never exceed the burner's adiabatic ceiling, never below ambient."""
    sim = KilnBatchSimulator(cfg, rng)
    traj = sim.simulate_batch(start_ts=datetime(2019, 5, 1, 8, 0), batch_id="T2")
    T_C = traj.T_K - KELVIN
    assert T_C.min() >= cfg.ambient_T_C - 1.0
    # Generous ceiling — adiabatic flame temps for biomass are < 2000 °C.
    assert T_C.max() < 1500.0
    # Should reach within 25 °C of setpoint (controllers saturate near setpoint).
    assert T_C.max() >= cfg.setpoint_T_C - 25.0


@pytest.mark.parametrize("cfg", CONFIGS, ids=lambda c: c.label)
def test_burn_off_target_hit(cfg: KilnConfig, rng: np.random.Generator) -> None:
    """Either we hit the burn-off target, or we max-out residence time."""
    sim = KilnBatchSimulator(cfg, rng)
    traj = sim.simulate_batch(start_ts=datetime(2019, 5, 1, 8, 0), batch_id="T3")
    hit_target = abs(traj.burn_off_fraction - cfg.target_burn_off) < 0.01
    hit_timeout = abs(traj.duration_s - cfg.max_residence_h * 3600.0) < 60.0
    assert hit_target or hit_timeout


@pytest.mark.parametrize("cfg", CONFIGS, ids=lambda c: c.label)
def test_burner_power_saturated_during_warmup(cfg: KilnConfig, rng: np.random.Generator) -> None:
    """During heat-up the controller should saturate at Q_max."""
    sim = KilnBatchSimulator(cfg, rng)
    traj = sim.simulate_batch(start_ts=datetime(2019, 5, 1, 8, 0), batch_id="T4")
    Q_max_W = cfg.burner_max_Q_kW * 1000.0 * (1.0 + cfg.heat_recirc_fraction)
    # Some fraction of the trajectory should be at saturation
    saturated_steps = (traj.Q_burner_W >= 0.99 * Q_max_W).sum()
    assert saturated_steps >= 5


# ----------------------------------------------------------------------
# Reproducibility & comparison
# ----------------------------------------------------------------------
def test_reproducibility() -> None:
    """Same seed → bit-identical trajectories."""
    rng_a = np.random.default_rng(1)
    rng_b = np.random.default_rng(1)
    a = KilnBatchSimulator(ECO_POST, rng_a).simulate_batch(
        start_ts=datetime(2019, 7, 1, 8, 0), batch_id="A"
    )
    b = KilnBatchSimulator(ECO_POST, rng_b).simulate_batch(
        start_ts=datetime(2019, 7, 1, 8, 0), batch_id="B"
    )
    np.testing.assert_array_equal(a.T_K, b.T_K)
    np.testing.assert_array_equal(a.m_char_kg, b.m_char_kg)


def test_eco_kiln_more_efficient(rng: np.random.Generator) -> None:
    """The whole point of the project: per-kg-AC fuel must drop materially."""
    rng2 = np.random.default_rng(rng.integers(2**32))
    art = KilnBatchSimulator(ARTISANAL_PRE, rng).simulate_batch(
        start_ts=datetime(2019, 5, 1, 8, 0), batch_id="ART"
    )
    eco = KilnBatchSimulator(ECO_POST, rng2).simulate_batch(
        start_ts=datetime(2019, 7, 1, 8, 0), batch_id="ECO"
    )
    art_intensity = art.fuel_consumed_kg(
        ARTISANAL_PRE.fuel_LHV_MJ_per_kg,
        ARTISANAL_PRE.burner_efficiency,
        ARTISANAL_PRE.heat_recirc_fraction,
    ) / art.ac_output_kg
    eco_intensity = eco.fuel_consumed_kg(
        ECO_POST.fuel_LHV_MJ_per_kg,
        ECO_POST.burner_efficiency,
        ECO_POST.heat_recirc_fraction,
    ) / eco.ac_output_kg
    # Expect at least 25 % reduction (project KPI).
    assert eco_intensity < 0.75 * art_intensity, (
        f"Eco kiln only {eco_intensity:.3f} vs artisanal {art_intensity:.3f}"
    )


# ----------------------------------------------------------------------
# Trajectory → DataFrame contract
# ----------------------------------------------------------------------
def test_trajectory_dataframe_schema(rng: np.random.Generator) -> None:
    sim = KilnBatchSimulator(ECO_POST, rng)
    traj = sim.simulate_batch(start_ts=datetime(2019, 7, 1, 8, 0), batch_id="DF")
    df = trajectory_to_dataframe(traj)

    expected_cols = {
        "ts", "kiln_id", "batch_id", "t_elapsed_s",
        "T_internal_C", "m_char_kg", "burn_off_fraction",
        "Q_burner_W", "Q_loss_W", "Q_rxn_W",
    }
    assert set(df.columns) == expected_cols
    assert len(df) > 10
    assert df["burn_off_fraction"].between(0.0, 1.0).all()
    assert (df["Q_burner_W"] >= 0).all()
