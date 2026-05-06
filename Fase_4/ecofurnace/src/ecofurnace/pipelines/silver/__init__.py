"""Silver pipeline — validate Bronze, conform to a star schema, write Parquet.

Public API
----------
:func:`run_silver` is the orchestrator and the only thing the CLI / Makefile
needs. Internals are organized as:

* :mod:`ecofurnace.pipelines.silver.schemas`      — Pandera schemas
* :mod:`ecofurnace.pipelines.silver.dimensions`   — dim builders
* :mod:`ecofurnace.pipelines.silver.facts`        — fact builders
* :mod:`ecofurnace.pipelines.silver.data_quality` — quarantine + cross-table QC
"""

from ecofurnace.pipelines.silver.runner import run_silver

__all__ = ["run_silver"]
