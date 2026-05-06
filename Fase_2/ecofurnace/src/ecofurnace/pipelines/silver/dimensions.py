"""Dimension builders.

Each function takes the bronze ``DataFrame`` it derives from and returns
a tidy dimension table with a fresh surrogate key (``*_sk``) plus the
natural key kept around for traceability.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from ecofurnace.config import ARTISANAL_PRE, ECO_POST


def build_dim_kiln() -> pd.DataFrame:
    """Build :class:`dim_kiln` from the configuration registry."""
    rows = []
    for sk, cfg in enumerate([ARTISANAL_PRE, ECO_POST], start=1):
        rows.append(
            {
                "kiln_sk": sk,
                "kiln_id": cfg.kiln_id,
                "kiln_label": cfg.label,
                "setpoint_T_C": cfg.setpoint_T_C,
                "overall_U_W_m2K": cfg.overall_U_W_m2K,
                "burner_max_Q_kW": cfg.burner_max_Q_kW,
                "heat_recirc_fraction": cfg.heat_recirc_fraction,
                "is_current": True,  # SCD-Type-1 for now
            }
        )
    return pd.DataFrame(rows)


def build_dim_operator(bronze_batches: pd.DataFrame) -> pd.DataFrame:
    """Build :class:`dim_operator` from the distinct operators seen in batches."""
    operators = sorted(bronze_batches["operator_id"].dropna().unique())
    return pd.DataFrame(
        {
            "operator_sk": range(1, len(operators) + 1),
            "operator_id": operators,
        }
    )


def build_dim_date(start: date, end: date) -> pd.DataFrame:
    """Build :class:`dim_date` covering the operational window inclusive."""
    days = pd.date_range(start=start, end=end, freq="D")
    df = pd.DataFrame({"date": days})

    df["date_sk"] = (
        df["date"].dt.year * 10000 + df["date"].dt.month * 100 + df["date"].dt.day
    ).astype(int)
    df["year"] = df["date"].dt.year.astype(int)
    df["quarter"] = df["date"].dt.quarter.astype(int)
    df["month"] = df["date"].dt.month.astype(int)
    df["day_of_month"] = df["date"].dt.day.astype(int)
    df["day_of_week"] = df["date"].dt.dayofweek.astype(int)
    df["is_weekend"] = df["day_of_week"] >= 5

    # Phase tag — derived from the project schedule
    def _phase(d: pd.Timestamp) -> str:
        if d.date() <= date(2019, 6, 14):
            return "artisanal_pre"
        if d.date() <= date(2019, 6, 30):
            return "transition"
        return "eco_post"

    df["kiln_phase"] = df["date"].apply(_phase)

    return df[
        [
            "date_sk",
            "date",
            "year",
            "quarter",
            "month",
            "day_of_month",
            "day_of_week",
            "is_weekend",
            "kiln_phase",
        ]
    ]
