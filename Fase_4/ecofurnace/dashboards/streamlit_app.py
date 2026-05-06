"""Streamlit dashboard for the EcoFurnace medallion pipeline.

Reads from ``data/gold/marts.duckdb`` and presents the operational story
interactively: headline KPIs, daily trends, compliance, statistical tests,
and a sensitivity-aware payback calculator.

Run::

    streamlit run dashboards/streamlit_app.py
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# --- Project paths ---
_THIS = Path(__file__).resolve()
PROJECT_ROOT = _THIS.parents[1]
GOLD_DIR = PROJECT_ROOT / "data" / "gold"
MARTS_DB = GOLD_DIR / "marts.duckdb"
STATS_PATH = GOLD_DIR / "_statistical_tests.json"


# =================================================================
# Page configuration
# =================================================================
st.set_page_config(
    page_title="EcoFurnace · Operations Dashboard",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)

ECO = "#0F6E56"
ART = "#993C1D"


# =================================================================
# Data loading (cached)
# =================================================================
@st.cache_data(show_spinner=False)
def _load_marts() -> dict:
    if not MARTS_DB.exists():
        return {}
    con = duckdb.connect(str(MARTS_DB), read_only=True)
    out = {
        "kpi_kiln_daily": con.sql("SELECT * FROM kpi_kiln_daily").to_df(),
        "kpi_period_summary": con.sql("SELECT * FROM kpi_period_summary").to_df(),
        "kpi_emissions_compliance": con.sql("SELECT * FROM kpi_emissions_compliance").to_df(),
        "financial_payback": con.sql("SELECT * FROM financial_payback").to_df(),
    }
    con.close()
    return out


@st.cache_data(show_spinner=False)
def _load_stats() -> list[dict]:
    if not STATS_PATH.exists():
        return []
    with open(STATS_PATH) as fh:
        return json.load(fh).get("comparisons", [])


marts = _load_marts()
stats = _load_stats()

if not marts:
    st.error(
        "Gold layer not found. Run `ecofurnace bronze && ecofurnace silver "
        "&& ecofurnace gold` from the project root, then refresh."
    )
    st.stop()

period = marts["kpi_period_summary"]
art_row = period[period["kiln_label"] == "artisanal_pre"].iloc[0]
eco_row = period[period["kiln_label"] == "eco_post"].iloc[0]
daily = marts["kpi_kiln_daily"].copy()
daily["date"] = pd.to_datetime(daily["date"])
compliance = marts["kpi_emissions_compliance"].copy()
compliance["date"] = pd.to_datetime(compliance["date"])
payback = marts["financial_payback"].copy()
payback["month_start"] = pd.to_datetime(payback["month_start"])


# =================================================================
# Sidebar
# =================================================================
st.sidebar.title("🔥 EcoFurnace")
st.sidebar.markdown(
    "Activated-carbon kiln retrofit · operational dashboard\n\n"
    "Reads `data/gold/marts.duckdb`."
)

date_min = daily["date"].min().date()
date_max = daily["date"].max().date()
sel_dates = st.sidebar.date_input(
    "Operational date range",
    value=(date_min, date_max),
    min_value=date_min, max_value=date_max,
)
if isinstance(sel_dates, tuple) and len(sel_dates) == 2:
    start_d, end_d = sel_dates
else:
    start_d, end_d = date_min, date_max

kilns_available = sorted(daily["kiln_label"].unique())
sel_kilns = st.sidebar.multiselect(
    "Kilns to display", kilns_available, default=kilns_available
)

st.sidebar.markdown("---")
st.sidebar.markdown("**Payback sensitivity**")
sens_capex = st.sidebar.slider(
    "CAPEX (USD)", min_value=40_000, max_value=200_000,
    value=int(payback["capex_USD"].iloc[0]), step=5_000, format="%d",
)
sens_fuel_multiplier = st.sidebar.slider(
    "Fuel-price multiplier", min_value=0.5, max_value=2.0, value=1.0, step=0.1,
    help="Multiplies the modelled fuel-savings stream.",
)

# Filter
mask = (
    daily["date"].dt.date.between(start_d, end_d)
    & daily["kiln_label"].isin(sel_kilns)
)
daily_f = daily.loc[mask].copy()

mask_c = (
    compliance["date"].dt.date.between(start_d, end_d)
    & compliance["kiln_label"].isin(sel_kilns)
)
compliance_f = compliance.loc[mask_c].copy()


# =================================================================
# Header
# =================================================================
st.title("EcoFurnace · operations & retrofit review")
st.caption(
    "Interactive view of the Gold KPI marts. Numbers are computed from "
    "Silver via DuckDB; this page only renders. Filters do not mutate data."
)

# =================================================================
# KPI cards row
# =================================================================
col1, col2, col3, col4 = st.columns(4)


def _kpi_card(col, label: str, eco_v: float, art_v: float, fmt: str,
              better: str, suffix: str = "") -> None:
    # When the baseline is near zero, a relative-change percentage is
    # meaningless (or infinite). Fall back to absolute "percentage points".
    use_pp = abs(art_v) < 1.0 and "%" in suffix
    if use_pp:
        delta_pp = eco_v - art_v
        sign = "↑" if delta_pp > 0 else "↓"
        delta_str = f"{sign} {abs(delta_pp):.1f} pp vs artisanal"
        is_improvement = (delta_pp > 0 and better == "higher") or (
            delta_pp < 0 and better == "lower"
        )
    else:
        if better == "lower":
            delta_pct = (art_v - eco_v) / art_v * 100 if art_v else 0
        else:
            delta_pct = (eco_v - art_v) / art_v * 100 if art_v else 0
        sign = "↑" if delta_pct > 0 else "↓"
        delta_str = f"{sign} {abs(delta_pct):.1f}% vs artisanal"
        is_improvement = delta_pct > 0
    col.metric(
        label=label,
        value=f"{eco_v:{fmt}}{suffix}",
        delta=delta_str,
        delta_color="normal" if is_improvement else "inverse",
    )


_kpi_card(col1, "Throughput",
          eco_row["avg_throughput_kg_h"], art_row["avg_throughput_kg_h"],
          ".0f", "higher", " kg AC/h")
_kpi_card(col2, "Fuel intensity",
          eco_row["avg_fuel_intensity"], art_row["avg_fuel_intensity"],
          ".2f", "lower", " kg/kg AC")
_kpi_card(col3, "PM concentration",
          eco_row["avg_pm_mg_m3"], art_row["avg_pm_mg_m3"],
          ".0f", "lower", " mg/m³")
_kpi_card(col4, "PM compliance rate",
          eco_row["pm_compliance_pct"], art_row["pm_compliance_pct"],
          ".1f", "higher", " %")

st.markdown("&nbsp;")


# =================================================================
# Section: trends
# =================================================================
st.subheader("Daily operational trends")

t1, t2 = st.tabs(["Fuel intensity & throughput", "Production volume"])

with t1:
    fig = go.Figure()
    for label in sel_kilns:
        sub = daily_f[daily_f["kiln_label"] == label]
        if sub.empty:
            continue
        color = ART if label == "artisanal_pre" else ECO
        fig.add_trace(go.Scatter(
            x=sub["date"], y=sub["fuel_per_kg_ac"],
            mode="lines+markers", name=f"{label} · fuel intensity",
            line={"color": color, "width": 1.5}, marker={"size": 4},
        ))
        fig.add_trace(go.Scatter(
            x=sub["date"], y=sub["throughput_kg_h"],
            mode="lines+markers", name=f"{label} · throughput",
            line={"color": color, "width": 1.5, "dash": "dot"},
            marker={"size": 4},
            yaxis="y2",
        ))
    fig.update_layout(
        height=420, margin={"l": 40, "r": 40, "t": 20, "b": 40},
        yaxis={"title": "Fuel intensity [kg/kg AC]"},
        yaxis2={"title": "Throughput [kg AC/h]", "overlaying": "y", "side": "right"},
        legend={"orientation": "h", "y": -0.18},
        plot_bgcolor="white",
    )
    fig.update_xaxes(showgrid=True, gridcolor="rgba(200,200,200,0.4)")
    st.plotly_chart(fig, use_container_width=True)

with t2:
    daily_f["ac_kg"] = daily_f["ac_produced_kg"]
    fig = px.bar(
        daily_f, x="date", y="ac_kg", color="kiln_label",
        color_discrete_map={"artisanal_pre": ART, "eco_post": ECO},
        labels={"ac_kg": "AC produced [kg/day]", "date": ""},
    )
    fig.update_layout(
        height=380, margin={"l": 40, "r": 40, "t": 20, "b": 40},
        legend_title=None, plot_bgcolor="white",
    )
    st.plotly_chart(fig, use_container_width=True)


# =================================================================
# Section: compliance
# =================================================================
st.subheader("Regulatory compliance")
fig = go.Figure()
for label in sel_kilns:
    sub = compliance_f[compliance_f["kiln_label"] == label]
    if sub.empty:
        continue
    color = ART if label == "artisanal_pre" else ECO
    fig.add_trace(go.Scatter(
        x=sub["date"], y=sub["pm_compliance_pct"],
        mode="lines+markers", name=f"{label} · PM",
        line={"color": color, "width": 1.5}, marker={"size": 4},
    ))
    fig.add_trace(go.Scatter(
        x=sub["date"], y=sub["nox_compliance_pct"],
        mode="lines+markers", name=f"{label} · NOₓ",
        line={"color": color, "width": 1.5, "dash": "dash"},
        marker={"size": 4},
    ))
fig.add_hline(y=95, line_dash="dot", line_color="grey",
              annotation_text="95% target", annotation_position="top right")
fig.update_layout(
    height=400, margin={"l": 40, "r": 40, "t": 20, "b": 40},
    yaxis={"title": "Compliance [%]", "range": [-3, 105]},
    legend={"orientation": "h", "y": -0.18},
    plot_bgcolor="white",
)
fig.update_xaxes(showgrid=True, gridcolor="rgba(200,200,200,0.4)")
st.plotly_chart(fig, use_container_width=True)


# =================================================================
# Section: statistical tests
# =================================================================
st.subheader("Statistical inference · artisanal vs eco")
st.caption(
    "Welch's t-test (unequal variances) · bootstrap 95 % CI on the mean "
    "difference · Cohen's d effect size."
)

if stats:
    rows = []
    for r in stats:
        if r["metric"] in (
            "fuel_per_kg_ac", "throughput_kg_h", "duration_h",
            "pm_mg_m3", "nox_mg_m3", "co2_kg_h",
        ):
            rows.append({
                "Metric": r["metric"],
                "Artisanal mean": f"{r['mean_a']:.3g}",
                "Eco mean": f"{r['mean_b']:.3g}",
                "Δ (absolute)": f"{r['mean_diff']:+.3g}",
                "Δ%": f"{r['rel_change_pct']:+.1f}%",
                "p-value": "<1e-300" if r["p_value"] < 1e-300 else f"{r['p_value']:.2e}",
                "Cohen's d": f"{r['cohens_d']:+.2f}",
                "95% CI": f"[{r['ci_low']:+.3g}, {r['ci_high']:+.3g}]",
            })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


# =================================================================
# Section: payback sensitivity
# =================================================================
st.subheader("Payback projection & sensitivity")

# Rebuild a sensitivity-adjusted cumulative line.
real = payback[~payback["is_projected"]].copy()
proj = payback[payback["is_projected"]].copy()

avg_savings_obs = real["monthly_savings_USD"].mean()
adj_factor = sens_fuel_multiplier  # treat the slider as multiplying net monthly savings
adj_real = real["monthly_savings_USD"] * adj_factor
adj_real_cum = adj_real.cumsum()

# Project at adjusted average until breakeven OR 36 months capped
adj_avg = adj_real.mean()
n_real = len(adj_real_cum)
months_total = list(range(1, n_real + 37))
cum = list(adj_real_cum.values)
month_starts = list(real["month_start"].values)

m = pd.Timestamp(real["month_start"].max())
i_proj = 0
while (cum[-1] < sens_capex) and i_proj < 36:
    i_proj += 1
    m = m + pd.DateOffset(months=1)
    cum.append(cum[-1] + adj_avg)
    month_starts.append(m.to_datetime64())

months_total = months_total[: len(cum)]
months_real_count = n_real

fig = go.Figure()
# Observed (with sensitivity multiplier applied)
fig.add_trace(go.Scatter(
    x=months_total[:months_real_count], y=cum[:months_real_count],
    mode="lines+markers", name="Cumulative savings (observed × sensitivity)",
    line={"color": ECO, "width": 2.4}, marker={"size": 6},
))
if len(cum) > months_real_count:
    fig.add_trace(go.Scatter(
        x=months_total[months_real_count - 1:], y=cum[months_real_count - 1:],
        mode="lines+markers", name="Cumulative savings (projected)",
        line={"color": ECO, "width": 2.0, "dash": "dash"}, marker={"size": 4},
    ))
fig.add_hline(
    y=sens_capex, line_dash="dot", line_color=ART,
    annotation_text=f"CAPEX = ${sens_capex:,}", annotation_position="top left",
)
# Mark payback if reached
exceeded = [i for i, v in enumerate(cum) if v >= sens_capex]
if exceeded:
    pb = exceeded[0]
    fig.add_vline(x=months_total[pb], line_dash="dashdot", line_color="grey")
    fig.add_annotation(
        x=months_total[pb], y=cum[pb],
        text=f"Payback: month {months_total[pb]}",
        showarrow=True, arrowhead=2, ax=-60, ay=-40,
        bgcolor="#FFF8DC", bordercolor="#999", borderwidth=1, borderpad=4,
    )

fig.update_layout(
    height=420, margin={"l": 40, "r": 40, "t": 30, "b": 40},
    xaxis={"title": "Months since retrofit commissioning"},
    yaxis={"title": "USD"},
    legend={"orientation": "h", "y": -0.18},
    plot_bgcolor="white",
)
fig.update_xaxes(showgrid=True, gridcolor="rgba(200,200,200,0.4)")
fig.update_yaxes(showgrid=True, gridcolor="rgba(200,200,200,0.4)")
st.plotly_chart(fig, use_container_width=True)

# Summary metric
breakeven_month = months_total[exceeded[0]] if exceeded else None
c1, c2, c3 = st.columns(3)
c1.metric("CAPEX threshold", f"${sens_capex:,}")
c2.metric("Avg observed savings (× sens)", f"${adj_avg:,.0f}/mo")
c3.metric(
    "Implied payback",
    f"month {breakeven_month}" if breakeven_month else "> 36 months",
    delta=None,
)


# =================================================================
# Footer
# =================================================================
st.markdown("---")
st.caption(
    "📊 Data: physics-based simulator → Bronze (Hive parquet) → Silver "
    "(Pandera + star schema) → Gold (DuckDB marts + bootstrap CIs) → "
    "this dashboard. End-to-end runtime on a laptop: ~10 s."
)
