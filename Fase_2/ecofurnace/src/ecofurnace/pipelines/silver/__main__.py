"""Allow ``python -m ecofurnace.pipelines.silver``."""

from ecofurnace.pipelines.silver.runner import _setup_logging, run_silver

if __name__ == "__main__":
    _setup_logging()
    counts = run_silver()
    print()
    for tbl, n in counts.items():
        print(f"  {tbl:<22s} {n:>8d} rows")
