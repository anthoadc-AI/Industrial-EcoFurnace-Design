"""ETL pipelines for the medallion architecture.

Stage layout:

* :mod:`ecofurnace.pipelines.bronze` — synthetic raw ingest → ``data/bronze/``
* :mod:`ecofurnace.pipelines.silver` — validated, conformed star schema (Phase 2)
* :mod:`ecofurnace.pipelines.gold`   — analytics-ready KPI marts (Phase 3)
"""
