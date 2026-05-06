"""EcoFurnace — physics-grounded synthetic data, medallion ETL, and analytics
for the Gambo R.L. activated-carbon kiln retrofit project.

Layers
------
- ``ecofurnace.simulation`` — physics & sensor models (Arrhenius kinetics,
  energy balance, AR(1) measurement noise).
- ``ecofurnace.pipelines``  — bronze / silver / gold ETL.
- ``ecofurnace.analytics``  — KPIs, hypothesis tests, financial models.
- ``ecofurnace.viz``        — Matplotlib & Plotly figure factories.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ecofurnace")
except PackageNotFoundError:  # pragma: no cover - fallback for editable installs
    __version__ = "0.2.0"

__all__ = ["__version__"]
