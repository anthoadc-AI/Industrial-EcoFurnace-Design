-- =================================================================
-- Silver layer · star-schema queries
-- Run from project root:  duckdb < sql/02_silver_starschema.sql
-- =================================================================

-- Headline KPIs joined with kiln configuration metadata
SELECT
    k.kiln_label,
    k.setpoint_T_C,
    k.heat_recirc_fraction,
    COUNT(*)                                             AS n_batches,
    ROUND(AVG(b.fuel_per_kg_ac), 3)                      AS fuel_intensity_kg_per_kg_ac,
    ROUND(AVG(b.duration_h), 2)                          AS avg_duration_h,
    ROUND(AVG(b.mass_balance_residual) * 100, 4)         AS mass_residual_pct
FROM 'data/silver/fact_batch/**/*.parquet' b
JOIN 'data/silver/dim_kiln/*.parquet'      k USING (kiln_sk)
GROUP BY k.kiln_label, k.setpoint_T_C, k.heat_recirc_fraction
ORDER BY k.kiln_label;

-- =================================================================
-- Regulatory compliance: % of 15-min readings within permit limits
-- =================================================================
SELECT
    k.kiln_label,
    COUNT(*)                                                       AS n_readings,
    ROUND(100.0 * AVG(CAST(e.is_pm_compliant  AS INT)), 2)         AS pm_compliance_pct,
    ROUND(100.0 * AVG(CAST(e.is_nox_compliant AS INT)), 2)         AS nox_compliance_pct
FROM 'data/silver/fact_emissions_15min/**/*.parquet' e
JOIN 'data/silver/dim_kiln/*.parquet'                k USING (kiln_sk)
GROUP BY k.kiln_label
ORDER BY k.kiln_label;

-- =================================================================
-- Daily throughput trend (eco kiln)
-- =================================================================
SELECT
    d.date,
    COUNT(*)                              AS batches_run,
    ROUND(SUM(b.ac_output_kg), 1)         AS ac_produced_kg,
    ROUND(SUM(b.fuel_consumed_kg), 1)     AS fuel_kg
FROM 'data/silver/fact_batch/**/*.parquet' b
JOIN 'data/silver/dim_date/*.parquet'      d ON b.start_date_sk = d.date_sk
JOIN 'data/silver/dim_kiln/*.parquet'      k USING (kiln_sk)
WHERE k.kiln_label = 'eco_post'
  AND d.month = 12
GROUP BY d.date
ORDER BY d.date;

-- =================================================================
-- Operator scorecard — eco kiln batches
-- =================================================================
SELECT
    o.operator_id,
    COUNT(*)                                                         AS n_batches,
    SUM(CASE WHEN b.quality_grade = 'A' THEN 1 ELSE 0 END)           AS grade_a,
    SUM(CASE WHEN b.quality_grade = 'B' THEN 1 ELSE 0 END)           AS grade_b,
    SUM(CASE WHEN b.quality_grade = 'C' THEN 1 ELSE 0 END)           AS grade_c,
    ROUND(100.0 * SUM(CASE WHEN b.quality_grade = 'A' THEN 1 ELSE 0 END)
          / COUNT(*), 1)                                             AS pct_grade_a,
    ROUND(AVG(b.fuel_per_kg_ac), 3)                                  AS fuel_intensity
FROM 'data/silver/fact_batch/**/*.parquet'      b
JOIN 'data/silver/dim_kiln/*.parquet'           k USING (kiln_sk)
JOIN 'data/silver/dim_operator/*.parquet'       o USING (operator_sk)
WHERE k.kiln_label = 'eco_post'
GROUP BY o.operator_id
ORDER BY o.operator_id;

-- =================================================================
-- Mean Time Between Failures (MTBF) — maintenance event density
-- =================================================================
SELECT
    k.kiln_label,
    COUNT(*)                                                AS n_events,
    SUM(m.downtime_min)                                     AS total_downtime_min,
    ROUND(AVG(m.downtime_min), 1)                           AS avg_downtime_min,
    m.event_type,
    COUNT(*)                                                AS n_of_type
FROM 'data/silver/fact_maintenance/**/*.parquet'  m
JOIN 'data/silver/dim_kiln/*.parquet'             k USING (kiln_sk)
GROUP BY ROLLUP(k.kiln_label, m.event_type)
ORDER BY k.kiln_label NULLS FIRST, m.event_type;
