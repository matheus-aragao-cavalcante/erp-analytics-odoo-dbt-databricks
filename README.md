# ERP Analytics — Odoo + dbt + Databricks

Follow orders, cash, and inventory from Odoo into a finance and supply cockpit built with **dbt Core 1.12**, DuckDB, and Databricks Free Edition.

[![CI](https://github.com/matheus-aragao-cavalcante/erp-analytics-odoo-dbt-databricks/actions/workflows/ci.yml/badge.svg)](https://github.com/matheus-aragao-cavalcante/erp-analytics-odoo-dbt-databricks/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![dbt Core 1.12](https://img.shields.io/badge/dbt%20Core-1.12-FF694B?logo=dbt&logoColor=white)](https://docs.getdbt.com/docs/core-versions)
[![Databricks Free Edition](https://img.shields.io/badge/Databricks-Free%20Edition-FF3621?logo=databricks&logoColor=white)](docs/databricks-free-edition.md)
[![DuckDB](https://img.shields.io/badge/DuckDB-local%20%26%20CI-FFF000?logo=duckdb&logoColor=black)](https://duckdb.org/)

![Animated project overview: source system, lakehouse pipeline, dbt lineage, tests and KPIs](docs/assets/erp-analytics-odoo-dbt-databricks-preview.gif)

[1080p MP4](presentation/erp-analytics-odoo-dbt-databricks.mp4) · [Poster PNG](presentation/erp-analytics-odoo-dbt-databricks-poster.png) · [Source of the animation](presentation/index.html): a self-contained canvas page that can export itself to MP4 in Edge or Chrome. Every number it shows comes from this repository's own build.

## Why this project

Cobaltine Wholesale sells food and cleaning supplies to 400 business customers from two warehouses.  
Its finance team needs to explain margin changes when supplier costs move faster than selling prices.  
Collections needs to know which balances were overdue at each month-end.  
The supply team needs to prioritize products at risk of running out and vendors who deliver late.  
Matheus Aragão Cavalcante rebuilt the kind of analysis he did with TOTVS and Conta Azul data in Power BI using Odoo, dbt, and Databricks.

## What it answers

| Business question | Primary dbt mart(s) and metric(s) |
| --- | --- |
| What did we earn on delivered sales using the standard cost effective at order time? | `fct_sales_order_lines`, `net_revenue`, `cogs`, `gross_margin`, `gross_margin_pct` |
| How did posted credit notes affect monthly margin? | `fct_gross_margin_monthly` |
| Who owed us money at month-end and how long had it been overdue? | `fct_ar_aging_monthly`. Use `open_receivables` from `fct_invoices` for the latest observed balances. |
| How many days is cash tied up in receivables, inventory, and payables? | `fct_working_capital_monthly` for DSO, DIO, DPO, and cash conversion cycle |
| Which SKUs account for most sales, and which may run out at each warehouse? | `dim_products` for ABC class and `fct_inventory_daily` for days of supply and stockouts |
| Which vendors deliver on time and how much of the order do they fill? | `fct_purchase_lines` and `dim_vendors` |

## Sample KPI snapshot (synthetic data)

Generated from deterministic synthetic data for the fictional distributor Cobaltine Wholesale (December 2024 through November 2026). All figures are **fictional and synthetic**; amounts are in BRL.

| Metric | Scope | Value |
| --- | --- | ---: |
| Delivered net revenue | 24 months, after line discounts | BRL 5,807,134.11 |
| Cost of goods sold | 24 months, at order-date cost | BRL 4,705,691.34 |
| Gross margin | 24 months, before posted credit notes | BRL 1,101,442.77 (19.0%) |
| Open receivables | Latest observed balances, 40.3% overdue | BRL 650,695.41 |
| Cash conversion cycle | November 2026, with high DIO from synthetic opening stock | 213.3 days |
| Inventory value | November 30, 2026 | BRL 1,358,517.67 |
| Vendor on-time delivery | Purchase lines with an observed receipt and planned date | 41.1% |

[Full sample results and regeneration command](docs/sample_results.md) · [Metric definitions and caveats](docs/metrics.md)

## Architecture

```mermaid
flowchart LR
    Odoo["Odoo Community API"] --> Extract["Python extractor on a local machine or GitHub Actions"]
    Extract --> Parquet["Local Parquet landing"]
    Synth["Deterministic synthetic generator"] --> Parquet
    Parquet --> Duck["DuckDB raw views"]
    Parquet --> Upload["Databricks Files API"]
    Upload --> Volume["Unity Catalog landing Volume"]
    Volume --> Raw["Databricks Delta raw tables"]
    Duck --> Build["Shared dbt staging, history, marts, and tests"]
    Raw --> Build
    Build --> Metrics["MetricFlow definitions and dbt docs"]
    Build --> Cockpit["Finance and Supply Cockpit exposure"]
```

[Architecture and recovery details](docs/architecture.md) · [Odoo landing contract](docs/landing_contract.md)

## Marts data model (ERD)

Relationships use source keys or calendar dates. The invoice fact uses the Odoo partner ID to cover both customers and vendors.

```mermaid
erDiagram
    dim_customers ||--o{ fct_sales_order_lines : "customer_id"
    dim_customers ||--o{ fct_ar_aging_monthly : "customer_id"
    dim_products ||--o{ fct_sales_order_lines : "product_id"
    dim_products ||--o{ fct_inventory_daily : "product_id"
    dim_products ||--o{ fct_purchase_lines : "product_id"
    dim_vendors ||--o{ fct_purchase_lines : "vendor_id"
    dim_date ||--o{ fct_sales_order_lines : "order_date"
    dim_date ||--o{ fct_inventory_daily : "inventory_date"
    dim_date |o--o{ fct_invoices : "invoice_date"
    dim_date ||--o{ fct_ar_aging_monthly : "month_end_date"
    dim_date ||--o| fct_gross_margin_monthly : "month_end_date"
    dim_date ||--o| fct_working_capital_monthly : "month_end_date"

    fct_sales_order_lines {
        bigint sale_order_line_id PK
        bigint sale_order_id
        bigint customer_id FK
        bigint product_id FK
        date order_date FK
    }
    fct_invoices {
        bigint invoice_id PK
        bigint partner_id
        date invoice_date FK
        string move_type
    }
    fct_ar_aging_monthly {
        string ar_aging_month_key PK
        date month_end_date FK
        bigint customer_id FK
    }
    fct_inventory_daily {
        string inventory_day_key PK
        bigint product_id FK
        bigint warehouse_id
        date inventory_date FK
    }
    fct_purchase_lines {
        bigint purchase_order_line_id PK
        bigint vendor_id FK
        bigint product_id FK
    }
    fct_gross_margin_monthly {
        date month_start_date PK
        date month_end_date FK
    }
    fct_working_capital_monthly {
        date month_start_date PK
        date month_end_date FK
    }
```

## Run it locally in 5 minutes

From a fresh checkout, use Python 3.12 and uv. Dependency installation and the first build may take longer on a cold cache. The synthetic run needs no Odoo or Databricks credentials. It writes three Parquet batches per table and builds a DuckDB database at `dbt/dev.duckdb`.

### PowerShell (Windows)

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
& ./.venv/Scripts/python.exe -m ingestion synth

Push-Location dbt
& ../.venv/Scripts/dbt.exe deps --profiles-dir .
& ../.venv/Scripts/dbt.exe run-operation stage_landing --profiles-dir . --target dev
& ../.venv/Scripts/dbt.exe run --empty --profiles-dir . --target dev
& ../.venv/Scripts/dbt.exe build --profiles-dir . --target dev
& ../.venv/Scripts/dbt.exe docs generate --profiles-dir . --target dev
& ../.venv/Scripts/dbt.exe docs serve --profiles-dir .
Pop-Location
```

### Bash (Linux / macOS)

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m ingestion synth

cd dbt
../.venv/bin/dbt deps --profiles-dir .
../.venv/bin/dbt run-operation stage_landing --profiles-dir . --target dev
../.venv/bin/dbt run --empty --profiles-dir . --target dev
../.venv/bin/dbt build --profiles-dir . --target dev
../.venv/bin/dbt docs generate --profiles-dir . --target dev
../.venv/bin/dbt docs serve --profiles-dir .
```

Open the URL printed by `dbt docs serve` to browse the catalog and lineage. Windows Git Bash uses `.venv/Scripts/` for executables.

> **Windows notes:** Run MetricFlow (`mf`) from PowerShell, not Git Bash. If Windows long paths are disabled (`LongPathsEnabled=0`) and the clone sits in a deeply nested folder, enable [Win32 long paths](https://learn.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation#enable-long-paths-in-windows-10-version-1607-and-later) or clone under a short path such as `C:\src\`, because a MetricFlow dependency ships a module path longer than 260 characters.

The default scenario covers December 2024 through November 2026 with seasonal demand, changing costs, partial receipts, chronic late payers, transfers, and stockouts. It includes five pairs of partners sharing fictional VAT IDs, mixed-case and padded SKU codes, archived products referenced by history, and repeated versions from overlap. If you change the seed or volume, set `LANDING_DIR` for the generator and dbt to a new directory so the existing batches stay intact. A relative `LANDING_DIR` means the same repository-root path to both the ingestion CLI and `stage_landing`.

## Run it on Databricks Free Edition

Use the existing Unity Catalog catalog and serverless SQL warehouse. Install dbt packages locally, then deploy the bundle with Declarative Automation Bundles (formerly Databricks Asset Bundles) to create the raw schema, landing Volume, and Lakeflow Job. Upload synthetic Parquet and run the job to load Delta and build the same marts. The optional manual GitHub Actions workflow extracts from a configured Odoo instance outside Databricks.

[Databricks Free Edition setup, run, and first-login checks](docs/databricks-free-edition.md)

### Extract from Odoo

The real connector targets self-hosted Odoo 20 Community (`odoo:20.0` with PostgreSQL 16 or later) with Sales, Purchase, Invoicing, Inventory, and their stock integrations. Set `ODOO_URL`, `ODOO_DB`, and `ODOO_API_KEY` for a dedicated read-only bot user. Run `.venv/bin/python -m ingestion extract --landing-dir data/live/landing` on Unix, or use `.venv/Scripts/python.exe` in PowerShell. JSON-2 supports Odoo 19 and 20. For Odoo 17 or 18, use the deprecated XML-RPC fallback by setting `ODOO_PROTOCOL=xmlrpc`, `ODOO_LOGIN`, and `ODOO_VERSION`. Odoo Online requires the Custom plan for external API access. Rotate the key on HTTP 401. [Environment settings](.env.example) · [Public demo smoke-test results](docs/live_smoke_test.md) · [Odoo plans](https://www.odoo.com/pricing-plan)

## Quality gates (CI)

- Ruff and pytest (**39 tests**) check the Python code, including pagination, retries, watermarks, schema conformance, immutable uploads, and synthetic determinism.
- The project uses dbt Core 1.12 (Apache-2.0) and was validated with the dbt v2 parser. CI treats deprecations as errors on both Core targets and keeps the v2 parser check non-blocking.
- A fresh DuckDB build exercises **29 models, 178 data tests** (including 5 singular tests), **13 unit tests**, and **3 mart contracts**. Unit tests cover AR bucket boundaries and mid-month as-of aging, invoice version windows across cancellations, settlement dates, cost validity, CCC with carried-forward inventory, credit notes in monthly margin, ABC thresholds, the first-move inventory grid with intraday cost changes, and the invoice, sales-line, and inventory incremental filters. A second DuckDB pass then rebuilds the three incremental marts incrementally. The negative inventory singular test has warning severity.
- Tests that encode synthetic-data conventions (payment terms, SKU uniqueness, product lines, header-to-line reconciliation) are errors on DuckDB and warnings on Databricks, where a live Odoo database can legitimately break them. [Severity policy](docs/landing_contract.md#data-quality-severity-on-live-odoo)
- MetricFlow validates **2 semantic models** and **8 metrics** on the DuckDB build. CI uploads the dbt docs as an artifact.
- Offline Databricks compilation and SQLGlot check compiled SQL for Databricks syntax and leaked DuckDB functions, in two passes: the full-refresh branches, then the incremental branches rendered with `--vars '{compile_incremental_branches: true}'`. The Databricks `stage_landing` macro runs as an operation rather than a compiled model, so this gate does not cover it; the first workspace run does. CI uses synthetic Parquet and local compute, and workflow actions are pinned to commit SHAs.

## Design decisions and trade-offs

- **Cost at the order timestamp.** Product history uses half-open validity intervals from landed versions. Sales before the first captured cost version use current standard cost.
- **Month-end balances from observed versions.** Odoo residuals support as-of aging from captured history. Each monthly snapshot is measured at the month end or, for the month in progress, at the latest extraction date (`snapshot_date`, `is_month_closed`). Exact payment timing and pre-capture balances require accounting reconciliation events.
- **Append-only landing.** Incremental extraction filters on `write_date` with a ten-minute overlap and pages on `id`, because Odoo returns `write_date` in whole seconds while it stores microseconds. dbt resolves repeated versions, and the incremental marts reprocess a 24-hour `updated_at` lookback so reread late commits are merged. Archived records stay in scope. Hard deletes and records leaving source filters produce no tombstones.
- **Portable transformations.** DuckDB provides fast local iteration. Databricks loads the same typed Parquet into Delta. Adapter dispatch handles SQL differences, while both targets use the same business models.

[Architecture decision records](docs/decisions.md)

## Roadmap

- Verify bundle deployment, default-storage `COPY INTO`, and incremental builds in a Free Edition workspace.
- Build the Finance & Supply Cockpit in AI/BI dashboards and export its bundle resource from the workspace.
- Evaluate payment reconciliation, currency and UoM normalization, and a calendar that rolls forward.

## Repository structure

```text
.
├── .github/workflows/   CI and manual Odoo-to-Databricks refresh
├── databricks.yml       Bundle configuration
├── resources/           Raw schema, landing Volume, and Lakeflow Job
├── ingestion/           Odoo clients, synthetic generator, landing, and watermarks
├── dbt/                 Staging, intermediate models, marts, snapshot, seeds, and tests
├── docs/                Architecture, metrics, setup, and sample results
├── scripts/             Offline SQL gates and KPI report generator
├── tests/               Python ingestion tests
├── requirements*.in     Dependency inputs
├── requirements*.txt    Universal Python 3.12 locks
└── Makefile             Linux and macOS shortcuts
```

## Disclaimer

Cobaltine Wholesale, its customers and vendors, and every bundled or generated record are fictional and synthetic. All sample figures are in BRL. Databricks Free Edition is for non-commercial use.

## Author

**Matheus Aragão Cavalcante** — Analytics Engineer

- GitHub: [github.com/matheus-aragao-cavalcante](https://github.com/matheus-aragao-cavalcante)
- LinkedIn: [linkedin.com/in/matheus2002ac](https://www.linkedin.com/in/matheus2002ac)

## Part of a 3-repo portfolio

All three repositories share one architecture. An incremental Python extractor lands typed Parquet; `stage_landing` exposes it to the same dbt Core 1.12 project on DuckDB (local and CI) or on Databricks Free Edition (Unity Catalog Volume + `COPY INTO`); Declarative Automation Bundles (formerly Databricks Asset Bundles) run it as a Lakeflow Job; and every repo ships MetricFlow metrics, unit tests, contracts, and an offline Databricks SQL gate in CI.

| # | Repository | Source system | Fictional business | Focus |
| --- | --- | --- | --- | --- |
| 1 | [product-analytics-postgres-dbt-databricks](https://github.com/matheus-aragao-cavalcante/product-analytics-postgres-dbt-databricks) | PostgreSQL (Supabase-compatible) | Trailmint, a freemium fitness app | Activation, DAU/WAU/MAU and stickiness, retention cohorts, trial-to-paid, MRR movements, churn and NRR |
| 2 | **[erp-analytics-odoo-dbt-databricks](https://github.com/matheus-aragao-cavalcante/erp-analytics-odoo-dbt-databricks)** (this repo) | Odoo Community ERP (JSON-2 API) | Cobaltine Wholesale, a wholesale distributor | Gross margin at order-date cost, AR aging, DSO/DIO/DPO and cash conversion cycle, inventory days of supply, ABC Pareto, vendor performance |
| 3 | [revenue-analytics-hubspot-dbt-databricks](https://github.com/matheus-aragao-cavalcante/revenue-analytics-hubspot-dbt-databricks) | HubSpot Free CRM (2026-09 API) | Quillfield Software, a B2B SaaS company | Lifecycle funnel, stage conversion and time-in-stage, win rate, sales cycle, point-in-time pipeline coverage vs quota, weighted forecast, sales velocity |

## License

Released under the [MIT License](LICENSE).

Third-party: `presentation/vendor/mediabunny.min.cjs` is [Mediabunny](https://github.com/Vanilagy/mediabunny) 1.66.5, vendored unmodified under the [Mozilla Public License 2.0](presentation/vendor/LICENSE-mediabunny.txt).
