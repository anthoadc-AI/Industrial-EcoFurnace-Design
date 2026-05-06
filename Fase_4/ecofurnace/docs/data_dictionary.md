# Data dictionary — Bronze layer

All Bronze tables live under `data/bronze/<table>/<partition path>/*.parquet`.
Partition columns are written into the file path *and* preserved as columns,
so `SELECT * FROM ...` returns them.

---

## `batches`

One row per kiln batch. The atomic operational unit.

| Column              | Type     | Description                                              | Range / domain         |
|---------------------|----------|----------------------------------------------------------|------------------------|
| `batch_id`          | string   | Primary key. Format `<kiln_id>-<YYYY-MM-DD>-<NNNN>`.     | unique                 |
| `kiln_id`           | string   | FK to dim_kiln.                                          | `K-01-ART`, `K-02-ECO` |
| `kiln_label`        | string   | Human-readable phase tag.                                | `artisanal_pre`, `eco_post` |
| `start_ts`          | timestamp[us] | Wall-clock start of heat-up.                        | 2019                   |
| `end_ts`            | timestamp[us] | Wall-clock end of cool-down (or burn-off target).   | > `start_ts`           |
| `duration_h`        | float64  | Hours from `start_ts` to `end_ts`.                       | (0.5, 6.0)             |
| `operator_id`       | string   | Shift operator on charge.                                | `OP-101` … `OP-105`    |
| `char_input_kg`     | float64  | Charcoal mass loaded into the retort.                    | (700, 1700)            |
| `ac_output_kg`      | float64  | Activated-carbon mass remaining at end of activation.    | (350, 800)             |
| `burn_off_pct`      | float64  | `(char_input − ac_output) / char_input × 100`.           | (40, 70)               |
| `fuel_consumed_kg`  | float64  | Integrated burner fuel mass.                             | > 0                    |
| `T_max_C`           | float64  | Peak internal temperature.                               | (800, 920)             |
| `quality_grade`     | string   | A / B / C from operator-targeted burn-off window.        | enum                   |
| `year`, `month`     | int64    | Hive partitions.                                         |                        |

**Mass-conservation check (Silver):**
`ac_output_kg / char_input_kg + burn_off_pct/100 ≈ 1.0` (±1 %).

---

## `sensor_readings`

5-minute samples from inside the kiln envelope.

| Column              | Type     | Description                                              | Range / domain         |
|---------------------|----------|----------------------------------------------------------|------------------------|
| `ts`                | timestamp[us] | Sample timestamp.                                   |                        |
| `kiln_id`           | string   | FK.                                                      |                        |
| `batch_id`          | string   | FK to `batches`.                                         |                        |
| `T_internal_C`      | float64  | Type-K thermocouple reading, with drift + noise.         | (20, 950)              |
| `T_external_C`      | float64  | Skin temperature (insulation outer face).                | (20, 250)              |
| `pressure_kPa`      | float64  | Differential w.r.t. atmosphere.                          | (-1.5, 0.5)            |
| `O2_pct`            | float64  | Flue-gas oxygen (combustion control).                    | (0.5, 21.0)            |
| `fuel_flow_kg_h`    | float64  | Burner fuel mass flow inferred from delivered Q.         | ≥ 0                    |

**Quality contract:** strictly increasing `ts` within `(kiln_id, batch_id)`.

---

## `emissions`

15-minute records from the stack analyser (CEMS).

| Column              | Type     | Description                                              | Range / domain         |
|---------------------|----------|----------------------------------------------------------|------------------------|
| `ts`                | timestamp[us] | Sample timestamp.                                   |                        |
| `kiln_id`           | string   | FK.                                                      |                        |
| `batch_id`          | string   | FK.                                                      |                        |
| `co2_kg_h`          | float64  | CO₂ mass flux (fuel-derived).                            | > 0                    |
| `pm_mg_m3`          | float64  | Particulate matter (PM₁₀ proxy).                         | > 0                    |
| `nox_mg_m3`         | float64  | NOₓ as NO₂.                                              | > 0                    |
| `so2_mg_m3`         | float64  | SO₂.                                                     | > 0                    |
| `voc_mg_m3`         | float64  | Volatile organic compounds.                              | > 0                    |

Treatment efficiencies (bag filter + scrubber on eco kiln) reduce
PM/NOₓ/SO₂/VOC by `cfg.emissions_treatment_efficiency`. CO₂ is fuel-derived
and is **not** affected by post-treatment.

---

## `energy_meters`

Hourly meter rollups: fuel consumption and electrical aux load.

| Column              | Type     | Description                                              | Range / domain |
|---------------------|----------|----------------------------------------------------------|----------------|
| `ts`                | timestamp[us] | Hour bucket start.                                  |                |
| `kiln_id`           | string   | FK.                                                      |                |
| `batch_id`          | string   | FK.                                                      |                |
| `fuel_kg`           | float64  | Fuel consumed during the hour.                           | ≥ 0            |
| `electricity_kwh`   | float64  | Electrical load (fans, controls, instrumentation).       | ≥ 0            |

---

## `maintenance_events`

Unplanned & scheduled kiln events.

| Column              | Type     | Description                                              | Range / domain                       |
|---------------------|----------|----------------------------------------------------------|--------------------------------------|
| `event_id`          | string   | PK. `MNT-<kiln>-<NNNNN>`.                                | unique                               |
| `ts`                | timestamp[us] | Event start.                                        |                                      |
| `kiln_id`           | string   | FK.                                                      |                                      |
| `event_type`        | string   | Cause classification.                                    | `thermocouple_fail`, `burner_clog`, `refractory_crack`, `feeder_jam`, `scrubber_purge` |
| `downtime_min`      | float64  | Minutes the kiln is offline.                             | (60, 240)                            |
| `technician`        | string   | Tech assigned.                                           | `TEC-A`, `TEC-B`, `TEC-C`            |

---

## Cross-table joins (typical Silver star schema)

```
fact_sensor_5min
   ├── batch_id ───────► fact_batch
   │                         ├── kiln_id ─► dim_kiln
   │                         ├── operator_id ─► dim_operator
   │                         └── start_ts ───► dim_date
   └── kiln_id   ────────► dim_kiln

fact_emissions_15min ─► fact_batch (same FK)
fact_energy_hourly   ─► fact_batch (same FK)
fact_maintenance     ─► dim_kiln, dim_date
```

---

# Data dictionary — Silver layer

Silver is the *conformed* layer: every table has a surrogate key (`*_sk`),
foreign keys are resolved, and a Pandera schema enforces the contract.

## Dimensions

### `dim_kiln`

One row per kiln configuration. SCD-Type-1 today; the schema (`is_current`
column) is SCD-Type-2 ready.

| Column                | Type   | Notes                                            |
|-----------------------|--------|--------------------------------------------------|
| `kiln_sk`             | int    | PK · surrogate key                               |
| `kiln_id`             | string | Natural key (`K-01-ART`, `K-02-ECO`)             |
| `kiln_label`          | string | `artisanal_pre` / `eco_post`                     |
| `setpoint_T_C`        | float  | Operating temperature                            |
| `overall_U_W_m2K`     | float  | Wall heat-loss coefficient                       |
| `burner_max_Q_kW`     | float  | Burner capacity                                  |
| `heat_recirc_fraction`| float  | Flue-gas recovery fraction (0 for artisanal)     |
| `is_current`          | bool   | SCD-Type-2 marker                                |

### `dim_operator`

| Column        | Type   | Notes                |
|---------------|--------|----------------------|
| `operator_sk` | int    | PK                   |
| `operator_id` | string | `OP-101` … `OP-105`  |

### `dim_date`

| Column        | Type    | Notes                                            |
|---------------|---------|--------------------------------------------------|
| `date_sk`     | int     | PK · YYYYMMDD                                    |
| `date`        | date    |                                                  |
| `year`, `quarter`, `month`, `day_of_month`, `day_of_week` | int |             |
| `is_weekend`  | bool    |                                                  |
| `kiln_phase`  | string  | `artisanal_pre` / `transition` / `eco_post`      |

## Facts

### `fact_batch`

Partitioned by `year` / `month` / `kiln_sk`.

| Column                  | Type      | Notes                                           |
|-------------------------|-----------|-------------------------------------------------|
| `batch_sk`              | int       | PK                                              |
| `batch_id`              | string    | Natural key                                     |
| `kiln_sk`, `operator_sk`, `start_date_sk` | int | FKs                                |
| `start_ts`, `end_ts`    | timestamp |                                                 |
| `duration_h`            | float     | Schema range: `[0.5, 6.5]`                      |
| `char_input_kg`         | float     | Schema range: `(600, 1700)`                     |
| `ac_output_kg`          | float     | Schema range: `(300, 900)`                      |
| `burn_off_pct`          | float     | Schema range: `[30, 75]`                        |
| `fuel_consumed_kg`      | float     |                                                 |
| `T_max_C`               | float     |                                                 |
| `quality_grade`         | string    | enum `{A, B, C}`                                |
| `fuel_per_kg_ac`        | float     | Pre-computed measure for fast aggregation       |
| `mass_balance_residual` | float     | Conservation check; bounded to ±0.02            |

### `fact_sensor_5min`, `fact_emissions_15min`, `fact_energy_hourly`, `fact_maintenance`

Mirror their Bronze counterparts but with surrogate-key FKs (`kiln_sk`,
`batch_sk`) instead of natural keys. `fact_emissions_15min` adds derived
booleans `is_pm_compliant`, `is_nox_compliant` against permit limits
(200 mg/m³ each, illustrative values).

All fact tables are partitioned by `year` / `month` / `kiln_sk`.

## Quarantine

Rows that fail schema validation are persisted under
`data/data_quality/quarantine/<table>/run_ts=YYYYMMDDTHHMMSS/`:

* `rows.parquet` — the offending rows verbatim.
* `failure_cases.csv` — Pandera's per-cell explanation.

The pipeline continues with the clean rows; the QC report
(`data/silver/_qc_report.csv`) records the counts.
