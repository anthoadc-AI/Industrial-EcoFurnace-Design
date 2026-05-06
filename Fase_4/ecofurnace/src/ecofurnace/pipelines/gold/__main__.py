"""Allow ``python -m ecofurnace.pipelines.gold``."""

from ecofurnace.pipelines.gold.runner import _setup_logging, run_gold

if __name__ == "__main__":
    _setup_logging()
    counts = run_gold()
    print()
    for tbl, n in counts.items():
        print(f"  {tbl:<28s} {n:>8d} rows")
