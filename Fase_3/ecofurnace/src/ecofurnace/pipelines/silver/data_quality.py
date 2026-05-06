"""Validation harness for the Silver layer.

Two responsibilities, kept deliberately separate:

1. **Schema validation** — every silver DataFrame is run through its
   :class:`pandera.DataFrameModel`. Failing rows are *quarantined* (written
   to a separate parquet path) instead of crashing the pipeline; the
   remainder flows on.

2. **Cross-table referential integrity** — silver fact tables must have
   every foreign key resolve into the corresponding dimension. Failures
   are reported but not auto-fixed: this is a real bronze/upstream bug
   surfaced as a number.

Both produce structured rows that go into a top-level QC report:

::

    table              row_count  pass_count  quarantined  fk_failures
    fact_batch              506         506            0            0
    fact_sensor_5min     23 025      23 025            0            0
    ...

"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pandera.pandas as pa
import pyarrow as pa_arrow
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ValidationResult:
    """Outcome of validating a single DataFrame against a Pandera schema."""

    table: str
    row_count: int
    pass_count: int
    quarantined: int
    fk_failures: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "row_count": self.row_count,
            "pass_count": self.pass_count,
            "quarantined": self.quarantined,
            "fk_failures": self.fk_failures,
        }


# =================================================================
# Pandera validation with quarantine
# =================================================================
def validate_with_quarantine(
    df: pd.DataFrame,
    schema: type[pa.DataFrameModel],
    table_name: str,
    quarantine_root: Path,
) -> tuple[pd.DataFrame, ValidationResult]:
    """Validate ``df`` against ``schema``; quarantine failing rows.

    Returns
    -------
    clean : pd.DataFrame
        Rows that passed every check. Same column set as the input.
    result : ValidationResult
        Structured counts for the QC report.
    """
    n_in = len(df)
    if n_in == 0:
        return df, ValidationResult(table=table_name, row_count=0, pass_count=0, quarantined=0)

    try:
        clean = schema.validate(df, lazy=True)
        return clean, ValidationResult(
            table=table_name, row_count=n_in, pass_count=n_in, quarantined=0
        )
    except pa.errors.SchemaErrors as exc:
        # Pull the failing row indices out of the error report.
        failure_cases = exc.failure_cases
        bad_idx: set[int] = set()
        if "index" in failure_cases.columns:
            bad_idx = {int(i) for i in failure_cases["index"].dropna().tolist()}
        # Fallback: every row whose schema_context.column has a failure
        if not bad_idx and len(failure_cases) > 0:
            logger.warning(
                "%s: %d schema failures with no row index — "
                "quarantining entire batch",
                table_name,
                len(failure_cases),
            )
            bad_idx = set(df.index)

        bad_mask = df.index.isin(bad_idx)
        bad = df.loc[bad_mask].copy()
        good = df.loc[~bad_mask].copy()

        # Persist quarantined rows for forensics.
        run_ts = datetime.now().strftime("%Y%m%dT%H%M%S")
        q_dir = quarantine_root / table_name / f"run_ts={run_ts}"
        q_dir.mkdir(parents=True, exist_ok=True)
        if len(bad) > 0:
            pq.write_table(
                pa_arrow.Table.from_pandas(bad, preserve_index=False),
                str(q_dir / "rows.parquet"),
                compression="zstd",
            )
            failure_cases.to_csv(q_dir / "failure_cases.csv", index=False)
            logger.warning(
                "%s: quarantined %d / %d rows → %s",
                table_name, len(bad), n_in, q_dir,
            )

        return good, ValidationResult(
            table=table_name,
            row_count=n_in,
            pass_count=int((~bad_mask).sum()),
            quarantined=int(bad_mask.sum()),
        )


# =================================================================
# Cross-table referential integrity
# =================================================================
def check_foreign_keys(
    fact: pd.DataFrame,
    fk_col: str,
    dim: pd.DataFrame,
    dim_pk: str,
) -> int:
    """Return the count of rows in ``fact`` whose ``fk_col`` is missing in ``dim``."""
    if fact.empty or dim.empty:
        return 0
    missing = ~fact[fk_col].isin(dim[dim_pk])
    n = int(missing.sum())
    if n > 0:
        logger.warning(
            "FK violation: %d rows in fact have %s not present in dim.%s",
            n, fk_col, dim_pk,
        )
    return n


def check_mass_conservation(fact_batch: pd.DataFrame, tol: float = 0.02) -> int:
    """Return the count of batches whose mass-balance residual exceeds ``tol``."""
    if "mass_balance_residual" not in fact_batch.columns:
        return 0
    bad = fact_batch["mass_balance_residual"].abs() > tol
    n = int(bad.sum())
    if n > 0:
        logger.warning(
            "Mass-conservation violation: %d / %d batches exceed ±%.1f%% tolerance",
            n, len(fact_batch), tol * 100,
        )
    return n


# =================================================================
# QC report
# =================================================================
def write_qc_report(results: list[ValidationResult], out_path: Path) -> pd.DataFrame:
    df = pd.DataFrame([r.to_dict() for r in results])
    df["pass_rate_pct"] = (df["pass_count"] / df["row_count"].replace(0, 1) * 100).round(2)
    df.to_csv(out_path, index=False)
    logger.info("QC report → %s", out_path)
    return df
