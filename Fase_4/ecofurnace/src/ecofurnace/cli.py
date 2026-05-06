"""Command-line interface for the EcoFurnace medallion pipeline.

Installed as the ``ecofurnace`` console script (see ``pyproject.toml``).
Run ``ecofurnace --help`` after ``pip install -e .``.
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from ecofurnace import __version__
from ecofurnace.config import get_settings

app = typer.Typer(
    name="ecofurnace",
    help="Industrial EcoFurnace — physics-grounded medallion pipeline.",
    add_completion=False,
    rich_markup_mode="rich",
)
console = Console()


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


@app.callback(invoke_without_command=False)
def _main(
    version: bool = typer.Option(
        False, "--version", "-V", help="Show package version and exit.", is_eager=True
    ),
) -> None:
    if version:
        console.print(f"ecofurnace [bold]{__version__}[/bold]")
        raise typer.Exit()


@app.command()
def bronze(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Generate synthetic raw data → ``data/bronze/``."""
    from ecofurnace.pipelines.bronze import run_bronze

    _setup_logging(verbose)
    counts = run_bronze()
    _render_counts("Bronze", counts)


@app.command()
def silver(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Conform & validate Bronze → Silver (Pandera + star schema + quarantine)."""
    from ecofurnace.pipelines.silver import run_silver

    _setup_logging(verbose)
    counts = run_silver()
    _render_counts("Silver", counts)


@app.command()
def gold(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Aggregate KPIs Silver → Gold (marts, statistical tests, payback model)."""
    from ecofurnace.pipelines.gold import run_gold

    _setup_logging(verbose)
    counts = run_gold()
    _render_counts("Gold", counts)


@app.command()
def all(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Run the full medallion pipeline (bronze → silver → gold)."""
    bronze(verbose=verbose)
    silver(verbose=verbose)
    gold(verbose=verbose)


@app.command()
def clean(
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation."),
) -> None:
    """Remove all generated parquet datasets under ``data/``."""
    settings = get_settings()
    targets: list[Path] = [settings.bronze_dir, settings.silver_dir, settings.gold_dir]
    if not yes:
        console.print(f"This will delete: {', '.join(str(t) for t in targets)}")
        if not typer.confirm("Proceed?"):
            raise typer.Abort()
    for t in targets:
        if t.exists():
            shutil.rmtree(t)
            t.mkdir(parents=True, exist_ok=True)
    console.print("[green]✓ Cleaned data layers.[/green]")


@app.command()
def report(
    out: Path = typer.Option(
        Path("reports/EcoFurnace_Executive_Report.docx"),
        "--out", "-o",
        help="Where to write the .docx file.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Generate the executive Word report from the Gold marts."""
    from ecofurnace.reports import generate_executive_report

    _setup_logging(verbose)
    path = generate_executive_report(out)
    console.print(f"[green]✓ Report:[/green] {path}")


@app.command()
def dashboard(
    port: int = typer.Option(8501, "--port", "-p", help="Streamlit server port."),
) -> None:
    """Launch the interactive Streamlit dashboard."""
    import subprocess
    settings = get_settings()
    app_path = settings.project_root / "dashboards" / "streamlit_app.py"
    if not app_path.exists():
        console.print(f"[red]Dashboard not found at {app_path}[/red]")
        raise typer.Exit(code=1)
    console.print(f"[cyan]Launching Streamlit on port {port}…[/cyan]")
    subprocess.run(["streamlit", "run", str(app_path), "--server.port", str(port)])


@app.command()
def info() -> None:
    """Show resolved configuration & layer locations."""
    settings = get_settings()
    table = Table(title="EcoFurnace Configuration", show_lines=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("version", __version__)
    table.add_row("project_root", str(settings.project_root))
    table.add_row("bronze_dir", str(settings.bronze_dir))
    table.add_row("silver_dir", str(settings.silver_dir))
    table.add_row("gold_dir", str(settings.gold_dir))
    table.add_row("seed", str(settings.simulation.seed))
    table.add_row(
        "artisanal window",
        f"{settings.simulation.artisanal_start} → {settings.simulation.artisanal_end}",
    )
    table.add_row(
        "eco window",
        f"{settings.simulation.eco_start} → {settings.simulation.eco_end}",
    )
    if settings.simulation.n_days is not None:
        table.add_row("n_days override", str(settings.simulation.n_days))
    console.print(table)


def _render_counts(stage: str, counts: dict[str, int]) -> None:
    table = Table(title=f"{stage} Ingest Summary")
    table.add_column("Table", style="cyan")
    table.add_column("Rows", justify="right", style="green")
    for tbl, n in counts.items():
        table.add_row(tbl, f"{n:,}")
    console.print(table)


if __name__ == "__main__":
    app()
