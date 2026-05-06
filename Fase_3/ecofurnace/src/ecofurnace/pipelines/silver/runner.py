"""Silver pipeline runner.

Idempotent end-to-end orchestrator: read every Bronze table, build dims and
facts, validate against Pandera schemas, quarantine failures, check FK
integrity + mass conservation, write Silver Parquet, emit a QC report.
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ecofurnace.config import get_settings
from ecofurnace.pipelines.silver.data_quality import (
    ValidationResult,
    check_foreign_keys,
    check_mass_conservation,
    validate_with_quarantine,
    write_qc_report,
)
from ecofurnace.pipelines.silver.dimensions import (
    build_dim_date,
    build_dim_kiln,
    build_dim_operator,
)
from ecofurnace.pipelines.silver.facts import (
    build_fact_batch,
    build_fact_emissions_15min,
    build_fact_energy_hourly,
    build_fact_maintenance,
    build_fact_sensor_5min,
)
from ecofurnace.pipelines.silver.schemas import (
    DimDateSchema,
    DimKilnSchema,
    DimOperatorSchema,
    FactBatchSchema,
    FactEmissions15MinSchema,
    FactEnergyHourlySchema,
    FactMaintenanceSchema,
    FactSensor5MinSchema,
)

logger = logging.getLogger(__name__)


# =================================================================
# Bronze readers (DuckDB does the Hive-partition discovery for us)
# =================================================================
def _read_bronze_table(bronze_dir: Path, table: str) -> pd.DataFrame:
    pattern = bronze_dir / table / "**" / "*.parquet"
    if not list((bronze_dir / table).rglob("*.parquet")):
        logger.warning("Bronze table %s is empty — skipping", table)
        return pd.DataFrame()
    return duckdb.sql(
        f"SELECT * FROM '{pattern}'"
    ).to_df()


def _write_silver(
    df: pd.DataFrame,
    silver_dir: Path,
    table: str,
    partition_cols: list[str] | None = None,
) -> int:
    """Write a silver table; small dims unpartitioned, facts partitioned."""
    if df.empty:
        return 0
    out = silver_dir / table
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    arrow = pa.Table.from_pandas(df, preserve_index=False)
    if partition_cols:
        pq.write_to_dataset(
            arrow,
            root_path=str(out),
            partition_cols=partition_cols,
            compression="zstd",
            existing_data_behavior="delete_matching",
        )
    else:
        pq.write_table(arrow, out / f"{table}.parquet", compression="zstd")
    return len(df)


def _add_partition_cols(df: pd.DataFrame, ts_col: str = "ts") -> pd.DataFrame:
    df = df.copy()
    ts = pd.to_datetime(df[ts_col])
    df["year"] = ts.dt.year.astype(int)
    df["month"] = ts.dt.month.astype(int)
    return df


# =================================================================
# Main runner
# =================================================================
def run_silver() -> dict[str, int]:
    """Run the full Silver pipeline; return ``table → row_count`` written."""
    settings = get_settings()
    bronze = settings.bronze_dir
    silver = settings.silver_dir
    quarantine = settings.project_root / "data" / "data_quality" / "quarantine"
    silver.mkdir(parents=True, exist_ok=True)

    logger.info("Bronze: %s", bronze)
    logger.info("Silver: %s", silver)
    logger.info("Quarantine: %s", quarantine)

    # --------------------------------------------------------------
    # Read Bronze
    # --------------------------------------------------------------
    bronze_batches = _read_bronze_table(bronze, "batches")
    bronze_sensors = _read_bronze_table(bronze, "sensor_readings")
    bronze_emissions = _read_bronze_table(bronze, "emissions")
    bronze_energy = _read_bronze_table(bronze, "energy_meters")
    bronze_maintenance = _read_bronze_table(bronze, "maintenance_events")

    if bronze_batches.empty:
        raise RuntimeError(
            "Bronze layer is empty — run `ecofurnace bronze` first."
        )

    logger.info(
        "Bronze rows: batches=%d sensors=%d emissions=%d energy=%d maintenance=%d",
        len(bronze_batches), len(bronze_sensors), len(bronze_emissions),
        len(bronze_energy), len(bronze_maintenance),
    )

    # --------------------------------------------------------------
    # Build Dimensions
    # --------------------------------------------------------------
    dim_kiln = build_dim_kiln()
    dim_operator = build_dim_operator(bronze_batches)

    start = bronze_batches["start_ts"].min().date()
    end = bronze_batches["end_ts"].max().date()
    dim_date = build_dim_date(start, end)

    # --------------------------------------------------------------
    # Build Facts
    # --------------------------------------------------------------
    fact_batch = build_fact_batch(bronze_batches, dim_kiln, dim_operator)
    fact_sensor = build_fact_sensor_5min(bronze_sensors, dim_kiln, fact_batch) \
        if not bronze_sensors.empty else pd.DataFrame()
    fact_emissions = build_fact_emissions_15min(bronze_emissions, dim_kiln, fact_batch) \
        if not bronze_emissions.empty else pd.DataFrame()
    fact_energy = build_fact_energy_hourly(bronze_energy, dim_kiln, fact_batch) \
        if not bronze_energy.empty else pd.DataFrame()
    fact_maint = build_fact_maintenance(bronze_maintenance, dim_kiln) \
        if not bronze_maintenance.empty else pd.DataFrame()

    # --------------------------------------------------------------
    # Validate (quarantine pattern)
    # --------------------------------------------------------------
    results: list[ValidationResult] = []

    dim_kiln, r = validate_with_quarantine(dim_kiln, DimKilnSchema, "dim_kiln", quarantine)
    results.append(r)
    dim_operator, r = validate_with_quarantine(
        dim_operator, DimOperatorSchema, "dim_operator", quarantine
    )
    results.append(r)
    dim_date, r = validate_with_quarantine(dim_date, DimDateSchema, "dim_date", quarantine)
    results.append(r)

    fact_batch, r = validate_with_quarantine(
        fact_batch, FactBatchSchema, "fact_batch", quarantine
    )
    results.append(r)

    if not fact_sensor.empty:
        fact_sensor, r = validate_with_quarantine(
            fact_sensor, FactSensor5MinSchema, "fact_sensor_5min", quarantine
        )
        results.append(r)
    if not fact_emissions.empty:
        fact_emissions, r = validate_with_quarantine(
            fact_emissions, FactEmissions15MinSchema, "fact_emissions_15min", quarantine
        )
        results.append(r)
    if not fact_energy.empty:
        fact_energy, r = validate_with_quarantine(
            fact_energy, FactEnergyHourlySchema, "fact_energy_hourly", quarantine
        )
        results.append(r)
    if not fact_maint.empty:
        fact_maint, r = validate_with_quarantine(
            fact_maint, FactMaintenanceSchema, "fact_maintenance", quarantine
        )
        results.append(r)

    # --------------------------------------------------------------
    # Cross-table integrity
    # --------------------------------------------------------------
    fk_results = {
        "fact_batch.kiln_sk → dim_kiln":
            check_foreign_keys(fact_batch, "kiln_sk", dim_kiln, "kiln_sk"),
        "fact_batch.operator_sk → dim_operator":
            check_foreign_keys(fact_batch, "operator_sk", dim_operator, "operator_sk"),
        "fact_sensor_5min.batch_sk → fact_batch":
            check_foreign_keys(fact_sensor, "batch_sk", fact_batch, "batch_sk"),
        "fact_emissions_15min.batch_sk → fact_batch":
            check_foreign_keys(fact_emissions, "batch_sk", fact_batch, "batch_sk"),
        "fact_energy_hourly.batch_sk → fact_batch":
            check_foreign_keys(fact_energy, "batch_sk", fact_batch, "batch_sk"),
        "fact_maintenance.kiln_sk → dim_kiln":
            check_foreign_keys(fact_maint, "kiln_sk", dim_kiln, "kiln_sk"),
    }
    for label, n_bad in fk_results.items():
        marker = "✓" if n_bad == 0 else "✗"
        logger.info("FK %s %s (%d failures)", marker, label, n_bad)

    mc_failures = check_mass_conservation(fact_batch, tol=0.02)
    logger.info(
        "Mass-conservation %s %d / %d batches violate ±2 %%",
        "✓" if mc_failures == 0 else "✗",
        mc_failures, len(fact_batch),
    )

    # Annotate the fact_batch result with FK + MC failures so the report shows them.
    for r in results:
        if r.table == "fact_batch":
            r.fk_failures = fk_results.get("fact_batch.kiln_sk → dim_kiln", 0) + \
                fk_results.get("fact_batch.operator_sk → dim_operator", 0) + \
                mc_failures

    # --------------------------------------------------------------
    # Write Silver
    # --------------------------------------------------------------
    counts: dict[str, int] = {}
    counts["dim_kiln"] = _write_silver(dim_kiln, silver, "dim_kiln")
    counts["dim_operator"] = _write_silver(dim_operator, silver, "dim_operator")
    counts["dim_date"] = _write_silver(dim_date, silver, "dim_date")

    if not fact_batch.empty:
        fb_part = _add_partition_cols(fact_batch, ts_col="start_ts")
        counts["fact_batch"] = _write_silver(
            fb_part, silver, "fact_batch", partition_cols=["year", "month", "kiln_sk"]
        )

    for tbl_name, df in [
        ("fact_sensor_5min", fact_sensor),
        ("fact_emissions_15min", fact_emissions),
        ("fact_energy_hourly", fact_energy),
        ("fact_maintenance", fact_maint),
    ]:
        if not df.empty:
            df_part = _add_partition_cols(df)
            counts[tbl_name] = _write_silver(
                df_part, silver, tbl_name, partition_cols=["year", "month", "kiln_sk"]
            )

    # --------------------------------------------------------------
    # QC report
    # --------------------------------------------------------------
    qc = write_qc_report(results, silver / "_qc_report.csv")
    logger.info("\n%s", qc.to_string(index=False))
    return counts


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


if __name__ == "__main__":
    _setup_logging()
    counts = run_silver()
    logger.info("Silver build complete:")
    for tbl, n in counts.items():
        logger.info("  %-22s %8d rows", tbl, n)
