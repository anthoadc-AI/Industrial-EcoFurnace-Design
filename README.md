# Industrial EcoFurnace Design — Gambo R.L.
### Ecological Activated-Carbon Kiln: Design, Fabrication & Industrial Implementation

[![Python](https://img.shields.io/badge/Python-3.10-blue?logo=python)](https://python.org)
[![Jupyter](https://img.shields.io/badge/Jupyter-Notebook-orange?logo=jupyter)](https://jupyter.org)
[![SolidWorks](https://img.shields.io/badge/SolidWorks-Simulation-red)](https://solidworks.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Completed%20July%202019-brightgreen)]()

---

## 🇬🇧 English

### Overview

This project documents the full engineering lifecycle of an **ecological activated-carbon kiln** designed, fabricated, and commissioned by **INGEDAV S.R.L.** for **Gambo R.L.** — a charcoal and activated-carbon producer located in Pacata Alta, Cochabamba, Bolivia (February – July 2019).

The project replaced an artisanal kiln with a new **500 kg/h capacity ecological furnace** incorporating combustion gas recirculation, high-efficiency burners, real-time process monitoring, and an integrated emissions treatment system — delivering significant improvements in energy efficiency, environmental performance, and production capacity.

**Project Director:** Anthony Dávila — INGEDAV S.R.L.

---

### Problem Statement

Gambo R.L. faced four critical challenges:

| Challenge | Impact |
|---|---|
| High energy consumption (artisanal kiln) | Elevated operating costs |
| Uncontrolled GHG emissions | Environmental non-compliance |
| Worker exposure to particles and vapors | Health & safety risk |
| Limited production capacity (320 kg/h) | Unable to meet market demand |

---

### Solution Implemented

A custom **ecological kiln** designed with SolidWorks simulation and fabricated in INGEDAV S.R.L. facilities, featuring:

- **High-efficiency burners** with heat recirculation (combustion gas reuse)
- **Integrated gas treatment system** (filters + emissions capture)
- **Programmable digital thermostat** for adaptive process control
- **Real-time monitoring system** for anomaly detection and optimization
- **Capacity:** 500 kg/h activated carbon production

---

### Project Phases

| Phase | Period | Description |
|---|---|---|
| Analysis & Diagnosis | Feb 17 – Feb 22, 2019 | Plant evaluation, data collection, needs assessment |
| Conceptual Design | Feb 25 – Mar 8, 2019 | SolidWorks simulation, design optimization, technical specs |
| Fabrication | Mar 18 – Jun 14, 2019 | Material selection, manufacturing, QC testing |
| Installation & Commissioning | Jun 17 – Jul 18, 2019 | On-site installation, integration, performance calibration |

---

### Key Results

| KPI | Improvement |
|---|---|
| ⚡ Energy consumption | **↓ 25%** |
| 🌿 GHG emissions (CO₂-eq) | **↓ >80%** |
| ♻️ Raw material waste | **↓ 40%** |
| 🫁 Worker particle/vapor exposure | **↓ 60%** |
| 🏭 Production capacity | **↑ 56%** (320 → 500 kg/h) |
| 💰 Estimated payback period | **< 2 years** |

---

### Repository Structure

```
Industrial-EcoFurnace-Design/
├── notebooks/
│   ├── 01_data_generation.ipynb        # Synthetic data calibrated to real project parameters
│   ├── 02_eda_energy_analysis.ipynb    # EDA: production capacity, energy intensity, temperature
│   ├── 03_ghg_emissions_analysis.ipynb # GHG modeling, hypothesis testing (Welch's t-test)
│   └── 04_business_impact_roi.ipynb    # ROI, NPV, payback period analysis
├── data/
│   ├── README.md                       # Synthetic data methodology
│   ├── monthly_operations.csv          # Monthly KPI aggregates (generated)
│   └── daily_batches.csv               # Daily operational records (generated)
├── figures/                            # All analysis charts (generated)
├── reports/
│   └── Gambo_RL_Project_Closure_Report.docx
├── requirements.txt
└── .gitignore
```

---

### Technical Stack

- **Python:** Pandas, NumPy, Matplotlib, Seaborn, SciPy
- **Design & Simulation:** SolidWorks (FEA thermal analysis)
- **Statistical Methods:** Welch's t-test, Cohen's d, NPV / payback analysis
- **Data:** Synthetic, calibrated to real project documentation

---

### How to Run

```bash
git clone https://github.com/YOUR_USERNAME/Industrial-EcoFurnace-Design.git
cd Industrial-EcoFurnace-Design
pip install -r requirements.txt
jupyter notebook
```

Run notebooks **in order** (01 → 04). Notebook 01 generates all data files required by subsequent notebooks.

---

## 🇪🇸 Español

### Descripción General

Este repositorio documenta el ciclo de vida completo de ingeniería de un **horno ecológico para producción de carbón activado**, diseñado, fabricado e implementado por **INGEDAV S.R.L.** para **Gambo R.L.** — empresa productora de carbón vegetal y activado ubicada en Pacata Alta, Cochabamba, Bolivia (febrero – julio 2019).

El proyecto reemplazó un horno artesanal con un nuevo **horno ecológico de 500 kg/h** con recirculación de gases de combustión, quemadores de alta eficiencia, monitoreo en tiempo real y sistema de tratamiento de emisiones.

**Director del Proyecto:** Anthony Dávila — INGEDAV S.R.L.

---

### Problema

| Desafío | Impacto |
|---|---|
| Alto consumo energético (horno artesanal) | Costos operativos elevados |
| Emisiones GEI sin control | Incumplimiento ambiental |
| Exposición de trabajadores a partículas y vapores | Riesgo para la salud |
| Capacidad de producción limitada (320 kg/h) | Demanda insatisfecha |

---

### Resultados Clave

| KPI | Mejora |
|---|---|
| ⚡ Consumo energético | **↓ 25%** |
| 🌿 Emisiones GEI (CO₂-eq) | **↓ >80%** |
| ♻️ Desperdicio de materia prima | **↓ 40%** |
| 🫁 Exposición a partículas/vapores | **↓ 60%** |
| 🏭 Capacidad de producción | **↑ 56%** (320 → 500 kg/h) |
| 💰 Período de recuperación estimado | **< 2 años** |

---

### Nota sobre los Datos

Los datos operativos del cliente son **información confidencial**. Este repositorio utiliza **datos sintéticos calibrados a los parámetros reales** del proyecto según la documentación técnica oficial. Ver `data/README.md` para la metodología completa.

---

### Contexto del Portafolio

Este proyecto es parte del portafolio de ingeniería de datos de **Anthony Dávila**, Ingeniero Mecánico en transición hacia Data Engineering, especializándose en el sector energético. Formación actual: **MIT xPRO Professional Certificate in Data Engineering**.

---

## License

MIT License — © 2024 Anthony Dávila / INGEDAV S.R.L.
