"""KPI calculations, hypothesis tests, and financial models."""

from ecofurnace.analytics.stats import (
    GroupComparison,
    bootstrap_mean_diff_ci,
    cohens_d,
    compare_groups,
    welch_t_test,
)

__all__ = [
    "GroupComparison",
    "bootstrap_mean_diff_ci",
    "cohens_d",
    "compare_groups",
    "welch_t_test",
]
