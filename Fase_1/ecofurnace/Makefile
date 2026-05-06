# EcoFurnace — Make targets
# ---------------------------------------------------------------
# All pipeline stages are idempotent: re-running a target rebuilds
# its layer from the previous one. Layers are materialized as
# Parquet datasets under data/{bronze,silver,gold}/.
# ---------------------------------------------------------------

PYTHON ?= python
PIP    ?= pip
PKG     = ecofurnace
SRC     = src/$(PKG)

.DEFAULT_GOAL := help
.PHONY: help install install-dev clean lint format typecheck test \
        bronze silver gold all data-clean docs serve-dashboard

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | sort \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# --- Environment --------------------------------------------------
install: ## Install runtime dependencies
	$(PIP) install -e .

install-dev: ## Install dev + notebook + dashboard extras
	$(PIP) install -e ".[dev,notebooks,dashboard]"
	pre-commit install

# --- Quality gates ------------------------------------------------
lint: ## Run ruff
	ruff check $(SRC) tests

format: ## Run black + ruff --fix
	black $(SRC) tests
	ruff check --fix $(SRC) tests

typecheck: ## Run mypy
	mypy $(SRC)

test: ## Run pytest with coverage
	pytest

# --- Pipelines ----------------------------------------------------
bronze: ## Generate raw synthetic data → data/bronze/
	$(PYTHON) -m $(PKG).pipelines.bronze

silver: bronze ## Conform & validate → data/silver/
	$(PYTHON) -m $(PKG).pipelines.silver

gold: silver ## Aggregate KPIs → data/gold/
	$(PYTHON) -m $(PKG).pipelines.gold

all: bronze silver gold ## Run the full medallion pipeline

data-clean: ## Remove all generated parquet
	rm -rf data/bronze/* data/silver/* data/gold/*

# --- Docs & dashboards --------------------------------------------
serve-dashboard: ## Launch the Streamlit dashboard
	streamlit run dashboards/streamlit_app.py

clean: data-clean ## Remove caches and build artifacts
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov build dist *.egg-info
