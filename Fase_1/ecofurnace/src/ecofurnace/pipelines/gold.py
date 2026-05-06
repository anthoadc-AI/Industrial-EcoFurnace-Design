"""Gold pipeline — Phase 3 (roadmapped).

Responsibility
--------------
Aggregate Silver into business-facing KPI marts. Outputs are small,
denormalised, and tuned for Streamlit / dashboards / Excel exports.

Planned marts
-------------
``gold.kpi_kiln_daily``       one row per (kiln_id, date) with throughput,
                              fuel intensity, emissions concentrations.
``gold.kpi_period_summary``   side-by-side artisanal vs eco snapshot
                              (the headline retrofit numbers).
``gold.financial_payback``    monthly cashflow + cumulative payback curve
                              (CAPEX, fuel & maintenance savings, ROI).
``gold.dimension_kiln``       SCD-Type-1 dimension for downstream BI.

Output engine: DuckDB writing to ``data/gold/marts.duckdb`` plus a parquet
mirror so the marts are equally accessible from PySpark / pandas.

Roadmap milestone: see :doc:`/architecture` §4.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def run_gold() -> None:
    """Stub. To be implemented in Phase 3."""
    raise NotImplementedError(
        "Gold layer is scheduled for Phase 3. "
        "See docs/architecture.md and the project README roadmap."
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_gold()
