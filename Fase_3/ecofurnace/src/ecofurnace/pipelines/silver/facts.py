"""Fact-table builders.

Each function consumes the relevant bronze DataFrame plus the already-built
dimensions, resolves natural keys to surrogate keys, and computes
silver-only derived measures (e.g., ``fuel_per_kg_ac``,
``mass_balance_residual``, compliance booleans).
"""

from __future__ import annotations

import pandas as pd

# Industrial emission permit limits used to derive compliance booleans.
# These are illustrative values within typical Latin-American small-industry
# regulation envelopes — they would come from a regulator's gazette in a
# real deployment.
_PM_LIMIT_MG_M3: float = 200.0
_NOX_LIMIT_MG_M3: float = 200.0


def _resolve_kiln_sk(df: pd.DataFrame, dim_kiln: pd.DataFrame) -> pd.Series:
    return df["kiln_id"].map(dim_kiln.set_index("kiln_id")["kiln_sk"])


def _resolve_operator_sk(df: pd.DataFrame, dim_operator: pd.DataFrame) -> pd.Series:
    return df["operator_id"].map(dim_operator.set_index("operator_id")["operator_sk"])


def _resolve_batch_sk(df: pd.DataFrame, fact_batch: pd.DataFrame) -> pd.Series:
    return df["batch_id"].map(fact_batch.set_index("batch_id")["batch_sk"])


def _date_sk(ts: pd.Series) -> pd.Series:
    ts = pd.to_datetime(ts)
    return (ts.dt.year * 10000 + ts.dt.month * 100 + ts.dt.day).astype(int)


# =================================================================
# Fact builders
# =================================================================
def build_fact_batch(
    bronze_batches: pd.DataFrame,
    dim_kiln: pd.DataFrame,
    dim_operator: pd.DataFrame,
) -> pd.DataFrame:
    """Build :class:`fact_batch` with surrogate keys + derived measures.

    Adds:

    * ``fuel_per_kg_ac`` — pre-computed for fast aggregation in Gold.
    * ``mass_balance_residual`` — should be |·| < 0.02. This is the key
      data-quality signal: if a value drifts above 2 %, either the bronze
      ingest or the simulator integration tolerance is wrong.
    """
    df = bronze_batches.copy()
    df["batch_sk"] = range(1, len(df) + 1)
    df["kiln_sk"] = _resolve_kiln_sk(df, dim_kiln)
    df["operator_sk"] = _resolve_operator_sk(df, dim_operator)
    df["start_date_sk"] = _date_sk(df["start_ts"])

    # Derived measures
    df["fuel_per_kg_ac"] = df["fuel_consumed_kg"] / df["ac_output_kg"]

    # Mass-conservation residual:
    # expected: ac_output / char_input + burn_off_pct/100 ≈ 1
    expected_unity = df["ac_output_kg"] / df["char_input_kg"] + df["burn_off_pct"] / 100.0
    df["mass_balance_residual"] = expected_unity - 1.0

    return df[
        [
            "batch_sk",
            "batch_id",
            "kiln_sk",
            "operator_sk",
            "start_date_sk",
            "start_ts",
            "end_ts",
            "duration_h",
            "char_input_kg",
            "ac_output_kg",
            "burn_off_pct",
            "fuel_consumed_kg",
            "T_max_C",
            "quality_grade",
            "fuel_per_kg_ac",
            "mass_balance_residual",
        ]
    ].reset_index(drop=True)


def build_fact_sensor_5min(
    bronze_sensors: pd.DataFrame,
    dim_kiln: pd.DataFrame,
    fact_batch: pd.DataFrame,
) -> pd.DataFrame:
    df = bronze_sensors.copy()
    df["sensor_reading_sk"] = range(1, len(df) + 1)
    df["kiln_sk"] = _resolve_kiln_sk(df, dim_kiln)
    df["batch_sk"] = _resolve_batch_sk(df, fact_batch)
    return df[
        [
            "sensor_reading_sk",
            "ts",
            "kiln_sk",
            "batch_sk",
            "T_internal_C",
            "T_external_C",
            "pressure_kPa",
            "O2_pct",
            "fuel_flow_kg_h",
        ]
    ].reset_index(drop=True)


def build_fact_emissions_15min(
    bronze_emissions: pd.DataFrame,
    dim_kiln: pd.DataFrame,
    fact_batch: pd.DataFrame,
) -> pd.DataFrame:
    df = bronze_emissions.copy()
    df["emission_reading_sk"] = range(1, len(df) + 1)
    df["kiln_sk"] = _resolve_kiln_sk(df, dim_kiln)
    df["batch_sk"] = _resolve_batch_sk(df, fact_batch)
    df["is_pm_compliant"] = df["pm_mg_m3"] <= _PM_LIMIT_MG_M3
    df["is_nox_compliant"] = df["nox_mg_m3"] <= _NOX_LIMIT_MG_M3
    return df[
        [
            "emission_reading_sk",
            "ts",
            "kiln_sk",
            "batch_sk",
            "co2_kg_h",
            "pm_mg_m3",
            "nox_mg_m3",
            "so2_mg_m3",
            "voc_mg_m3",
            "is_pm_compliant",
            "is_nox_compliant",
        ]
    ].reset_index(drop=True)


def build_fact_energy_hourly(
    bronze_energy: pd.DataFrame,
    dim_kiln: pd.DataFrame,
    fact_batch: pd.DataFrame,
) -> pd.DataFrame:
    df = bronze_energy.copy()
    df["energy_reading_sk"] = range(1, len(df) + 1)
    df["kiln_sk"] = _resolve_kiln_sk(df, dim_kiln)
    df["batch_sk"] = _resolve_batch_sk(df, fact_batch)
    return df[
        [
            "energy_reading_sk",
            "ts",
            "kiln_sk",
            "batch_sk",
            "fuel_kg",
            "electricity_kwh",
        ]
    ].reset_index(drop=True)


def build_fact_maintenance(
    bronze_maintenance: pd.DataFrame,
    dim_kiln: pd.DataFrame,
) -> pd.DataFrame:
    df = bronze_maintenance.copy()
    df["event_sk"] = range(1, len(df) + 1)
    df["kiln_sk"] = _resolve_kiln_sk(df, dim_kiln)
    df["date_sk"] = _date_sk(df["ts"])
    return df[
        [
            "event_sk",
            "event_id",
            "ts",
            "kiln_sk",
            "date_sk",
            "event_type",
            "downtime_min",
            "technician",
        ]
    ].reset_index(drop=True)
