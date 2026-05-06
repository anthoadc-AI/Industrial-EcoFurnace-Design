-- =================================================================
-- Headline KPI comparison: artisanal vs eco
-- Run from project root with:  duckdb < sql/01_kpi_summary.sql
-- =================================================================

SELECT
    kiln_label                                      AS phase,
    COUNT(*)                                        AS n_batches,
    ROUND(AVG(duration_h), 2)                       AS avg_duration_h,
    ROUND(AVG(ac_output_kg), 1)                     AS avg_ac_output_kg,
    ROUND(AVG(ac_output_kg) / AVG(duration_h), 1)   AS throughput_kg_h,
    ROUND(AVG(fuel_consumed_kg), 1)                 AS avg_fuel_kg_batch,
    ROUND(AVG(fuel_consumed_kg) / AVG(ac_output_kg), 3) AS fuel_per_kg_ac,
    ROUND(AVG(burn_off_pct), 2)                     AS avg_burn_off_pct
FROM 'data/bronze/batches/**/*.parquet'
GROUP BY kiln_label
ORDER BY kiln_label;

-- =================================================================
-- Distribution of batch quality grades
-- =================================================================
SELECT
    kiln_label,
    quality_grade,
    COUNT(*)                AS n,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY kiln_label), 1) AS pct
FROM 'data/bronze/batches/**/*.parquet'
GROUP BY kiln_label, quality_grade
ORDER BY kiln_label, quality_grade;

-- =================================================================
-- Daily emissions trend (eco kiln, last week of operation)
-- =================================================================
SELECT
    DATE_TRUNC('day', ts)        AS day,
    kiln_id,
    ROUND(AVG(pm_mg_m3), 1)      AS pm_mg_m3,
    ROUND(AVG(nox_mg_m3), 1)     AS nox_mg_m3,
    ROUND(AVG(co2_kg_h), 1)      AS co2_kg_h
FROM 'data/bronze/emissions/**/*.parquet'
WHERE kiln_id = 'K-02-ECO'
  AND ts >= '2019-12-22'
GROUP BY 1, 2
ORDER BY 1;

-- =================================================================
-- Batches that failed grade A within the burn-off window
-- (candidates for operator coaching analysis)
-- =================================================================
SELECT
    operator_id,
    quality_grade,
    COUNT(*)              AS n,
    ROUND(AVG(burn_off_pct), 2) AS avg_burn_off
FROM 'data/bronze/batches/**/*.parquet'
WHERE kiln_label = 'eco_post'
GROUP BY operator_id, quality_grade
ORDER BY operator_id, quality_grade;
