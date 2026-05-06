"""Gold pipeline — KPI marts, statistical tests, and financial model.

Public API: :func:`run_gold`, the orchestrator.
"""

from ecofurnace.pipelines.gold.runner import run_gold

__all__ = ["run_gold"]
