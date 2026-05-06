"""Tests for the Gold layer — statistical inference, marts, and payback model."""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest

from ecofurnace.analytics.stats import (
    bootstrap_mean_diff_ci,
    cohens_d,
    compare_groups,
    welch_t_test,
)
from ecofurnace.config import FinancialConfig
from ecofurnace.pipelines.gold.financial import build_financial_payback


# =================================================================
# Statistical primitives
# =================================================================
def test_welch_detects_clear_difference() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=200)
    b = rng.normal(2, 1, size=200)
    t, df, p = welch_t_test(a, b)
    assert p < 1e-10
    assert df > 100   # Welch–Satterthwaite ≈ 2(n-1) when variances are equal


def test_welch_no_difference() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=200)
    b = rng.normal(0, 1, size=200)
    _, _, p = welch_t_test(a, b)
    assert p > 0.05


def test_welch_requires_min_samples() -> None:
    with pytest.raises(ValueError):
        welch_t_test(np.array([1.0]), np.array([2.0]))


def test_bootstrap_ci_covers_true_difference() -> None:
    rng = np.random.default_rng(42)
    a = rng.normal(0, 1, size=300)
    b = rng.normal(2, 1, size=300)
    lo, hi = bootstrap_mean_diff_ci(a, b, n_iterations=1000, seed=42)
    # True difference is 2.0; CI should cover it.
    assert lo < 2.0 < hi


def test_bootstrap_ci_seeded_reproducibility() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=100)
    b = rng.normal(0.5, 1, size=100)
    out1 = bootstrap_mean_diff_ci(a, b, n_iterations=500, seed=7)
    out2 = bootstrap_mean_diff_ci(a, b, n_iterations=500, seed=7)
    assert out1 == out2


def test_cohens_d_signs() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=200)
    b_higher = rng.normal(1, 1, size=200)
    b_lower = rng.normal(-1, 1, size=200)
    assert cohens_d(a, b_higher) > 0
    assert cohens_d(a, b_lower) < 0


def test_cohens_d_zero_when_identical() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=400)
    # Same distribution — d should be near zero.
    assert abs(cohens_d(a, a)) < 0.01


def test_compare_groups_returns_complete_record() -> None:
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, size=150)
    b = rng.normal(1.5, 1, size=200)
    res = compare_groups("delta", a, b, n_iterations=500, seed=0)
    assert res.metric == "delta"
    assert res.n_a == 150
    assert res.n_b == 200
    assert res.p_value < 1e-10
    assert res.cohens_d > 0
    assert res.ci_low < res.mean_diff < res.ci_high
    d = res.to_dict()
    assert "rel_change_pct" in d


# =================================================================
# Financial payback model
# =================================================================
def _fake_kpi_daily(months: int = 6, ac_per_month: float = 30_000.0) -> pd.DataFrame:
    """Build a minimal kpi_kiln_daily mart for the eco kiln."""
    rows = []
    base = pd.Timestamp("2019-07-01")
    for m in range(months):
        for d in range(28):  # 28 days of operation per month
            rows.append(
                {
                    "kiln_id": "K-02-ECO",
                    "kiln_label": "eco_post",
                    "date": base + pd.DateOffset(months=m, days=d),
                    "batches_run": 2,
                    "ac_produced_kg": ac_per_month / 28.0,
                    "fuel_consumed_kg": (ac_per_month / 28.0) * 0.77,
                    "maintenance_events": 0,
                }
            )
    return pd.DataFrame(rows)


def _fake_period_summary(intensity_artisanal: float = 1.83) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"kiln_label": "artisanal_pre", "avg_fuel_intensity": intensity_artisanal,
             "maintenance_events": 8},
            {"kiln_label": "eco_post", "avg_fuel_intensity": 0.77, "maintenance_events": 4},
        ]
    )


def test_financial_payback_includes_capex_baseline() -> None:
    daily = _fake_kpi_daily()
    summary = _fake_period_summary()
    fin = FinancialConfig(capex_USD=80_000.0)
    pb = build_financial_payback(duckdb.connect(), daily, summary, fin)

    # Constant CAPEX column
    assert (pb["capex_USD"] == 80_000.0).all()
    # First-month cumulative equals the first month's savings
    first_savings = float(pb["monthly_savings_USD"].iloc[0])
    assert pb["cumulative_savings_USD"].iloc[0] == pytest.approx(first_savings, rel=1e-6)


def test_financial_payback_eventually_breaks_even() -> None:
    daily = _fake_kpi_daily(months=6)
    summary = _fake_period_summary()
    fin = FinancialConfig(capex_USD=85_000.0)
    pb = build_financial_payback(duckdb.connect(), daily, summary, fin)

    assert pb["is_payback_month"].any(), "Projection should reach break-even"
    payback_row = pb[pb["is_payback_month"]].iloc[0]
    assert payback_row["net_position_USD"] >= 0


def test_financial_payback_marks_real_vs_projected() -> None:
    daily = _fake_kpi_daily(months=6)
    summary = _fake_period_summary()
    fin = FinancialConfig(capex_USD=85_000.0)
    pb = build_financial_payback(duckdb.connect(), daily, summary, fin)
    n_real = int((~pb["is_projected"]).sum())
    n_proj = int(pb["is_projected"].sum())
    assert n_real == 6
    assert n_proj > 0
    # Months should be strictly increasing
    assert pb["months_since_start"].is_monotonic_increasing
