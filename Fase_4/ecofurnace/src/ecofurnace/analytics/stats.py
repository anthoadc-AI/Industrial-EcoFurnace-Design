"""Statistical-inference helpers for the Gold layer.

Three-step pattern for every KPI delta we report:

1. **Point estimate** — the difference of means between artisanal and eco.
2. **Welch's t-test** — non-pooled p-value (handles unequal variances).
3. **Bootstrap CI** — percentile interval on the mean difference, more
   robust than the parametric Welch interval if samples are skewed.
4. **Cohen's *d*** — effect size, so "statistically significant" is paired
   with a magnitude.

Why all four
------------
A p-value alone tells you the test is significant; an effect size tells you
whether the size of the effect matters. A bootstrap CI tells you the
plausible range of the difference. Reporting all four gives a complete
picture of evidence and uncertainty.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass(slots=True, frozen=True)
class GroupComparison:
    """Outcome of comparing two samples on a single KPI."""

    metric: str
    n_a: int
    n_b: int
    mean_a: float
    mean_b: float
    mean_diff: float
    rel_change_pct: float
    welch_t: float
    welch_df: float
    p_value: float
    ci_low: float
    ci_high: float
    ci_level: float
    cohens_d: float
    bootstrap_iters: int

    def to_dict(self) -> dict[str, float | int | str]:
        return {
            "metric": self.metric,
            "n_a": self.n_a,
            "n_b": self.n_b,
            "mean_a": round(self.mean_a, 6),
            "mean_b": round(self.mean_b, 6),
            "mean_diff": round(self.mean_diff, 6),
            "rel_change_pct": round(self.rel_change_pct, 3),
            "welch_t": round(self.welch_t, 4),
            "welch_df": round(self.welch_df, 2),
            "p_value": float(f"{self.p_value:.3e}"),
            "ci_low": round(self.ci_low, 6),
            "ci_high": round(self.ci_high, 6),
            "ci_level": self.ci_level,
            "cohens_d": round(self.cohens_d, 4),
            "bootstrap_iters": self.bootstrap_iters,
        }


# =================================================================
# Primitives
# =================================================================
def welch_t_test(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """Welch's two-sample t-test (unequal variances).

    Returns ``(t_statistic, degrees_of_freedom, p_value)`` for a two-sided
    test of ``H₀: mean(a) == mean(b)``.
    """
    if len(a) < 2 or len(b) < 2:
        raise ValueError("Welch's test needs at least 2 samples per group.")
    res = stats.ttest_ind(a, b, equal_var=False)
    # scipy returns df via attribute on newer versions
    df = getattr(res, "df", float("nan"))
    if not np.isfinite(df):
        # Fallback: Welch–Satterthwaite formula
        v1, v2 = np.var(a, ddof=1), np.var(b, ddof=1)
        n1, n2 = len(a), len(b)
        df = (v1 / n1 + v2 / n2) ** 2 / (
            (v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)
        )
    return float(res.statistic), float(df), float(res.pvalue)


def bootstrap_mean_diff_ci(
    a: np.ndarray,
    b: np.ndarray,
    *,
    n_iterations: int = 5_000,
    ci_level: float = 0.95,
    seed: int = 20190718,
) -> tuple[float, float]:
    """Percentile-bootstrap CI for ``mean(b) - mean(a)``.

    Resampling is done independently per group with replacement. ``ci_level``
    of 0.95 returns the 2.5 / 97.5 percentile bounds.
    """
    rng = np.random.default_rng(seed)
    n_a = len(a)
    n_b = len(b)
    diffs = np.empty(n_iterations)
    # Vectorised resampling — one big multinomial per group is faster
    # than a Python loop, and uses the rng deterministically.
    idx_a = rng.integers(0, n_a, size=(n_iterations, n_a))
    idx_b = rng.integers(0, n_b, size=(n_iterations, n_b))
    means_a = a[idx_a].mean(axis=1)
    means_b = b[idx_b].mean(axis=1)
    diffs = means_b - means_a
    alpha = (1.0 - ci_level) / 2.0
    return float(np.quantile(diffs, alpha)), float(np.quantile(diffs, 1.0 - alpha))


def cohens_d(a: np.ndarray, b: np.ndarray) -> float:
    """Standardised mean difference using pooled SD (independent samples)."""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return float("nan")
    s1, s2 = np.std(a, ddof=1), np.std(b, ddof=1)
    pooled = np.sqrt(((n1 - 1) * s1**2 + (n2 - 1) * s2**2) / (n1 + n2 - 2))
    if pooled == 0.0:
        return float("nan")
    return float((np.mean(b) - np.mean(a)) / pooled)


# =================================================================
# Convenience: full comparison in one call
# =================================================================
def compare_groups(
    metric: str,
    a: np.ndarray,
    b: np.ndarray,
    *,
    n_iterations: int = 5_000,
    ci_level: float = 0.95,
    seed: int = 20190718,
) -> GroupComparison:
    """Run point estimate + Welch + bootstrap + Cohen's d in one shot."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]

    mean_a = float(np.mean(a))
    mean_b = float(np.mean(b))
    mean_diff = mean_b - mean_a
    rel_change = (mean_diff / mean_a * 100.0) if mean_a != 0 else float("nan")

    t, df, p = welch_t_test(a, b)
    lo, hi = bootstrap_mean_diff_ci(
        a, b, n_iterations=n_iterations, ci_level=ci_level, seed=seed
    )
    d = cohens_d(a, b)

    return GroupComparison(
        metric=metric,
        n_a=int(len(a)),
        n_b=int(len(b)),
        mean_a=mean_a,
        mean_b=mean_b,
        mean_diff=mean_diff,
        rel_change_pct=rel_change,
        welch_t=t,
        welch_df=df,
        p_value=p,
        ci_low=lo,
        ci_high=hi,
        ci_level=ci_level,
        cohens_d=d,
        bootstrap_iters=n_iterations,
    )
