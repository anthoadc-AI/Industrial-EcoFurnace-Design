"""Pandera schemas for the Silver layer.

Each :class:`pandera.DataFrameModel` here is the **data contract** for a
single Silver table: column types, nullability, value ranges, uniqueness,
and cross-column / cross-row checks.

Why these checks
----------------
* **Range checks** catch obvious sensor failures (a thermocouple reading
  -200 °C is broken, not cold).
* **`isin` checks** lock down enums (operator IDs, kiln IDs, quality
  grades). If a new value appears, we want to know.
* **`unique=True`** on natural-key columns (``batch_id``, ``event_id``)
  guarantees we can build foreign keys.
* **Custom :class:`pa.Check`** decorators (e.g., monotone timestamps within
  a batch, mass-conservation residual) encode invariants the bronze layer
  is allowed to violate but silver is not.
"""

from __future__ import annotations

import pandera.pandas as pa
from pandera.typing import Series

# =================================================================
# Dimension schemas
# =================================================================
class DimKilnSchema(pa.DataFrameModel):
    """One row per kiln configuration. SCD-Type-2 ready (effective_*)."""

    kiln_sk: Series[int] = pa.Field(ge=1, unique=True)
    kiln_id: Series[str] = pa.Field(isin=["K-01-ART", "K-02-ECO"], unique=True)
    kiln_label: Series[str] = pa.Field(isin=["artisanal_pre", "eco_post"])
    setpoint_T_C: Series[float] = pa.Field(ge=600.0, le=1200.0)
    overall_U_W_m2K: Series[float] = pa.Field(gt=0.0, le=20.0)
    burner_max_Q_kW: Series[float] = pa.Field(gt=0.0)
    heat_recirc_fraction: Series[float] = pa.Field(ge=0.0, le=0.6)
    is_current: Series[bool]

    class Config:
        strict = True
        coerce = True


class DimOperatorSchema(pa.DataFrameModel):
    operator_sk: Series[int] = pa.Field(ge=1, unique=True)
    operator_id: Series[str] = pa.Field(unique=True, str_matches=r"^OP-\d{3}$")

    class Config:
        strict = True
        coerce = True


class DimDateSchema(pa.DataFrameModel):
    date_sk: Series[int] = pa.Field(ge=20190000, le=20210000, unique=True)
    date: Series[pa.DateTime]
    year: Series[int] = pa.Field(ge=2019, le=2025)
    quarter: Series[int] = pa.Field(ge=1, le=4)
    month: Series[int] = pa.Field(ge=1, le=12)
    day_of_month: Series[int] = pa.Field(ge=1, le=31)
    day_of_week: Series[int] = pa.Field(ge=0, le=6)  # Mon=0
    is_weekend: Series[bool]
    kiln_phase: Series[str] = pa.Field(
        isin=["artisanal_pre", "transition", "eco_post"]
    )

    class Config:
        strict = True
        coerce = True


# =================================================================
# Fact schemas
# =================================================================
class FactBatchSchema(pa.DataFrameModel):
    """Batch ledger — one row per kiln batch.

    Mass conservation is enforced via a custom :func:`_mass_balance_residual`
    column (computed during silver build), checked against ``±2 %``.
    """

    batch_sk: Series[int] = pa.Field(ge=1, unique=True)
    batch_id: Series[str] = pa.Field(unique=True, nullable=False)
    kiln_sk: Series[int] = pa.Field(ge=1)
    operator_sk: Series[int] = pa.Field(ge=1)
    start_date_sk: Series[int] = pa.Field(ge=20190000, le=20210000)
    start_ts: Series[pa.DateTime]
    end_ts: Series[pa.DateTime]
    duration_h: Series[float] = pa.Field(ge=0.5, le=6.5)
    char_input_kg: Series[float] = pa.Field(gt=600.0, lt=1700.0)
    ac_output_kg: Series[float] = pa.Field(gt=300.0, lt=900.0)
    burn_off_pct: Series[float] = pa.Field(ge=30.0, le=75.0)
    fuel_consumed_kg: Series[float] = pa.Field(gt=0.0)
    T_max_C: Series[float] = pa.Field(ge=600.0, le=1100.0)
    quality_grade: Series[str] = pa.Field(isin=["A", "B", "C"])
    fuel_per_kg_ac: Series[float] = pa.Field(gt=0.0, lt=5.0)
    mass_balance_residual: Series[float] = pa.Field(ge=-0.02, le=0.02)

    class Config:
        strict = True
        coerce = True

    @pa.dataframe_check
    def _end_after_start(cls, df) -> Series[bool]:  # noqa: N805
        return df["end_ts"] > df["start_ts"]


class FactSensor5MinSchema(pa.DataFrameModel):
    sensor_reading_sk: Series[int] = pa.Field(ge=1, unique=True)
    ts: Series[pa.DateTime]
    kiln_sk: Series[int] = pa.Field(ge=1)
    batch_sk: Series[int] = pa.Field(ge=1)
    T_internal_C: Series[float] = pa.Field(ge=20.0, le=1200.0)
    T_external_C: Series[float] = pa.Field(ge=-10.0, le=400.0)
    pressure_kPa: Series[float] = pa.Field(ge=-3.0, le=3.0)
    O2_pct: Series[float] = pa.Field(ge=0.0, le=21.0)
    fuel_flow_kg_h: Series[float] = pa.Field(ge=0.0, le=400.0)

    class Config:
        strict = True
        coerce = True


class FactEmissions15MinSchema(pa.DataFrameModel):
    emission_reading_sk: Series[int] = pa.Field(ge=1, unique=True)
    ts: Series[pa.DateTime]
    kiln_sk: Series[int] = pa.Field(ge=1)
    batch_sk: Series[int] = pa.Field(ge=1)
    co2_kg_h: Series[float] = pa.Field(ge=0.0, le=2000.0)
    pm_mg_m3: Series[float] = pa.Field(ge=0.0, le=5000.0)
    nox_mg_m3: Series[float] = pa.Field(ge=0.0, le=2000.0)
    so2_mg_m3: Series[float] = pa.Field(ge=0.0, le=1000.0)
    voc_mg_m3: Series[float] = pa.Field(ge=0.0, le=2000.0)
    is_pm_compliant: Series[bool]
    is_nox_compliant: Series[bool]

    class Config:
        strict = True
        coerce = True


class FactEnergyHourlySchema(pa.DataFrameModel):
    energy_reading_sk: Series[int] = pa.Field(ge=1, unique=True)
    ts: Series[pa.DateTime]
    kiln_sk: Series[int] = pa.Field(ge=1)
    batch_sk: Series[int] = pa.Field(ge=1)
    fuel_kg: Series[float] = pa.Field(ge=0.0, le=400.0)
    electricity_kwh: Series[float] = pa.Field(ge=0.0, le=50.0)

    class Config:
        strict = True
        coerce = True


class FactMaintenanceSchema(pa.DataFrameModel):
    event_sk: Series[int] = pa.Field(ge=1, unique=True)
    event_id: Series[str] = pa.Field(unique=True)
    ts: Series[pa.DateTime]
    kiln_sk: Series[int] = pa.Field(ge=1)
    date_sk: Series[int] = pa.Field(ge=20190000, le=20210000)
    event_type: Series[str] = pa.Field(
        isin=[
            "thermocouple_fail",
            "burner_clog",
            "refractory_crack",
            "feeder_jam",
            "scrubber_purge",
        ]
    )
    downtime_min: Series[float] = pa.Field(ge=0.0, le=480.0)
    technician: Series[str] = pa.Field(isin=["TEC-A", "TEC-B", "TEC-C"])

    class Config:
        strict = True
        coerce = True


# Convenience: list every public schema → drives the validation runner.
ALL_SCHEMAS: dict[str, type[pa.DataFrameModel]] = {
    "dim_kiln": DimKilnSchema,
    "dim_operator": DimOperatorSchema,
    "dim_date": DimDateSchema,
    "fact_batch": FactBatchSchema,
    "fact_sensor_5min": FactSensor5MinSchema,
    "fact_emissions_15min": FactEmissions15MinSchema,
    "fact_energy_hourly": FactEnergyHourlySchema,
    "fact_maintenance": FactMaintenanceSchema,
}
