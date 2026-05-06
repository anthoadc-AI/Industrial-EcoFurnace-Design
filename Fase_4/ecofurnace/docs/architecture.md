# Architecture

This document records the design decisions behind the EcoFurnace pipeline. Each
section is structured as a lightweight **Architecture Decision Record (ADR)**:
context, decision, and trade-offs.

---

## 1. Medallion layout (Bronze · Silver · Gold)

**Context.** Industrial telemetry is messy: timestamps drift, sensors fail,
operators forget to log a batch. We need a layout that lets us land raw data
quickly *and* serve clean KPIs to dashboards without duplicating logic.

**Decision.** Use the medallion architecture popularised by Databricks:

| Layer  | Purpose                                  | Quality contract                                    |
|--------|------------------------------------------|-----------------------------------------------------|
| Bronze | append-only raw copy                     | "as-received"; schema enforced, nothing else        |
| Silver | conformed, validated, joined             | Pandera schemas, surrogate keys, no duplicates      |
| Gold   | KPI marts for dashboards / BI            | small, denormalised, query-optimised                |

**Trade-offs.** Three layers cost storage, but every layer above bronze is
*regenerable* in seconds, so the cost is negligible. The win is the clean
separation between ingestion concerns and analytic concerns.

---

## 2. Parquet + Hive partitions, no Delta / Iceberg

**Context.** We need a columnar storage format that any analytics engine can
read, without standing up a metastore.

**Decision.** Plain **Parquet** with **Hive-style partitions**
(`year=2019/month=02/day=18/kiln_id=K-01-ART/*.parquet`), zstd compression.

This is read natively by DuckDB, Polars, pandas (via PyArrow), and Spark:

```python
import duckdb
duckdb.sql("SELECT * FROM 'data/bronze/batches/**/*.parquet' LIMIT 5")
```

**Trade-offs.** No ACID guarantees, no time travel, no concurrent writers.
Acceptable here because the bronze layer is **rebuilt as a unit**, never
mutated in place. If the project ever grew to multi-writer scenarios, the
upgrade path is `pip install deltalake` and one writer-side change — the
partition layout is identical.

---

## 3. Pandera for Silver validation ✅ (Phase 2 — implemented)

**Decision.** Pandera schemas live in
`src/ecofurnace/pipelines/silver/schemas.py`. Each silver table has:

1. A **`DataFrameModel`** declaring dtypes, nullability, value ranges, and
   uniqueness constraints (`Config.strict = True` rejects unexpected columns).
2. Cross-column checks (e.g., `_end_after_start` on `fact_batch`).
3. A **mass-conservation column** (`mass_balance_residual`) computed during
   silver build and bounded to ±2 % by the schema. The current ODE-driven
   simulator hits this at **±10 ppm**, validating both the schema and the
   numerical integration tolerance.

**Quarantine pattern.** A failing schema check writes the offending rows to
`data/data_quality/quarantine/<table>/run_ts=YYYYMMDDTHHMMSS/rows.parquet`
along with a `failure_cases.csv` describing each violation. The clean rows
flow on; the pipeline never crashes on bad data. This is observability over
fragility, and it surfaced a real bronze-side bug in development (duplicate
`event_id` in `fact_maintenance` because the same maintenance event was
attributed to both shifts of the day — fixed in `batch_generator.py`).

**FK integrity.** Cross-table integrity is checked separately, after schema
validation:

```
fact_batch.kiln_sk        → dim_kiln.kiln_sk         ✓
fact_batch.operator_sk    → dim_operator.operator_sk ✓
fact_sensor_5min.batch_sk → fact_batch.batch_sk      ✓
fact_emissions_15min.batch_sk → fact_batch.batch_sk  ✓
fact_energy_hourly.batch_sk → fact_batch.batch_sk    ✓
fact_maintenance.kiln_sk  → dim_kiln.kiln_sk         ✓
```

**QC report.** Every run writes `data/silver/_qc_report.csv` with row
counts, pass counts, quarantine counts, and FK failure counts per table.

---

## 4. DuckDB as the analytics engine ✅ (Phase 3 — implemented)

**Context.** We need a SQL engine for the Gold layer that runs on a laptop,
in CI, and inside a Streamlit container — no server.

**Decision.** **DuckDB**. It reads the Hive-partitioned Silver parquet
directly, materialises four KPI marts to ``data/gold/marts.duckdb``, and
writes a parquet mirror of every mart for portability.

```
data/gold/
├── marts.duckdb                    single-file analytics warehouse
├── kpi_kiln_daily.parquet          daily rollup per kiln (255 rows)
├── kpi_period_summary.parquet      headline before/after (2 rows)
├── kpi_emissions_compliance.parquet daily compliance rates (255 rows)
├── financial_payback.parquet       monthly cashflow + projection (18 rows)
└── _statistical_tests.json         Welch + bootstrap + Cohen's d
```

**Why not Spark?** Volume doesn't justify it. A full year of two-kiln
operation is ~11 MB on disk. DuckDB is single-binary, embeddable, and
reads parquet at ~GB/s on a laptop.

**Why not BigQuery / Snowflake?** Vendor lock-in, cold-start latency,
and cost for a project that fits in laptop RAM.

---

## 5. Statistical inference & ROI model ✅ (Phase 3 — implemented)

**Decision.** Every KPI delta is reported with **four** quantities, not
one:

| Quantity                | Mechanism                                           |
|-------------------------|-----------------------------------------------------|
| Point estimate          | `mean(b) - mean(a)`                                 |
| Welch's *t* / *p*-value | `scipy.stats.ttest_ind(a, b, equal_var=False)`      |
| Bootstrap 95 % CI       | 5 000 resamples, percentile method                  |
| Cohen's *d*             | Pooled-SD effect size                               |

**Rationale.** A *p*-value alone tells you the test is significant; an
effect size tells you whether the magnitude matters. The bootstrap CI is
the plausible range of the difference. Reporting all four is the
difference between "statistically significant" and a defensible decision.

**Financial model.** `data/gold/financial_payback.parquet` is a monthly
cashflow with three components — fuel savings (vs an artisanal-baseline
counter-factual), maintenance savings, and avoided fines — and a
forward projection at the average observed savings rate until break-even.
On the bundled dataset the implied payback is **~18 months** at $85 k
CAPEX, consistent with the project's "<2 year" claim.

---

## 5. Reproducibility: one seed, all noise

**Context.** Synthetic data is only useful if results are reproducible.

**Decision.** A single seed (`Settings.simulation.seed`, default `20190718`)
is forked deterministically into per-kiln RNGs. Every stochastic source
(charge mass jitter, AR(1) sensor drift, lognormal emission noise,
operator/maintenance assignments) draws from one of these RNGs.

**Test.** `tests/unit/test_kiln_physics.py::test_reproducibility` asserts
bit-identical trajectories for the same seed.

---

## 6. Configuration: pydantic-settings, env-overridable

**Decision.** All tunables — kiln parameters, simulation horizon, paths —
live in `src/ecofurnace/config.py` as Pydantic models. Override at runtime
via env vars:

```bash
ECOFURNACE_SIMULATION__N_DAYS=7 ecofurnace bronze    # CI smoke test
ECOFURNACE_BRONZE_DIR=/tmp/bronze ecofurnace bronze  # alt output
```

**Trade-off.** Env-var overrides for nested fields use `__` as the
separator, which is non-obvious. Mitigated by `ecofurnace info` echoing
resolved settings.

---

## 7. Physics module is **pure**

The simulator (`src/ecofurnace/simulation/kiln_physics.py`) takes a
`KilnConfig` and an `np.random.Generator`, returns a trajectory dataclass.
No I/O, no globals. This makes it:

* trivially testable (`tests/unit/test_kiln_physics.py`),
* reusable from notebooks for parameter sweeps,
* swappable — a real-data ingest just replaces it.

---

## Roadmap

```
Phase 1 ✅ Foundation + Bronze
     ├─ Project skeleton, packaging, CI, pre-commit
     ├─ Physics-based simulator (Arrhenius + ODE)
     └─ Bronze parquet ingest, partitioned, queryable from DuckDB

Phase 2 ✅ Silver
     ├─ Pandera schemas (range, FK, mass-conservation checks)
     ├─ Star schema (dim_kiln, dim_operator, dim_date, fact_*)
     └─ Quarantine pattern for failing rows

Phase 3 ✅ Gold + Analytics
     ├─ KPI marts (kpi_kiln_daily, kpi_period_summary, kpi_emissions_compliance)
     ├─ Statistical tests: Welch's t-test, bootstrap 95 % CI, Cohen's d
     └─ Financial model: monthly cashflow, payback curve

Phase 4 ✅ Storytelling
     ├─ Streamlit dashboard with sensitivity-aware payback projection
     └─ Auto-generated executive Word report (python-docx)
```
