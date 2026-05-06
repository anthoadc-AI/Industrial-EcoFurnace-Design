"""Typed configuration for EcoFurnace.

All runtime parameters live here. Override via environment variables
prefixed with ``ECOFURNACE_`` and double-underscore for nested fields,
e.g. ``ECOFURNACE_SIMULATION__N_DAYS=30``.

The two kiln configurations encode the **before / after** comparison
that the project documents:

- ``ARTISANAL_PRE``  — the original artisanal kiln (Feb 2019).
- ``ECO_POST``       — the retrofitted ecological kiln (Jul 2019).

Parameters are taken from the activated-carbon kiln engineering
literature (Marsh & Rodríguez-Reinoso, *Activated Carbon*, 2006;
Smith, *Combustion and Flame*, 1978) and cross-checked against the
INGEDAV S.R.L. project closure report.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# --- Physical constants -------------------------------------------
R_GAS: float = 8.31446261815324      # J / (mol·K) — universal gas constant
T_REF_K: float = 273.15              # Celsius/Kelvin offset
KELVIN = T_REF_K                     # alias for readability
M_C: float = 12.011e-3               # kg / mol — molar mass of carbon

# --- Project paths ------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
DATA_DIR: Path = PROJECT_ROOT / "data"
BRONZE_DIR: Path = DATA_DIR / "bronze"
SILVER_DIR: Path = DATA_DIR / "silver"
GOLD_DIR: Path = DATA_DIR / "gold"
REPORTS_DIR: Path = PROJECT_ROOT / "reports"


# =================================================================
# Kiln configuration
# =================================================================
class KilnConfig(BaseModel):
    """Static parameters of a single physical kiln configuration."""

    kiln_id: str
    label: Literal["artisanal_pre", "eco_post"]

    # --- Geometry / thermal mass ---
    volume_m3: float = Field(gt=0, description="Internal usable volume [m³]")
    wall_area_m2: float = Field(gt=0, description="Heat-loss surface [m²]")
    thermal_mass_J_per_K: float = Field(
        gt=0, description="m·cp of refractory + structural mass [J/K]"
    )

    # --- Heat losses ---
    overall_U_W_m2K: float = Field(
        gt=0, description="Overall heat-transfer coefficient through walls [W/(m²·K)]"
    )
    ambient_T_C: float = 22.0

    # --- Burner ---
    burner_max_Q_kW: float = Field(gt=0, description="Maximum thermal output [kW]")
    burner_efficiency: float = Field(gt=0, le=1.0)
    fuel_LHV_MJ_per_kg: float = Field(
        gt=0, description="Lower heating value of the fuel [MJ/kg]"
    )

    # --- Heat recirculation (eco kiln only) ---
    heat_recirc_fraction: float = Field(
        ge=0, le=0.6, description="Fraction of flue-gas enthalpy recovered"
    )

    # --- Activation kinetics (Arrhenius) ---
    # k = A · exp(-Ea / R T) — first-order in remaining char mass.
    arrhenius_A: float = Field(gt=0, description="Pre-exponential factor [1/s]")
    arrhenius_Ea_J_per_mol: float = Field(gt=0, description="Activation energy [J/mol]")
    delta_H_rxn_MJ_per_kg_C: float = Field(
        gt=0,
        description="Endothermic heat of the steam–carbon reaction per kg of C reacted",
    )

    # --- Burn-off → AC mass yield ---
    target_burn_off: float = Field(
        gt=0, lt=1.0,
        description="Operator-targeted burn-off fraction (drives AC pore development)",
    )

    # --- Operating envelope ---
    setpoint_T_C: float
    ramp_rate_C_per_min: float = Field(gt=0)
    max_residence_h: float = Field(gt=0)

    # --- Emissions (raw factors, before any treatment) ---
    co2_factor_kg_per_kg_fuel: float
    pm_factor_g_per_kg_fuel: float
    nox_factor_g_per_kg_fuel: float
    so2_factor_g_per_kg_fuel: float
    voc_factor_g_per_kg_fuel: float
    emissions_treatment_efficiency: float = Field(
        ge=0, le=1.0,
        description="Fraction of PM/NOx/SO2/VOC removed by post-treatment system",
    )

    # --- Charge ---
    char_charge_kg_per_batch: float = Field(gt=0)

    @field_validator("ambient_T_C")
    @classmethod
    def _ambient_above_freezing(cls, v: float) -> float:
        if v < -20:
            raise ValueError("Ambient temperature unrealistically low.")
        return v


# --- Reference configurations -------------------------------------
# Numbers calibrated to the INGEDAV S.R.L. project documentation
# (320 → 500 kg/h capacity; 25% energy reduction; >80% GHG reduction).
ARTISANAL_PRE = KilnConfig(
    kiln_id="K-01-ART",
    label="artisanal_pre",
    volume_m3=8.0,
    wall_area_m2=24.0,
    thermal_mass_J_per_K=4.5e6,        # heavy refractory brick
    overall_U_W_m2K=4.8,                # poor insulation
    ambient_T_C=22.0,
    burner_max_Q_kW=900.0,
    burner_efficiency=0.62,
    fuel_LHV_MJ_per_kg=18.0,            # mixed firewood
    heat_recirc_fraction=0.0,
    arrhenius_A=8.0e5,                  # Marsh & Rodríguez-Reinoso (2006), steam-char
    arrhenius_Ea_J_per_mol=220_000.0,   # falls in 180–230 kJ/mol literature range
    delta_H_rxn_MJ_per_kg_C=10.92,      # 131 kJ/mol C / 12 g/mol
    target_burn_off=0.55,
    setpoint_T_C=860.0,
    ramp_rate_C_per_min=3.5,
    max_residence_h=5.5,
    char_charge_kg_per_batch=900.0,
    co2_factor_kg_per_kg_fuel=1.83,
    pm_factor_g_per_kg_fuel=12.5,
    nox_factor_g_per_kg_fuel=2.8,
    so2_factor_g_per_kg_fuel=0.6,
    voc_factor_g_per_kg_fuel=4.2,
    emissions_treatment_efficiency=0.05,  # essentially untreated
)

ECO_POST = KilnConfig(
    kiln_id="K-02-ECO",
    label="eco_post",
    volume_m3=10.0,
    wall_area_m2=27.5,
    thermal_mass_J_per_K=5.2e6,
    overall_U_W_m2K=0.85,                # ceramic-fiber + air-gap insulation
    ambient_T_C=22.0,
    burner_max_Q_kW=1_150.0,
    burner_efficiency=0.86,
    fuel_LHV_MJ_per_kg=18.0,
    heat_recirc_fraction=0.30,           # flue-gas heat exchanger
    arrhenius_A=8.0e5,                   # same chemistry, same char source
    arrhenius_Ea_J_per_mol=220_000.0,
    delta_H_rxn_MJ_per_kg_C=10.92,
    target_burn_off=0.55,
    setpoint_T_C=895.0,                  # tighter T → faster kinetics
    ramp_rate_C_per_min=4.5,
    max_residence_h=4.5,
    char_charge_kg_per_batch=1_500.0,
    co2_factor_kg_per_kg_fuel=1.83,
    pm_factor_g_per_kg_fuel=12.5,
    nox_factor_g_per_kg_fuel=2.8,
    so2_factor_g_per_kg_fuel=0.6,
    voc_factor_g_per_kg_fuel=4.2,
    emissions_treatment_efficiency=0.85,  # bag filter + scrubber
)


# =================================================================
# Simulation horizon & seed
# =================================================================
class SimulationConfig(BaseModel):
    """Window of operation, ingest schedule, and reproducibility seed."""

    artisanal_start: date = date(2019, 2, 17)
    artisanal_end: date = date(2019, 6, 14)
    eco_start: date = date(2019, 7, 1)
    eco_end: date = date(2019, 12, 31)

    n_days: int | None = Field(
        default=None,
        description="If set, truncate each window to N days (handy for CI smoke tests).",
    )

    sensor_interval_seconds: int = 300         # 5-min readings during batches
    energy_meter_interval_minutes: int = 60    # hourly meter rollups
    emissions_interval_minutes: int = 15

    seed: int = 20190718  # commissioning date as seed


class FinancialConfig(BaseModel):
    """Parameters of the retrofit ROI / payback model.

    Numbers are illustrative and reflect typical Bolivian SME costs in
    2019. Override via ``ECOFURNACE_FINANCIAL__*`` env vars to run
    sensitivity analyses without code changes.
    """

    # --- One-time CAPEX of the retrofit ---
    capex_USD: float = Field(default=85_000.0, gt=0)

    # --- Operating prices ---
    fuel_price_USD_per_kg: float = Field(default=0.12, gt=0)         # firewood
    ac_price_USD_per_kg: float = Field(default=1.50, gt=0)           # market AC
    electricity_price_USD_per_kWh: float = Field(default=0.085, gt=0)

    # --- Avoided regulatory fines ---
    monthly_avoided_fine_USD: float = Field(default=500.0, ge=0)

    # --- Maintenance ---
    maintenance_cost_USD_per_event: float = Field(default=350.0, ge=0)
    statistical_bootstrap_iterations: int = Field(default=5_000, ge=200, le=50_000)


class Settings(BaseSettings):
    """Top-level settings, populated from env vars or .env."""

    model_config = SettingsConfigDict(
        env_prefix="ECOFURNACE_",
        env_nested_delimiter="__",
        case_sensitive=False,
    )

    project_root: Path = PROJECT_ROOT
    bronze_dir: Path = BRONZE_DIR
    silver_dir: Path = SILVER_DIR
    gold_dir: Path = GOLD_DIR

    simulation: SimulationConfig = SimulationConfig()
    financial: FinancialConfig = FinancialConfig()

    @property
    def kilns(self) -> list[KilnConfig]:
        return [ARTISANAL_PRE, ECO_POST]


_settings: Settings | None = None


def get_settings() -> Settings:
    """Lazy singleton accessor."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
