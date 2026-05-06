"""Gold pipeline runner.

End-to-end orchestrator that:

1. reads Silver via DuckDB,
2. builds the four KPI marts,
3. runs Welch's t-test + bootstrap CI + Cohen's d on every headline KPI,
4. writes everything to ``data/gold/`` as Parquet **and** materialises a
   single ``marts.duckdb`` for fast dashboard queries,
5. emits a ``_statistical_tests.json`` report.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ecofurnace.analytics.stats import GroupComparison, compare_groups
from ecofurnace.config import get_settings
from ecofurnace.pipelines.gold.financial import build_financial_payback
from ecofurnace.pipelines.gold.marts import (
    build_kpi_emissions_compliance,
    build_kpi_kiln_daily,
    build_kpi_period_summary,
)

logger = logging.getLogger(__name__)


# =================================================================
# Statistical tests on per-batch fact data
# =================================================================
def _run_statistical_tests(
    silver_dir: Path, n_iterations: int, seed: int
) -> list[GroupComparison]:
    """Compare artisanal vs eco on every headline KPI using fact_batch & fact_emissions."""

    fb = silver_dir / "fact_batch" / "**" / "*.parquet"
    fe = silver_dir / "fact_emissions_15min" / "**" / "*.parquet"
    dk = silver_dir / "dim_kiln" / "dim_kiln.parquet"

    con = duckdb.connect()
    batches = con.sql(
        f"""
        SELECT k.kiln_label, b.fuel_per_kg_ac, b.duration_h, b.ac_output_kg,
               b.ac_output_kg / b.duration_h AS throughput_kg_h,
               b.burn_off_pct
        FROM '{fb}' b
        JOIN '{dk}' k USING (kiln_sk)
        """
    ).to_df()
    emissions = con.sql(
        f"""
        SELECT k.kiln_label, e.pm_mg_m3, e.nox_mg_m3, e.co2_kg_h
        FROM '{fe}' e
        JOIN '{dk}' k USING (kiln_sk)
        """
    ).to_df()
    con.close()

    art = batches[batches["kiln_label"] == "artisanal_pre"]
    eco = batches[batches["kiln_label"] == "eco_post"]
    art_em = emissions[emissions["kiln_label"] == "artisanal_pre"]
    eco_em = emissions[emissions["kiln_label"] == "eco_post"]

    metrics_batch = [
        ("fuel_per_kg_ac", "kg fuel / kg AC"),
        ("throughput_kg_h", "kg AC / h"),
        ("duration_h", "h"),
        ("burn_off_pct", "%"),
    ]
    metrics_emissions = [
        ("pm_mg_m3", "mg/m³"),
        ("nox_mg_m3", "mg/m³"),
        ("co2_kg_h", "kg/h"),
    ]

    results: list[GroupComparison] = []
    for col, _unit in metrics_batch:
        results.append(
            compare_groups(
                col,
                art[col].to_numpy(),
                eco[col].to_numpy(),
                n_iterations=n_iterations,
                seed=seed,
            )
        )
    for col, _unit in metrics_emissions:
        results.append(
            compare_groups(
                col,
                art_em[col].to_numpy(),
                eco_em[col].to_numpy(),
                n_iterations=n_iterations,
                seed=seed,
            )
        )
    return results


# =================================================================
# Writers
# =================================================================
def _write_parquet(df: pd.DataFrame, out: Path) -> int:
    if df.empty:
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), out, compression="zstd")
    return len(df)


def _write_duckdb(marts: dict[str, pd.DataFrame], db_path: Path) -> None:
    """Persist all marts as DuckDB tables for fast dashboard queries."""
    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    for name, df in marts.items():
        if df.empty:
            continue
        con.register("_tmp", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _tmp")
        con.unregister("_tmp")
    con.close()


# =================================================================
# Main runner
# =================================================================
def run_gold() -> dict[str, int]:
    """Build every Gold mart + statistical report. Idempotent."""
    settings = get_settings()
    silver = settings.silver_dir
    gold = settings.gold_dir

    if not (silver / "dim_kiln" / "dim_kiln.parquet").exists():
        raise RuntimeError(
            "Silver layer not found — run `ecofurnace silver` first."
        )

    if gold.exists():
        shutil.rmtree(gold)
    gold.mkdir(parents=True, exist_ok=True)

    logger.info("Silver: %s", silver)
    logger.info("Gold:   %s", gold)

    con = duckdb.connect()
    logger.info("Building marts …")
    kpi_daily = build_kpi_kiln_daily(con, silver)
    period_summary = build_kpi_period_summary(con, silver)
    compliance = build_kpi_emissions_compliance(con, silver)
    payback = build_financial_payback(con, kpi_daily, period_summary, settings.financial)
    con.close()

    logger.info("kpi_kiln_daily: %d rows", len(kpi_daily))
    logger.info("kpi_period_summary: %d rows", len(period_summary))
    logger.info("kpi_emissions_compliance: %d rows", len(compliance))
    logger.info("financial_payback: %d rows", len(payback))

    counts: dict[str, int] = {}
    counts["kpi_kiln_daily"] = _write_parquet(kpi_daily, gold / "kpi_kiln_daily.parquet")
    counts["kpi_period_summary"] = _write_parquet(
        period_summary, gold / "kpi_period_summary.parquet"
    )
    counts["kpi_emissions_compliance"] = _write_parquet(
        compliance, gold / "kpi_emissions_compliance.parquet"
    )
    counts["financial_payback"] = _write_parquet(payback, gold / "financial_payback.parquet")

    # Single-file analytics warehouse
    _write_duckdb(
        {
            "kpi_kiln_daily": kpi_daily,
            "kpi_period_summary": period_summary,
            "kpi_emissions_compliance": compliance,
            "financial_payback": payback,
        },
        gold / "marts.duckdb",
    )

    # Statistical tests
    logger.info("Running statistical tests …")
    fin = settings.financial
    results = _run_statistical_tests(
        silver, n_iterations=fin.statistical_bootstrap_iterations,
        seed=settings.simulation.seed,
    )
    payload = {
        "metadata": {
            "ci_level": 0.95,
            "bootstrap_iterations": fin.statistical_bootstrap_iterations,
            "seed": settings.simulation.seed,
        },
        "comparisons": [r.to_dict() for r in results],
    }
    with open(gold / "_statistical_tests.json", "w") as fh:
        json.dump(payload, fh, indent=2, default=str)

    # Pretty log
    logger.info(
        "Statistical tests (artisanal vs eco): %d metrics, %d bootstrap iters",
        len(results), fin.statistical_bootstrap_iterations,
    )
    for r in results:
        sig = "***" if r.p_value < 0.001 else ("**" if r.p_value < 0.01 else (
            "*" if r.p_value < 0.05 else "ns"
        ))
        logger.info(
            "  %-22s  Δ=%+9.3f (%+6.1f%%)  p=%9.2e %-3s  d=%+5.2f  CI95=[%+8.3f, %+8.3f]",
            r.metric, r.mean_diff, r.rel_change_pct, r.p_value, sig,
            r.cohens_d, r.ci_low, r.ci_high,
        )

    return counts


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


if __name__ == "__main__":
    _setup_logging()
    counts = run_gold()
    logger.info("Gold build complete:")
    for tbl, n in counts.items():
        logger.info("  %-28s %8d rows", tbl, n)
