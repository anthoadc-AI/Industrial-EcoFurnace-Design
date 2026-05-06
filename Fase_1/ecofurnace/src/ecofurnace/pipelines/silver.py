"""Silver pipeline — Phase 2 (roadmapped).

Responsibility
--------------
Take Bronze parquet, validate it with :mod:`pandera` schemas, conform it
into a star schema (dim_kiln, dim_operator, dim_date, fact_batch,
fact_sensor_5min, fact_emissions_15min, fact_energy_hourly), and write
that to ``data/silver/`` partitioned by month + kiln_id.

Planned validations (Pandera)
-----------------------------
* Range checks: T_internal_C ∈ [0, 1500], O2_pct ∈ [0, 21], etc.
* Foreign-key checks: every batch_id in sensor_readings exists in batches.
* Monotonicity: timestamps strictly increasing within (kiln_id, batch_id).
* Mass conservation: ac_output_kg + (char_input_kg · burn_off_pct/100)
  ≈ char_input_kg ± 1 % numerical tolerance.

Planned tests (pytest + Hypothesis)
-----------------------------------
* Property-based row generators that exercise each Pandera contract.
* Round-trip silver ↔ DuckDB query equivalence.

Roadmap milestone: see :doc:`/architecture` §3.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def run_silver() -> None:
    """Stub. To be implemented in Phase 2."""
    raise NotImplementedError(
        "Silver layer is scheduled for Phase 2. "
        "See docs/architecture.md and the project README roadmap."
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_silver()
