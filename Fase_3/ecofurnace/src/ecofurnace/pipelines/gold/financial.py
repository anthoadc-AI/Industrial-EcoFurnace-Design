"""Financial model for the kiln retrofit.

Computes a monthly cashflow over the eco-kiln operating period and the
cumulative payback against the one-time CAPEX.

Cashflow components
-------------------
* **Fuel savings** — driven by per-batch fuel intensity reduction.
  Compared against a counter-factual: "what would the artisanal kiln have
  spent on fuel to produce the same AC tonnage?"
* **Production revenue uplift** — eco kiln makes more AC in the same
  period, valued at the market AC price.
* **Maintenance savings** — fewer events × cost per event.
* **Avoided regulatory fines** — flat monthly figure, only when the kiln
  is operating in the eco phase.

Output
------
A monthly DataFrame with running totals and the implied payback month.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from ecofurnace.config import FinancialConfig


def build_financial_payback(
    con: duckdb.DuckDBPyConnection,
    kpi_kiln_daily: pd.DataFrame,
    period_summary: pd.DataFrame,
    fin: FinancialConfig,
) -> pd.DataFrame:
    """Monthly cashflow + cumulative payback curve.

    Parameters
    ----------
    con
        DuckDB connection (used to register & join temp tables).
    kpi_kiln_daily
        Output of :func:`build_kpi_kiln_daily`.
    period_summary
        Output of :func:`build_kpi_period_summary` — used to extract the
        artisanal benchmark fuel intensity.
    fin
        :class:`FinancialConfig` with prices and CAPEX.
    """
    # --- 1. Monthly aggregates of the eco kiln ---
    if (period_summary["kiln_label"] == "artisanal_pre").any():
        artisanal = period_summary.loc[
            period_summary["kiln_label"] == "artisanal_pre"
        ].iloc[0]
        artisanal_intensity = float(artisanal["avg_fuel_intensity"])
    else:
        artisanal_intensity = float("nan")

    eco_daily = kpi_kiln_daily[kpi_kiln_daily["kiln_label"] == "eco_post"].copy()
    if eco_daily.empty:
        return pd.DataFrame()

    eco_daily["date"] = pd.to_datetime(eco_daily["date"])
    eco_daily["month_start"] = eco_daily["date"].values.astype("datetime64[M]")

    monthly = eco_daily.groupby("month_start", as_index=False).agg(
        ac_produced_kg=("ac_produced_kg", "sum"),
        fuel_eco_kg=("fuel_consumed_kg", "sum"),
        maintenance_events=("maintenance_events", "sum"),
    )

    # --- 2. Counter-factual fuel spend at artisanal intensity ---
    monthly["fuel_artisanal_counterfactual_kg"] = (
        monthly["ac_produced_kg"] * artisanal_intensity
    )
    monthly["fuel_savings_kg"] = (
        monthly["fuel_artisanal_counterfactual_kg"] - monthly["fuel_eco_kg"]
    )

    # --- 3. USD components ---
    monthly["fuel_savings_USD"] = monthly["fuel_savings_kg"] * fin.fuel_price_USD_per_kg
    # AC market value — treats the entire production as net revenue uplift
    # available against CAPEX. (Conservative: in practice this should be net
    # of variable costs other than fuel; we keep it simple here.)
    monthly["ac_revenue_USD"] = monthly["ac_produced_kg"] * fin.ac_price_USD_per_kg

    # Maintenance savings: artisanal incident rate × cost, minus eco actuals
    artisanal_events_per_month = (
        artisanal["maintenance_events"] / 4 if (period_summary["kiln_label"] == "artisanal_pre").any() else 2.0
    )
    monthly["maintenance_savings_USD"] = (
        (artisanal_events_per_month - monthly["maintenance_events"])
        * fin.maintenance_cost_USD_per_event
    )

    monthly["avoided_fines_USD"] = float(fin.monthly_avoided_fine_USD)

    monthly["monthly_savings_USD"] = (
        monthly["fuel_savings_USD"]
        + monthly["maintenance_savings_USD"]
        + monthly["avoided_fines_USD"]
    )

    # --- 4. Running totals ---
    monthly = monthly.sort_values("month_start").reset_index(drop=True)
    monthly["cumulative_savings_USD"] = monthly["monthly_savings_USD"].cumsum()
    monthly["capex_USD"] = float(fin.capex_USD)
    monthly["net_position_USD"] = monthly["cumulative_savings_USD"] - fin.capex_USD

    # --- 5. Payback indicator ---
    paid_back = monthly["net_position_USD"] >= 0
    if paid_back.any():
        payback_idx = int(np.argmax(paid_back.values))
        monthly["months_since_start"] = monthly.index + 1
        monthly["is_payback_month"] = monthly.index == payback_idx
    else:
        monthly["months_since_start"] = monthly.index + 1
        monthly["is_payback_month"] = False

    # Tidy column order
    cols = [
        "month_start",
        "months_since_start",
        "ac_produced_kg",
        "fuel_eco_kg",
        "fuel_artisanal_counterfactual_kg",
        "fuel_savings_kg",
        "fuel_savings_USD",
        "maintenance_events",
        "maintenance_savings_USD",
        "avoided_fines_USD",
        "monthly_savings_USD",
        "cumulative_savings_USD",
        "capex_USD",
        "net_position_USD",
        "is_payback_month",
    ]
    monthly = monthly[cols].copy()
    monthly["is_projected"] = False

    # --- 6. Forward projection until payback ---
    # Extrapolate at the average monthly savings rate so the cashflow curve
    # actually crosses break-even (real eco-period in the data is only 6 months).
    if not monthly["is_payback_month"].any():
        avg_savings = float(monthly["monthly_savings_USD"].mean())
        avg_ac_kg = float(monthly["ac_produced_kg"].mean())
        avg_fuel = float(monthly["fuel_eco_kg"].mean())
        avg_fuel_save = float(monthly["fuel_savings_kg"].mean())
        avg_fuel_save_usd = float(monthly["fuel_savings_USD"].mean())
        avg_maint_save = float(monthly["maintenance_savings_USD"].mean())
        avg_fines = float(monthly["avoided_fines_USD"].mean())

        last_month = monthly["month_start"].max()
        last_cum = float(monthly["cumulative_savings_USD"].iloc[-1])
        last_idx = int(monthly["months_since_start"].max())
        capex = float(fin.capex_USD)

        # Convert to pandas Timestamp so DateOffset arithmetic is clean.
        m = pd.Timestamp(last_month)

        proj_rows = []
        cum = last_cum
        i = last_idx
        max_proj_months = 36  # cap to avoid pathological loops
        while cum - capex < 0 and i - last_idx < max_proj_months:
            i += 1
            m = m + pd.DateOffset(months=1)
            cum += avg_savings
            proj_rows.append(
                {
                    "month_start": m,
                    "months_since_start": i,
                    "ac_produced_kg": avg_ac_kg,
                    "fuel_eco_kg": avg_fuel,
                    "fuel_artisanal_counterfactual_kg": avg_fuel + avg_fuel_save,
                    "fuel_savings_kg": avg_fuel_save,
                    "fuel_savings_USD": avg_fuel_save_usd,
                    "maintenance_events": float("nan"),
                    "maintenance_savings_USD": avg_maint_save,
                    "avoided_fines_USD": avg_fines,
                    "monthly_savings_USD": avg_savings,
                    "cumulative_savings_USD": cum,
                    "capex_USD": capex,
                    "net_position_USD": cum - capex,
                    "is_payback_month": False,
                    "is_projected": True,
                }
            )
        if proj_rows:
            proj_df = pd.DataFrame(proj_rows)
            monthly = pd.concat([monthly, proj_df], ignore_index=True)

        # Re-flag the first payback month
        net = monthly["net_position_USD"].to_numpy()
        if (net >= 0).any():
            payback_idx = int(np.argmax(net >= 0))
            monthly.loc[payback_idx, "is_payback_month"] = True

    # Round only numeric columns (datetime columns dislike .round)
    num_cols = monthly.select_dtypes(include=["float", "int"]).columns
    monthly[num_cols] = monthly[num_cols].round(2)
    return monthly
