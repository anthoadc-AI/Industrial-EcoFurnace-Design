-- =================================================================
-- Gold layer · KPI marts
-- Run from project root:  duckdb data/gold/marts.duckdb < sql/03_gold_marts.sql
-- =================================================================

-- Headline retrofit numbers (the ones that go in a slide)
SELECT
    kiln_label,
    period_start,
    period_end,
    n_batches,
    avg_throughput_kg_h,
    avg_fuel_intensity         AS fuel_per_kg_ac,
    pm_compliance_pct,
    nox_compliance_pct
FROM kpi_period_summary
ORDER BY kiln_label;

-- =================================================================
-- Best & worst eco days by fuel intensity
-- =================================================================
SELECT
    date,
    batches_run,
    ROUND(ac_produced_kg, 0)      AS ac_kg,
    ROUND(fuel_per_kg_ac, 3)      AS fuel_intensity
FROM kpi_kiln_daily
WHERE kiln_label = 'eco_post'
ORDER BY fuel_per_kg_ac
LIMIT 5;

-- =================================================================
-- Compliance trend — last 30 days of artisanal vs first 30 of eco
-- =================================================================
WITH labelled AS (
    SELECT *,
           CASE WHEN kiln_label = 'artisanal_pre' THEN 'pre'
                ELSE 'post' END AS phase
    FROM kpi_emissions_compliance
)
SELECT
    phase,
    ROUND(AVG(pm_compliance_pct),  2) AS avg_pm_compliance_pct,
    ROUND(AVG(nox_compliance_pct), 2) AS avg_nox_compliance_pct
FROM labelled
GROUP BY phase
ORDER BY phase;

-- =================================================================
-- Payback projection: cumulative savings vs CAPEX
-- =================================================================
SELECT
    month_start,
    months_since_start,
    ROUND(monthly_savings_USD, 0)     AS save_mo_USD,
    ROUND(cumulative_savings_USD, 0)  AS cum_save_USD,
    ROUND(net_position_USD, 0)        AS net_USD,
    is_payback_month,
    is_projected
FROM financial_payback
ORDER BY months_since_start;

-- =================================================================
-- Custom rollup: monthly KPI summary, eco kiln only
-- =================================================================
SELECT
    DATE_TRUNC('month', date)::DATE        AS month,
    SUM(batches_run)                       AS batches,
    ROUND(SUM(ac_produced_kg), 0)          AS ac_kg,
    ROUND(SUM(fuel_consumed_kg), 0)        AS fuel_kg,
    ROUND(SUM(fuel_consumed_kg) / SUM(ac_produced_kg), 3) AS fuel_intensity,
    ROUND(AVG(pm_compliance_rate)  * 100, 1) AS pm_compl_pct,
    ROUND(AVG(nox_compliance_rate) * 100, 1) AS nox_compl_pct
FROM kpi_kiln_daily
WHERE kiln_label = 'eco_post'
GROUP BY DATE_TRUNC('month', date)
ORDER BY month;
