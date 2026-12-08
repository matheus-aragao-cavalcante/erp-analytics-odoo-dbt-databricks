.DEFAULT_GOAL := test

PYTHON := .venv/bin/python
DBT := .venv/bin/dbt
DBT_IN_PROJECT := cd dbt && DBT_PROFILES_DIR=. ../$(DBT)
DEPRECATIONS := --no-partial-parse --show-all-deprecations --warn-error-options '{"error": ["Deprecations"]}'
TARGET ?= dev

.PHONY: setup synth extract upload deps stage build test ci docs clean

setup:
	uv venv .venv --python 3.12
	uv pip install --python $(PYTHON) -r requirements.txt -r requirements-dev.txt
	$(MAKE) deps

synth:
	$(PYTHON) -m ingestion synth

extract:
	$(PYTHON) -m ingestion extract

upload:
	$(PYTHON) -m ingestion upload

deps:
	$(DBT_IN_PROJECT) deps

stage:
	$(DBT_IN_PROJECT) run-operation stage_landing --target $(TARGET)

build:
	$(DBT_IN_PROJECT) build --target $(TARGET)

test:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m pytest -q

ci: export DBT_SEND_ANONYMOUS_USAGE_STATS := false
ci:
	$(MAKE) test
	$(MAKE) synth
	$(MAKE) deps
	$(DBT_IN_PROJECT) parse --target databricks $(DEPRECATIONS)
	$(DBT_IN_PROJECT) parse --target ci $(DEPRECATIONS)
	$(MAKE) stage TARGET=ci
	$(DBT_IN_PROJECT) run --empty --target ci
	$(MAKE) build TARGET=ci
	# Second pass over the existing tables exercises the incremental SQL.
	$(DBT_IN_PROJECT) build --target ci --select fct_sales_order_lines fct_invoices fct_inventory_daily --exclude-resource-type unit_test
	cd dbt && DBT_PROFILES_DIR=. DBT_TARGET=ci ../.venv/bin/mf validate-configs
	$(MAKE) docs TARGET=ci
	# The bundled v2 parser is a non-blocking compatibility check.
	-$(DBT_IN_PROJECT) parse --target ci --target-path target/v2-parser --use-v2-parser
	$(PYTHON) scripts/dbx_offline_compile.py --target-path target/databricks
	$(PYTHON) scripts/check_databricks_sql.py dbt/target/databricks/compiled
	# The offline compile skips introspection, so is_incremental() is false; render the incremental branches too.
	$(PYTHON) scripts/dbx_offline_compile.py --target-path target/databricks_incremental --vars '{compile_incremental_branches: true}'
	$(PYTHON) scripts/check_databricks_sql.py dbt/target/databricks_incremental/compiled

docs:
	$(DBT_IN_PROJECT) docs generate --target $(TARGET)

clean:
	rm -rf data/ dbt/target dbt/logs dbt/dev.duckdb* dbt/ci.duckdb* .pytest_cache .ruff_cache
