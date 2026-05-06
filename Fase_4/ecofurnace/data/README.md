# `data/` — synthetic dataset (regenerable)

This folder is **not versioned**. It is rebuilt deterministically from the
simulator any time you run:

```bash
make bronze        # or:  ecofurnace bronze
```

The pipeline is fully reproducible: the same seed (`Settings.simulation.seed`)
always yields bit-identical parquet output.

## Why synthetic?

The original 2019 retrofit project at Gambo R.L. (INGEDAV S.R.L., Cochabamba
Bolivia) was instrumented but its raw operational data is confidential. The
simulator in `src/ecofurnace/simulation/` was calibrated against the
project's published KPI summary so that a pipeline built on it behaves
**exactly like a pipeline built on the real data would**.

If you are hooking this repo to live sensors, swap `pipelines/bronze.py`'s
generator for an actual ingest (Kafka / OPC-UA / file drop) — the rest of
the medallion stack is unchanged.

## Bronze layer layout

```
data/bronze/
├── _manifest.csv                       row counts per table, written each run
├── batches/                            grain: one row per kiln batch
│   └── year=2019/month=02/kiln_id=K-01-ART/*.parquet
├── sensor_readings/                    grain: 5-min sensor sample
│   └── year=2019/month=02/day=18/kiln_id=K-01-ART/*.parquet
├── emissions/                          grain: 15-min CEMS sample
│   └── year=2019/month=02/day=18/kiln_id=K-01-ART/*.parquet
├── energy_meters/                      grain: hourly meter
│   └── year=2019/month=02/kiln_id=K-01-ART/*.parquet
└── maintenance_events/                 grain: one row per event
    └── year=2019/month=02/kiln_id=K-01-ART/*.parquet
```

All partitions follow the **Hive convention** (`column=value`), which means
DuckDB, Polars, PySpark, Athena, and Presto can read it without a separate
catalog:

```sql
-- DuckDB, no extra setup needed:
SELECT kiln_id, AVG(fuel_consumed_kg / ac_output_kg) AS fuel_intensity
FROM 'data/bronze/batches/**/*.parquet'
GROUP BY kiln_id;
```

## Compression & sizing

* Codec: **zstd** (level 3, the PyArrow default).
* Typical full-period dataset (~10 months of operation, 2 kilns):
  * 506 batches, 23 k sensor rows, 7.8 k emission rows
  * 535 parquet files, ~11 MB on disk

For a CI smoke test, override the horizon:

```bash
ECOFURNACE_SIMULATION__N_DAYS=7 ecofurnace bronze
```

## Field-level dictionary

See [`docs/data_dictionary.md`](../docs/data_dictionary.md).
