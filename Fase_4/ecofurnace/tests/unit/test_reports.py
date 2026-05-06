"""Tests for the executive Word-report generator.

The generator's contract: given a populated ``data/gold/`` it writes a
non-empty ``.docx`` with the expected sections and embedded figures.
We exercise it via the docx ZIP structure (always-true regardless of
the rendering engine that opens the file).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import duckdb
import pytest
from docx import Document

from ecofurnace.reports.executive_report import generate_executive_report


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def gold_marts_present() -> Path:
    """Skip these tests if the Gold layer hasn't been built yet.

    They run end-to-end against the real pipeline output rather than
    a fixture, because the report generator only does anything useful
    when it has real marts.
    """
    from ecofurnace.config import get_settings

    settings = get_settings()
    db = settings.gold_dir / "marts.duckdb"
    if not db.exists():
        pytest.skip("Gold layer not built — run `ecofurnace gold` first")
    return settings.gold_dir


# ----------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------
def test_report_is_a_valid_docx(tmp_path: Path, gold_marts_present: Path) -> None:
    out = tmp_path / "report.docx"
    generate_executive_report(out)

    assert out.exists()
    # docx files are ZIP archives — verify structure.
    assert zipfile.is_zipfile(out)
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    # Required parts of any docx
    assert "word/document.xml" in names
    assert "[Content_Types].xml" in names
    # Should contain at least one image (we embed PNGs)
    assert any(n.startswith("word/media/") for n in names)


def test_report_contains_section_headings(tmp_path: Path, gold_marts_present: Path) -> None:
    out = tmp_path / "report.docx"
    generate_executive_report(out)
    doc = Document(str(out))
    paragraphs = [p.text for p in doc.paragraphs]
    text_blob = "\n".join(paragraphs)

    for heading in [
        "Industrial EcoFurnace",
        "Executive summary",
        "Methodology",
        "Operational results",
        "Regulatory compliance",
        "Financial model",
        "Recommendations",
    ]:
        assert heading in text_blob, f"Missing section: {heading}"


def test_report_includes_kpi_numbers(tmp_path: Path, gold_marts_present: Path) -> None:
    out = tmp_path / "report.docx"
    generate_executive_report(out)
    doc = Document(str(out))
    # Pull text from paragraphs and tables
    blob = []
    for p in doc.paragraphs:
        blob.append(p.text)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                blob.append(cell.text)
    text = "\n".join(blob)

    # Sanity checks: headline numbers from the dataset
    assert "Throughput" in text
    assert "Fuel intensity" in text
    assert "kg/kg AC" in text or "kg / kg AC" in text


def test_report_failsafe_when_gold_missing(tmp_path: Path, monkeypatch) -> None:
    """If marts.duckdb is missing, the generator should raise clearly."""
    fake_gold = tmp_path / "nonexistent"

    class _DummySettings:
        gold_dir = fake_gold
        project_root = tmp_path

    # Patch in the module that actually calls get_settings()
    monkeypatch.setattr(
        "ecofurnace.reports.executive_report.get_settings",
        lambda: _DummySettings(),
    )

    out = tmp_path / "should_not_exist.docx"
    with pytest.raises(FileNotFoundError):
        generate_executive_report(out)
