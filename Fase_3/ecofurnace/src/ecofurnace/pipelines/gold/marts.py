"""Gold-layer KPI marts.

Each builder is a thin wrapper around a DuckDB ``SELECT`` against the
Silver tables. Marts are small (≤ 1 k rows), denormalised, and tuned
for dashboards and Excel exports.

Marts produced
--------------
``kpi_kiln_daily``         per-day rollup of throughput, fuel, emissions, downtime
``kpi_period_summary``     side-by-side artisanal vs eco snapshot (the headline)
``kpi_emissions_compliance`` daily compliance rates per kiln
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

# DuckDB doesn't read POSIX glob ** directly across all versions; we pre-format
# the path for each mart query.


def _silver_glob(silver_dir: Path, table: str) -> str:
    return str(silver_dir / table / "**" / "*.parquet")


def _silver_flat(silver_dir: Path, table: str) -> str:
    return str(silver_dir / table / f"{table}.parquet")


# =================================================================
# Marts
# =================================================================
def build_kpi_kiln_daily(con: duckdb.DuckDBPyConnection, silver_dir: Path) -> pd.DataFrame:
    """One row per ``(kiln_id, date)``.

    Combines batch-level facts with daily-aggregated emissions and
    maintenance, joined to ``dim_kiln`` for the human-readable label.
    """
    fb = _silver_glob(silver_dir, "fact_batch")
    fe = _silver_glob(silver_dir, "fact_emissions_15min")
    fm = _silver_glob(silver_dir, "fact_maintenance")
    dk = _silver_flat(silver_dir, "dim_kiln")

    sql = f"""
    WITH batch_daily AS (
        SELECT
            b.kiln_sk,
            DATE_TRUNC('day', b.start_ts)        AS date,
            COUNT(*)                             AS batches_run,
            SUM(b.ac_output_kg)                  AS ac_produced_kg,
            SUM(b.fuel_consumed_kg)              AS fuel_consumed_kg,
            AVG(b.burn_off_pct)                  AS avg_burn_off_pct,
            AVG(b.T_max_C)                       AS avg_T_max_C,
            AVG(b.duration_h)                    AS avg_duration_h,
            SUM(CASE WHEN b.quality_grade = 'A' THEN 1 ELSE 0 END) AS grade_a_batches
        FROM '{fb}' b
        GROUP BY b.kiln_sk, DATE_TRUNC('day', b.start_ts)
    ),
    emissions_daily AS (
        SELECT
            e.kiln_sk,
            DATE_TRUNC('day', e.ts)                            AS date,
            AVG(e.pm_mg_m3)                                    AS avg_pm_mg_m3,
            AVG(e.nox_mg_m3)                                   AS avg_nox_mg_m3,
            AVG(e.co2_kg_h)                                    AS avg_co2_kg_h,
            AVG(CAST(e.is_pm_compliant  AS DOUBLE))            AS pm_compliance_rate,
            AVG(CAST(e.is_nox_compliant AS DOUBLE))            AS nox_compliance_rate
        FROM '{fe}' e
        GROUP BY e.kiln_sk, DATE_TRUNC('day', e.ts)
    ),
    maintenance_daily AS (
        SELECT
            m.kiln_sk,
            DATE_TRUNC('day', m.ts)              AS date,
            COUNT(*)                             AS maintenance_events,
            SUM(m.downtime_min)                  AS downtime_min
        FROM '{fm}' m
        GROUP BY m.kiln_sk, DATE_TRUNC('day', m.ts)
    )
    SELECT
        k.kiln_id,
        k.kiln_label,
        bd.date::DATE                                                AS date,
        bd.batches_run,
        ROUND(bd.ac_produced_kg, 2)                                  AS ac_produced_kg,
        ROUND(bd.fuel_consumed_kg, 2)                                AS fuel_consumed_kg,
        ROUND(bd.fuel_consumed_kg / bd.ac_produced_kg, 4)            AS fuel_per_kg_ac,
        ROUND(bd.ac_produced_kg / NULLIF(bd.avg_duration_h * bd.batches_run, 0), 2) AS throughput_kg_h,
        ROUND(bd.avg_burn_off_pct, 2)                                AS avg_burn_off_pct,
        ROUND(bd.avg_T_max_C, 1)                                     AS avg_T_max_C,
        bd.grade_a_batches,
        ROUND(ed.avg_pm_mg_m3, 1)                                    AS avg_pm_mg_m3,
        ROUND(ed.avg_nox_mg_m3, 1)                                   AS avg_nox_mg_m3,
        ROUND(ed.avg_co2_kg_h, 1)                                    AS avg_co2_kg_h,
        ROUND(ed.pm_compliance_rate, 4)                              AS pm_compliance_rate,
        ROUND(ed.nox_compliance_rate, 4)                             AS nox_compliance_rate,
        COALESCE(md.maintenance_events, 0)                           AS maintenance_events,
        COALESCE(md.downtime_min, 0.0)                               AS downtime_min
    FROM batch_daily bd
    JOIN '{dk}' k                ON bd.kiln_sk = k.kiln_sk
    LEFT JOIN emissions_daily ed  ON bd.kiln_sk = ed.kiln_sk AND bd.date = ed.date
    LEFT JOIN maintenance_daily md ON bd.kiln_sk = md.kiln_sk AND bd.date = md.date
    ORDER BY bd.date, k.kiln_id
    """
    return con.sql(sql).to_df()


def build_kpi_period_summary(con: duckdb.DuckDBPyConnection, silver_dir: Path) -> pd.DataFrame:
    """One row per kiln_label — the headline retrofit numbers."""
    fb = _silver_glob(silver_dir, "fact_batch")
    fe = _silver_glob(silver_dir, "fact_emissions_15min")
    fm = _silver_glob(silver_dir, "fact_maintenance")
    dk = _silver_flat(silver_dir, "dim_kiln")

    sql = f"""
    WITH batch_agg AS (
        SELECT
            b.kiln_sk,
            COUNT(*)                       AS n_batches,
            MIN(b.start_ts)                AS period_start,
            MAX(b.end_ts)                  AS period_end,
            SUM(b.ac_output_kg)            AS total_ac_kg,
            SUM(b.fuel_consumed_kg)        AS total_fuel_kg,
            AVG(b.fuel_per_kg_ac)          AS avg_fuel_intensity,
            STDDEV(b.fuel_per_kg_ac)       AS std_fuel_intensity,
            AVG(b.duration_h)              AS avg_duration_h,
            AVG(b.ac_output_kg / b.duration_h) AS avg_throughput_kg_h
        FROM '{fb}' b
        GROUP BY b.kiln_sk
    ),
    emissions_agg AS (
        SELECT
            e.kiln_sk,
            AVG(e.pm_mg_m3)                AS avg_pm_mg_m3,
            AVG(e.nox_mg_m3)               AS avg_nox_mg_m3,
            AVG(e.co2_kg_h)                AS avg_co2_kg_h,
            AVG(CAST(e.is_pm_compliant  AS DOUBLE)) AS pm_compliance_pct,
            AVG(CAST(e.is_nox_compliant AS DOUBLE)) AS nox_compliance_pct
        FROM '{fe}' e
        GROUP BY e.kiln_sk
    ),
    maint_agg AS (
        SELECT m.kiln_sk, COUNT(*) AS n_events, SUM(m.downtime_min) AS total_downtime_min
        FROM '{fm}' m GROUP BY m.kiln_sk
    )
    SELECT
        k.kiln_label,
        k.kiln_id,
        ba.period_start::DATE          AS period_start,
        ba.period_end::DATE            AS period_end,
        ba.n_batches,
        ROUND(ba.total_ac_kg, 1)       AS total_ac_kg,
        ROUND(ba.total_fuel_kg, 1)     AS total_fuel_kg,
        ROUND(ba.avg_throughput_kg_h, 2) AS avg_throughput_kg_h,
        ROUND(ba.avg_fuel_intensity, 4) AS avg_fuel_intensity,
        ROUND(ba.std_fuel_intensity, 4) AS std_fuel_intensity,
        ROUND(ea.avg_pm_mg_m3, 1)      AS avg_pm_mg_m3,
        ROUND(ea.avg_nox_mg_m3, 1)     AS avg_nox_mg_m3,
        ROUND(ea.avg_co2_kg_h, 1)      AS avg_co2_kg_h,
        ROUND(100 * ea.pm_compliance_pct, 2)  AS pm_compliance_pct,
        ROUND(100 * ea.nox_compliance_pct, 2) AS nox_compliance_pct,
        COALESCE(ma.n_events, 0)       AS maintenance_events,
        ROUND(COALESCE(ma.total_downtime_min, 0.0), 1) AS total_downtime_min
    FROM batch_agg ba
    JOIN '{dk}' k        ON ba.kiln_sk = k.kiln_sk
    LEFT JOIN emissions_agg ea ON ba.kiln_sk = ea.kiln_sk
    LEFT JOIN maint_agg ma     ON ba.kiln_sk = ma.kiln_sk
    ORDER BY k.kiln_label
    """
    return con.sql(sql).to_df()


def build_kpi_emissions_compliance(
    con: duckdb.DuckDBPyConnection, silver_dir: Path
) -> pd.DataFrame:
    """Daily compliance rates per kiln — for the regulatory trend chart."""
    fe = _silver_glob(silver_dir, "fact_emissions_15min")
    dk = _silver_flat(silver_dir, "dim_kiln")
    sql = f"""
    SELECT
        k.kiln_id,
        k.kiln_label,
        DATE_TRUNC('day', e.ts)::DATE                      AS date,
        COUNT(*)                                           AS n_readings,
        ROUND(100 * AVG(CAST(e.is_pm_compliant  AS DOUBLE)), 2) AS pm_compliance_pct,
        ROUND(100 * AVG(CAST(e.is_nox_compliant AS DOUBLE)), 2) AS nox_compliance_pct,
        ROUND(AVG(e.pm_mg_m3), 1)                          AS avg_pm_mg_m3,
        ROUND(AVG(e.nox_mg_m3), 1)                         AS avg_nox_mg_m3
    FROM '{fe}' e
    JOIN '{dk}' k ON e.kiln_sk = k.kiln_sk
    GROUP BY k.kiln_id, k.kiln_label, DATE_TRUNC('day', e.ts)
    ORDER BY date, k.kiln_id
    """
    return con.sql(sql).to_df()
