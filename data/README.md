# Data Directory

## Synthetic Data Strategy

The operational data used in this project is **confidential client information** belonging to Gambo R.L.  
Following best practices for public portfolio projects, the datasets in this folder are **synthetic data calibrated to the real project parameters** as documented in the official technical closure report.

### Why Synthetic Data?

- Preserves client confidentiality (NDA / commercial sensitivity)
- Allows full public reproducibility of all analyses
- Reflects real engineering outcomes — all KPIs are anchored to documented project results

### Calibration Anchors (from real project documentation)

| Parameter | Value | Source |
|---|---|---|
| New kiln production capacity | 500 kg/h | Design specification |
| Energy consumption reduction | 25% | Project closure report |
| Raw material waste reduction | 40% | Project closure report |
| GHG emissions reduction | >80% | Environmental assessment |
| Worker exposure reduction | 60% | Health & safety report |
| Project period | Feb 14 – Jul 18, 2019 | Project schedule |

### Files

| File | Description |
|---|---|
| `monthly_operations.csv` | Monthly aggregated KPIs: production, energy, GHG, waste, exposure index |
| `daily_batches.csv` | Daily operational records including temperature, energy intensity |
| `data_dictionary.json` | Variable definitions and units |

### Generation

All datasets are generated in `notebooks/01_data_generation.ipynb` using `numpy.random.seed(42)` for full reproducibility.
