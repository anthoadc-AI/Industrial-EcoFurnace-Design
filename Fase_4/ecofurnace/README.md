# Industrial EcoFurnace · Data Engineering rebuild

[![CI](https://github.com/anthoadc-AI/Industrial-EcoFurnace-Design/actions/workflows/ci.yml/badge.svg)](https://github.com/anthoadc-AI/Industrial-EcoFurnace-Design/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Architecture](https://img.shields.io/badge/architecture-medallion-orange)
![Storage](https://img.shields.io/badge/storage-Parquet%20%2B%20Hive-lightgrey)
![Engine](https://img.shields.io/badge/engine-DuckDB-yellow)
![Validation](https://img.shields.io/badge/validation-Pandera-purple)
![Tests](https://img.shields.io/badge/tests-pytest%20%2B%20Hypothesis-success)

> **TL;DR** — End-to-end medallion pipeline (**Bronze ✓ · Silver ✓ · Gold ✓**)
> on top of a **physics-grounded simulator** (Arrhenius kinetics + coupled
> energy/mass-balance ODE) for an industrial activated-carbon kiln retrofit.
> Star schema with Pandera validation, FK integrity, mass-conservation
> checks, KPI marts in DuckDB, **Welch's t-test + bootstrap CIs + Cohen's d**
> on every reported delta, payback model, **Streamlit dashboard**, and an
> **auto-generated executive Word report**.
>
> **Resumen (ES)** — Pipeline DE end-to-end (**Bronze ✓ · Silver ✓ · Gold ✓**)
> sobre un simulador físicamente riguroso. Star schema con Pandera, KPI
> marts en DuckDB, tests estadísticos (Welch + bootstrap + Cohen's d) sobre
> cada delta KPI, modelo financiero de payback, **dashboard Streamlit
> interactivo**, y **reporte ejecutivo Word auto-generado**.

---

## Headline KPIs (computed from `data/bronze/`)

![KPI summary](reports/figures/kpi_before_after.png)

| Indicator                  | Artisanal (pre) | Eco (post) | Δ        |
|----------------------------|----------------:|-----------:|---------:|
| Throughput [kg AC / h]     |          **78** |    **238** |  ↑ 204 % |
| Fuel intensity [kg / kg AC]|          **1.84** |   **0.77** |  ↓  58 % |
| CO₂ intensity [kg / kg AC] |          **3.45** |   **1.44** |  ↓  58 % |
| Particulate matter [mg/m³] |       **1 091** |    **172** |  ↓  84 % |
| NOₓ [mg/m³]                |          **244** |     **38** |  ↓  84 % |

Numbers come from a SQL query against the Hive-partitioned Bronze parquet.
Reproduce yourself:

```bash
duckdb -c "
  SELECT kiln_label,
         AVG(ac_output_kg)/AVG(duration_h)        AS throughput_kg_h,
         AVG(fuel_consumed_kg)/AVG(ac_output_kg)  AS fuel_per_kg_ac
  FROM 'data/bronze/batches/**/*.parquet'
  GROUP BY kiln_label;
"
```

---

## Why this repo exists

The Gambo R.L. / **INGEDAV S.R.L.** project (Cochabamba, Bolivia, 2019)
retrofitted an artisanal activated-carbon kiln into an *eco* configuration:
better insulation, flue-gas heat recirculation, and a bag-filter + scrubber
emission-treatment line. The original repository documented the engineering
analysis. **This rebuild** treats the operational data of that retrofit as a
data-engineering problem: ingest sensor / batch / emission streams, validate
them, conform them to a star schema, and surface KPIs — exactly as you would
for a real instrumented plant.

Because the operational data is confidential, the pipeline is fed by a
**physics-grounded simulator**:

- A coupled ODE in temperature & char mass:
  $`m_\text{th}\,\dot T = Q_\text{burner}(T) - U A (T - T_\text{amb}) - r\,\Delta H_\text{rxn}`$
- Arrhenius rate: $`r = A\,e^{-E_a/RT}\,m_\text{char}`$
- Solved with `scipy.integrate.solve_ivp` (LSODA) per batch.

Calibration constants are taken from the activated-carbon literature (Marsh &
Rodríguez-Reinoso, 2006; Smith, 1978) and the published project KPI summary.
Swap `pipelines/bronze.py`'s generator for a real ingest and the rest of the
stack is unchanged.

![Single-batch trajectory](reports/figures/physics_validation.png)

---

## Architecture

```mermaid
flowchart LR
    A[Sensors / Operators / CEMS] --> B[Bronze: raw parquet, Hive partitions<br/>year/month/day/kiln_id]
    B -->|Pandera schemas<br/>FK + range + mass-conservation| C[Silver: star schema<br/>dim_kiln · fact_batch · fact_sensor_5min]
    C -->|DuckDB SQL| D[Gold: KPI marts<br/>kpi_kiln_daily · financial_payback]
    D --> E[Streamlit dashboard]
    D --> F[Auto-generated DOCX report]
    D --> G[Jupyter notebooks]

    style B fill:#cd7f32,stroke:#333,color:#fff
    style C fill:#c0c0c0,stroke:#333,color:#000
    style D fill:#ffd700,stroke:#333,color:#000
```

All four phases (Bronze · Silver · Gold · Storytelling) are implemented.
See `docs/architecture.md` for design decisions and trade-offs.

---

## Phase 4 · interactive dashboard & executive reporting

### Streamlit dashboard

![Streamlit dashboard](reports/figures/dashboard_screenshot.png)

Reads `data/gold/marts.duckdb` and presents the operational story
interactively: KPI cards, daily trend charts (with selectable date range
and kilns), regulatory compliance, statistical-test results, and a
**sensitivity-aware payback projection** — drag the CAPEX or fuel-price
slider and watch the break-even month shift live.

```bash
ecofurnace dashboard           # opens on http://localhost:8501
# or:  streamlit run dashboards/streamlit_app.py
```

### Auto-generated executive Word report

A single command turns the Gold marts into a publishable `.docx` with
cover page, executive summary, methodology (medallion + physics), KPI
table, statistical-significance table, regulatory-compliance section,
financial model with payback chart, and recommendations:

```bash
ecofurnace report                          # → reports/EcoFurnace_Executive_Report.docx
ecofurnace report --out exec_summary.docx  # custom path
```

Implemented with `python-docx`, every section pulls live numbers from
`data/gold/`; figures are embedded from `reports/figures/`. Zero
hand-formatting required when the dataset updates.

---

## Gold layer · KPI marts, statistical inference, payback model

Gold materialises four marts to a single DuckDB warehouse
(`data/gold/marts.duckdb`) **and** writes a parquet mirror of every mart
for portability:

| Mart                          | Grain                       | Use                                  |
|-------------------------------|-----------------------------|--------------------------------------|
| `kpi_kiln_daily`              | one row per (kiln, day)     | trend lines, dashboards              |
| `kpi_period_summary`          | one row per kiln_label      | the headline before/after slide      |
| `kpi_emissions_compliance`    | daily compliance %          | regulatory framing                   |
| `financial_payback`           | monthly cashflow + projection | ROI curve, break-even month         |

### Statistical inference on every delta

Every KPI delta is reported with **point estimate · Welch's *t* · bootstrap 95 % CI · Cohen's *d***.
A *p*-value tells you whether the difference is statistically significant;
the effect size tells you whether the magnitude matters; the CI tells you
the plausible range. All three together is the difference between
"significant" and a defensible decision.

![KPI with bootstrap CI](reports/figures/kpi_with_ci.png)

The numerical report is persisted as `data/gold/_statistical_tests.json`
(reproducible — same `seed` returns identical bootstrap samples).

### Regulatory compliance over time

![Compliance trend](reports/figures/compliance_trend.png)

The retrofit cutover is unambiguous in the data: PM compliance jumps from
~0 % to ~95 %, NOₓ to ~100 %.

### Payback projection

![Payback curve](reports/figures/payback_curve.png)

Cumulative savings cross the $85 k CAPEX line at month **18**, consistent
with the project's stated "<2 year" payback. Solid line is observed
(Jul–Dec 2019); dashed line projects at the average savings rate.

Financial parameters live in `Settings.financial` and are env-overridable
for sensitivity analyses:

```bash
ECOFURNACE_FINANCIAL__CAPEX_USD=110000 \
ECOFURNACE_FINANCIAL__FUEL_PRICE_USD_PER_KG=0.18 \
ecofurnace gold
```

More example queries in
[`sql/03_gold_marts.sql`](sql/03_gold_marts.sql).

---

## Silver layer · star schema with hard contracts

Silver takes raw Bronze, builds a star schema, and enforces the data
contract through three layers of checks:

![Silver QC dashboard](reports/figures/silver_qc_dashboard.png)

| Check                            | Mechanism                                    | Result on this dataset            |
|----------------------------------|----------------------------------------------|-----------------------------------|
| Schema (types, ranges, enums)    | `pandera.DataFrameModel` per silver table    | 100 % pass on every table         |
| Foreign-key integrity            | explicit `kiln_sk` / `batch_sk` resolution   | 0 violations across 6 fact↔dim FKs |
| Mass conservation (`ac + burn-off ≈ char`) | per-batch residual, ±2 % tolerance | max |residual| = 7.8 ppm           |
| Failing rows                     | **quarantine**: routed to `data/data_quality/quarantine/<table>/run_ts=…/` | does not crash the pipeline |

Star-schema query example — joining `fact_batch` with the kiln dimension
to surface configuration alongside performance:

```sql
SELECT
    k.kiln_label, k.heat_recirc_fraction,
    AVG(b.fuel_per_kg_ac) AS fuel_intensity,
    AVG(b.mass_balance_residual) * 100 AS mass_residual_pct
FROM 'data/silver/fact_batch/**/*.parquet' b
JOIN 'data/silver/dim_kiln/*.parquet'      k USING (kiln_sk)
GROUP BY k.kiln_label, k.heat_recirc_fraction;
```

```
┌───────────────┬──────────────────────┬────────────────┬───────────────────┐
│  kiln_label   │ heat_recirc_fraction │ fuel_intensity │ mass_residual_pct │
├───────────────┼──────────────────────┼────────────────┼───────────────────┤
│ artisanal_pre │                  0.0 │           1.83 │               0.0 │
│ eco_post      │                  0.3 │           0.77 │              -0.0 │
└───────────────┴──────────────────────┴────────────────┴───────────────────┘
```

More example queries in [`sql/02_silver_starschema.sql`](sql/02_silver_starschema.sql).

---

## Tech stack

| Layer            | Tool                                            |
|------------------|-------------------------------------------------|
| Packaging        | `hatchling` + PEP 621 `pyproject.toml`          |
| Config           | `pydantic` + `pydantic-settings`                |
| Numerics         | `numpy` · `scipy.integrate.solve_ivp`           |
| Storage          | **Parquet + Hive partitions** (`zstd`)          |
| Analytics engine | **DuckDB** (single-binary, no server)           |
| Validation       | `pandera` ✓ (Phase 2)                            |
| Tests            | `pytest` · `hypothesis`                         |
| Quality gates    | `ruff` · `black` · `mypy` · `pre-commit`        |
| CI               | GitHub Actions (matrix py3.10–3.12)             |
| Dashboard        | `streamlit` + `plotly` ✓ (Phase 4)              |
| Reports          | `python-docx` ✓ (Phase 4)                       |

---

## Quick-start

```bash
# 1. Clone & install
git clone https://github.com/anthoadc-AI/Industrial-EcoFurnace-Design.git
cd Industrial-EcoFurnace-Design
pip install -e ".[dev,notebooks,dashboard]"
pre-commit install

# 2. Run the full medallion pipeline (~10 s end-to-end on a laptop)
ecofurnace bronze   # → data/bronze/
ecofurnace silver   # → data/silver/  + _qc_report.csv
ecofurnace gold     # → data/gold/    + marts.duckdb + _statistical_tests.json
# (or:  ecofurnace all)

# 3. Tests (38 unit tests across physics + silver + gold)
pytest

# 4. Query the Gold marts via DuckDB
duckdb data/gold/marts.duckdb -c "
  SELECT kiln_label, avg_throughput_kg_h, avg_fuel_intensity, pm_compliance_pct
  FROM kpi_period_summary;
"

# 5. Launch the interactive dashboard
ecofurnace dashboard               # http://localhost:8501

# 6. Generate the executive Word report
ecofurnace report                  # → reports/EcoFurnace_Executive_Report.docx

# 7. Regenerate every figure
python scripts/plot_kpi_with_ci.py
python scripts/plot_payback.py
python scripts/plot_compliance_trend.py
python scripts/plot_silver_qc.py
python scripts/plot_kpi_before_after.py
python scripts/plot_physics_validation.py
```

For a CI-friendly truncated run:

```bash
ECOFURNACE_SIMULATION__N_DAYS=7 ecofurnace bronze
```

Show resolved settings:

```bash
ecofurnace info
```

---

## Repository layout

```
.
├── src/ecofurnace/
│   ├── config.py              # Pydantic settings, kiln configs (literature-calibrated)
│   ├── cli.py                 # `ecofurnace` console script (Typer)
│   ├── simulation/
│   │   ├── kiln_physics.py    # Arrhenius + ODE solver (the rigorous core)
│   │   ├── sensor_streams.py  # AR(1) drift + thermocouple noise
│   │   ├── emissions.py       # CEMS records with treatment efficiency
│   │   └── batch_generator.py # Schedules batches across operating period
│   ├── pipelines/
│   │   ├── bronze.py          # Hive-partitioned parquet writer (Phase 1)
│   │   ├── silver/            # Phase 2: Pandera + star schema + quarantine
│   │   │   ├── schemas.py        # Pandera DataFrameModels (the data contract)
│   │   │   ├── dimensions.py     # dim_kiln, dim_operator, dim_date
│   │   │   ├── facts.py          # fact_batch, fact_sensor_5min, …
│   │   │   ├── data_quality.py   # validate_with_quarantine, FK & mass checks
│   │   │   └── runner.py         # orchestrator
│   │   └── gold/              # Phase 3: KPI marts + stats + financial
│   │       ├── marts.py          # DuckDB SQL builders for the 3 KPI marts
│   │       ├── financial.py      # payback model with forward projection
│   │       └── runner.py         # orchestrator + statistical-tests harness
│   ├── analytics/
│   │   └── stats.py           # Welch t-test, bootstrap CI, Cohen's d
│   └── reports/
│       └── executive_report.py # python-docx Word-report generator
├── dashboards/
│   └── streamlit_app.py       # Phase 4 interactive dashboard
├── tests/unit/                # 42 tests across physics + silver + gold + reports
├── docs/
│   ├── architecture.md        # ADR-style decisions
│   └── data_dictionary.md     # Field-level docs
├── data/                      # Regenerable; `.gitignored`
├── scripts/
│   ├── plot_physics_validation.py
│   └── plot_kpi_before_after.py
├── reports/figures/
├── notebooks/                 # Exploratory (Phase 2/3)
├── dashboards/                # Streamlit (Phase 3)
├── sql/                       # Reusable DuckDB queries
├── Makefile
├── pyproject.toml
├── .pre-commit-config.yaml
└── .github/workflows/ci.yml
```

---

## Roadmap

- **Phase 1** ✅ — foundation, packaging, CI, physics simulator, Bronze parquet ingest.
- **Phase 2** ✅ — Silver: Pandera schemas, star schema, FK + mass-conservation tests, quarantine pattern.
- **Phase 3** ✅ — Gold marts in DuckDB, Welch + bootstrap CI + Cohen's d on every delta, payback model with projection.
- **Phase 4** ✅ — interactive Streamlit dashboard with sensitivity sliders, auto-generated executive Word report (python-docx).

Detail in [`docs/architecture.md`](docs/architecture.md).

---

## License

MIT. See [`LICENSE`](LICENSE).

## Author

**Anthony Dávila** — Data Engineering @ MIT, mechanical engineer, founder of
[EnerVision Lite](https://enervisionlite.com). Open to remote collaborations
in industrial DE / digital twins / predictive maintenance.

[GitHub @anthoadc-AI](https://github.com/anthoadc-AI)
