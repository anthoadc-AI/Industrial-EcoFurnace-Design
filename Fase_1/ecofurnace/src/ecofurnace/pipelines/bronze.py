"""Bronze ingest — generate synthetic raw data and write to Hive-partitioned Parquet.

This pipeline is **idempotent**: re-running it deletes and rewrites the
``data/bronze/`` tree based on the current ``Settings``. Partitioning follows
the Hive convention (``year=YYYY/month=MM/day=DD/kiln_id=...``) so that
DuckDB, Polars, PySpark or Athena can read it without an external catalog.

Bronze tables
-------------
========================  ==================  ==========================================
table                     partition keys      grain
========================  ==================  ==========================================
``sensor_readings``       year / month / day  one row per sensor sample (5-min)
``batches``               year / month        one row per batch
``emissions``             year / month / day  one row per CEMS sample (15-min)
``energy_meters``         year / month        one row per hourly meter reading
``maintenance_events``    year / month        one row per event
========================  ==================  ==========================================

Run:
    $ python -m ecofurnace.pipelines.bronze

Override the simulation horizon via env vars, e.g. for CI smoke tests::

    $ ECOFURNACE_SIMULATION__N_DAYS=7 python -m ecofurnace.pipelines.bronze
"""

from __future__ import annotations

import logging
import shutil
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ecofurnace.config import KilnConfig, get_settings
from ecofurnace.simulation.batch_generator import BatchOutputs, BatchScheduler

logger = logging.getLogger(__name__)


# =================================================================
# Schemas — explicit PyArrow schemas guarantee column types across
# every partition file. They are the contract between Bronze and
# the downstream Silver layer (Pandera schemas in Phase 2 reuse
# these names verbatim).
# =================================================================
_SCHEMA_SENSORS = pa.schema(
    [
        ("ts", pa.timestamp("us")),
        ("kiln_id", pa.string()),
        ("batch_id", pa.string()),
        ("T_internal_C", pa.float64()),
        ("T_external_C", pa.float64()),
        ("pressure_kPa", pa.float64()),
        ("O2_pct", pa.float64()),
        ("fuel_flow_kg_h", pa.float64()),
    ]
)

_SCHEMA_BATCHES = pa.schema(
    [
        ("batch_id", pa.string()),
        ("kiln_id", pa.string()),
        ("kiln_label", pa.string()),
        ("start_ts", pa.timestamp("us")),
        ("end_ts", pa.timestamp("us")),
        ("duration_h", pa.float64()),
        ("operator_id", pa.string()),
        ("char_input_kg", pa.float64()),
        ("ac_output_kg", pa.float64()),
        ("burn_off_pct", pa.float64()),
        ("fuel_consumed_kg", pa.float64()),
        ("T_max_C", pa.float64()),
        ("quality_grade", pa.string()),
    ]
)

_SCHEMA_EMISSIONS = pa.schema(
    [
        ("ts", pa.timestamp("us")),
        ("kiln_id", pa.string()),
        ("batch_id", pa.string()),
        ("co2_kg_h", pa.float64()),
        ("pm_mg_m3", pa.float64()),
        ("nox_mg_m3", pa.float64()),
        ("so2_mg_m3", pa.float64()),
        ("voc_mg_m3", pa.float64()),
    ]
)

_SCHEMA_ENERGY = pa.schema(
    [
        ("ts", pa.timestamp("us")),
        ("kiln_id", pa.string()),
        ("batch_id", pa.string()),
        ("fuel_kg", pa.float64()),
        ("electricity_kwh", pa.float64()),
    ]
)

_SCHEMA_MAINTENANCE = pa.schema(
    [
        ("event_id", pa.string()),
        ("ts", pa.timestamp("us")),
        ("kiln_id", pa.string()),
        ("event_type", pa.string()),
        ("downtime_min", pa.float64()),
        ("technician", pa.string()),
    ]
)


# =================================================================
# Aggregation helpers
# =================================================================
@dataclass
class _BronzeBuffers:
    """Accumulates one DataFrame per table across all batches."""

    sensors: list[pd.DataFrame]
    batches: list[dict]
    emissions: list[pd.DataFrame]
    energy: list[pd.DataFrame]
    maintenance: list[pd.DataFrame]

    @classmethod
    def empty(cls) -> "_BronzeBuffers":
        return cls(sensors=[], batches=[], emissions=[], energy=[], maintenance=[])

    def absorb(self, out: BatchOutputs) -> None:
        if not out.sensors.empty:
            self.sensors.append(out.sensors)
        if out.batch_row:
            self.batches.append(out.batch_row)
        if not out.emissions.empty:
            self.emissions.append(out.emissions)
        if not out.energy.empty:
            self.energy.append(out.energy)
        if not out.maintenance.empty:
            self.maintenance.append(out.maintenance)


# =================================================================
# Parquet writers
# =================================================================
def _add_partition_cols(df: pd.DataFrame, ts_col: str = "ts") -> pd.DataFrame:
    """Add Hive partition columns (year/month/day) from a timestamp column."""
    ts = pd.to_datetime(df[ts_col])
    df = df.copy()
    df["year"] = ts.dt.year
    df["month"] = ts.dt.month
    df["day"] = ts.dt.day
    return df


def _write_partitioned(
    df: pd.DataFrame,
    *,
    table_dir: Path,
    schema: pa.Schema,
    partition_cols: list[str],
) -> int:
    """Write one DataFrame as a Hive-partitioned parquet dataset.

    Returns the number of rows written.
    """
    if df.empty:
        logger.warning("No rows for %s — skipping", table_dir.name)
        return 0
    table_dir.mkdir(parents=True, exist_ok=True)
    arrow_table = pa.Table.from_pandas(df, schema=None, preserve_index=False)
    # Reorder/cast to the declared schema (partition cols may already be in schema).
    base_cols = list(schema.names)
    extra_partition_cols = [p for p in partition_cols if p not in base_cols]
    keep = base_cols + extra_partition_cols
    arrow_table = arrow_table.select(keep)
    pq.write_to_dataset(
        arrow_table,
        root_path=str(table_dir),
        partition_cols=partition_cols,
        compression="zstd",
        existing_data_behavior="delete_matching",
    )
    return len(df)


# =================================================================
# Pipeline
# =================================================================
def _truncate_period(start: date, end: date, n_days: int | None) -> tuple[date, date]:
    if n_days is None:
        return start, end
    new_end = min(end, start + timedelta(days=n_days - 1))
    return start, new_end


def _run_for_kiln(cfg: KilnConfig, rng: np.random.Generator) -> _BronzeBuffers:
    settings = get_settings()
    sim_cfg = settings.simulation
    if cfg.label == "artisanal_pre":
        start, end = sim_cfg.artisanal_start, sim_cfg.artisanal_end
    else:
        start, end = sim_cfg.eco_start, sim_cfg.eco_end
    start, end = _truncate_period(start, end, sim_cfg.n_days)
    logger.info("Running %s on %s → %s", cfg.kiln_id, start, end)

    scheduler = BatchScheduler(cfg, rng)
    outputs = scheduler.run(period_start=start, period_end=end)

    buf = _BronzeBuffers.empty()
    for o in outputs:
        buf.absorb(o)
    logger.info(
        "%s produced %d batches, %d sensor blocks, %d maintenance rows",
        cfg.kiln_id,
        len(buf.batches),
        len(buf.sensors),
        len(buf.maintenance),
    )
    return buf


def run_bronze() -> dict[str, int]:
    """Main entry point.

    Returns a mapping ``table → row_count`` for logging / tests.
    """
    settings = get_settings()
    bronze = settings.bronze_dir
    logger.info("Bronze root: %s", bronze)

    if bronze.exists():
        shutil.rmtree(bronze)
    bronze.mkdir(parents=True, exist_ok=True)

    master = _BronzeBuffers.empty()
    for cfg in settings.kilns:
        rng = np.random.default_rng(settings.simulation.seed + hash(cfg.kiln_id) % 2**16)
        kiln_buf = _run_for_kiln(cfg, rng)
        master.sensors.extend(kiln_buf.sensors)
        master.batches.extend(kiln_buf.batches)
        master.emissions.extend(kiln_buf.emissions)
        master.energy.extend(kiln_buf.energy)
        master.maintenance.extend(kiln_buf.maintenance)

    counts: dict[str, int] = {}

    if master.sensors:
        df = pd.concat(master.sensors, ignore_index=True)
        df = _add_partition_cols(df)
        counts["sensor_readings"] = _write_partitioned(
            df,
            table_dir=bronze / "sensor_readings",
            schema=_SCHEMA_SENSORS,
            partition_cols=["year", "month", "day", "kiln_id"],
        )

    if master.batches:
        df = pd.DataFrame(master.batches)
        df = _add_partition_cols(df, ts_col="start_ts")
        counts["batches"] = _write_partitioned(
            df.drop(columns=["day"]),
            table_dir=bronze / "batches",
            schema=_SCHEMA_BATCHES,
            partition_cols=["year", "month", "kiln_id"],
        )

    if master.emissions:
        df = pd.concat(master.emissions, ignore_index=True)
        df = _add_partition_cols(df)
        counts["emissions"] = _write_partitioned(
            df,
            table_dir=bronze / "emissions",
            schema=_SCHEMA_EMISSIONS,
            partition_cols=["year", "month", "day", "kiln_id"],
        )

    if master.energy:
        df = pd.concat(master.energy, ignore_index=True)
        df = _add_partition_cols(df)
        counts["energy_meters"] = _write_partitioned(
            df.drop(columns=["day"]),
            table_dir=bronze / "energy_meters",
            schema=_SCHEMA_ENERGY,
            partition_cols=["year", "month", "kiln_id"],
        )

    if master.maintenance:
        df = pd.concat(master.maintenance, ignore_index=True)
        df = _add_partition_cols(df)
        counts["maintenance_events"] = _write_partitioned(
            df.drop(columns=["day"]),
            table_dir=bronze / "maintenance_events",
            schema=_SCHEMA_MAINTENANCE,
            partition_cols=["year", "month", "kiln_id"],
        )

    # Write a tiny manifest so consumers can introspect run params.
    manifest = pd.DataFrame(
        [{"table": k, "row_count": v} for k, v in counts.items()]
    )
    manifest.to_csv(bronze / "_manifest.csv", index=False)
    return counts


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


if __name__ == "__main__":
    _setup_logging()
    counts = run_bronze()
    logger.info("Bronze ingest complete:")
    for tbl, n in counts.items():
        logger.info("  %-20s %8d rows", tbl, n)
