"""Tests for the Silver layer — Pandera contracts, FK integrity, quarantine.

The schemas are the data contract. If a developer tightens a range or
adds a check, these tests show whether the existing pipeline still
emits compliant rows.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pandera.pandas as pa
import pytest

from ecofurnace.pipelines.silver.data_quality import (
    check_foreign_keys,
    check_mass_conservation,
    validate_with_quarantine,
)
from ecofurnace.pipelines.silver.dimensions import (
    build_dim_date,
    build_dim_kiln,
    build_dim_operator,
)
from ecofurnace.pipelines.silver.facts import build_fact_batch
from ecofurnace.pipelines.silver.schemas import (
    ALL_SCHEMAS,
    DimDateSchema,
    DimKilnSchema,
    DimOperatorSchema,
    FactBatchSchema,
)


# =================================================================
# Dimension builders
# =================================================================
def test_dim_kiln_has_two_rows() -> None:
    df = build_dim_kiln()
    assert len(df) == 2
    assert set(df["kiln_label"]) == {"artisanal_pre", "eco_post"}
    DimKilnSchema.validate(df)


def test_dim_operator_extracted_from_batches() -> None:
    bronze = pd.DataFrame({"operator_id": ["OP-101", "OP-102", "OP-101", "OP-103"]})
    df = build_dim_operator(bronze)
    assert len(df) == 3
    assert df["operator_sk"].tolist() == [1, 2, 3]
    DimOperatorSchema.validate(df)


def test_dim_date_covers_inclusive_range_and_phase_tagging() -> None:
    df = build_dim_date(date(2019, 6, 14), date(2019, 7, 1))
    assert len(df) == 18
    # Phase boundaries:
    assert df.loc[df["date"] == "2019-06-14", "kiln_phase"].iloc[0] == "artisanal_pre"
    assert df.loc[df["date"] == "2019-06-15", "kiln_phase"].iloc[0] == "transition"
    assert df.loc[df["date"] == "2019-07-01", "kiln_phase"].iloc[0] == "eco_post"
    DimDateSchema.validate(df)


# =================================================================
# Fact builder + mass conservation
# =================================================================
def _make_fake_bronze_batch(n: int = 5) -> pd.DataFrame:
    rows = []
    base = datetime(2019, 7, 1, 8, 0)
    for i in range(n):
        char_in = 1500.0
        burn_off = 55.0
        ac_out = char_in * (1 - burn_off / 100.0)
        rows.append(
            {
                "batch_id": f"K-02-ECO-2019-07-01-{i:04d}",
                "kiln_id": "K-02-ECO",
                "kiln_label": "eco_post",
                "start_ts": base + timedelta(hours=i * 4),
                "end_ts": base + timedelta(hours=i * 4 + 3),
                "duration_h": 3.0,
                "operator_id": f"OP-10{(i % 5) + 1}",
                "char_input_kg": char_in,
                "ac_output_kg": ac_out,
                "burn_off_pct": burn_off,
                "fuel_consumed_kg": 500.0,
                "T_max_C": 880.0,
                "quality_grade": "A",
            }
        )
    return pd.DataFrame(rows)


def test_fact_batch_conserves_mass() -> None:
    bronze = _make_fake_bronze_batch()
    dim_kiln = build_dim_kiln()
    dim_op = build_dim_operator(bronze)
    fact = build_fact_batch(bronze, dim_kiln, dim_op)
    # Synthetic data: residual should be exactly 0.
    assert (fact["mass_balance_residual"].abs() < 1e-9).all()
    FactBatchSchema.validate(fact)


def test_fact_batch_flags_mass_violation() -> None:
    bronze = _make_fake_bronze_batch(n=2)
    bronze.loc[0, "ac_output_kg"] = 100.0  # blatantly wrong
    dim_kiln = build_dim_kiln()
    dim_op = build_dim_operator(bronze)
    fact = build_fact_batch(bronze, dim_kiln, dim_op)
    assert check_mass_conservation(fact, tol=0.02) >= 1


# =================================================================
# Quarantine pattern
# =================================================================
def test_quarantine_writes_failing_rows(tmp_path: Path) -> None:
    bronze = _make_fake_bronze_batch(n=4)
    # Inject one row that will fail quality_grade isin check.
    bronze.loc[2, "quality_grade"] = "Z"  # invalid
    # Recompute, then build fact_batch
    dim_kiln = build_dim_kiln()
    dim_op = build_dim_operator(bronze)
    fact = build_fact_batch(bronze, dim_kiln, dim_op)

    clean, result = validate_with_quarantine(
        fact, FactBatchSchema, "fact_batch", tmp_path
    )

    assert result.row_count == 4
    assert result.quarantined >= 1
    assert result.pass_count == result.row_count - result.quarantined
    # Quarantine directory should exist with a parquet of the failing rows.
    quarantine_files = list((tmp_path / "fact_batch").rglob("rows.parquet"))
    assert len(quarantine_files) == 1


# =================================================================
# Foreign-key integrity
# =================================================================
def test_check_foreign_keys_detects_orphans() -> None:
    fact = pd.DataFrame({"kiln_sk": [1, 2, 999]})
    dim = pd.DataFrame({"kiln_sk": [1, 2]})
    assert check_foreign_keys(fact, "kiln_sk", dim, "kiln_sk") == 1


def test_check_foreign_keys_clean() -> None:
    fact = pd.DataFrame({"kiln_sk": [1, 2, 1]})
    dim = pd.DataFrame({"kiln_sk": [1, 2]})
    assert check_foreign_keys(fact, "kiln_sk", dim, "kiln_sk") == 0


# =================================================================
# Schema registry sanity
# =================================================================
@pytest.mark.parametrize("name,schema", list(ALL_SCHEMAS.items()))
def test_every_schema_registered_has_strict_config(
    name: str, schema: type[pa.DataFrameModel]
) -> None:
    """All silver schemas must be strict (reject unexpected columns)."""
    cfg = getattr(schema, "Config", None)
    assert cfg is not None, f"{name}: missing Config class"
    assert getattr(cfg, "strict", False) is True, f"{name}: Config.strict must be True"
