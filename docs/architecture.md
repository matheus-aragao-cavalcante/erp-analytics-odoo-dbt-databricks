# Architecture

The `erp_analytics` dbt project builds sales, finance, and supply marts from ten Odoo landing tables. CI generates the same typed Parquet contract that the Odoo connector writes. DuckDB reads the files directly. Databricks SQL loads a copy into Delta before running the shared transformations.

```mermaid
flowchart TD
    Odoo["Odoo Community 20 JSON-2 API"] --> Extract["Python extractor outside Databricks"]
    Extract --> Local["Immutable Parquet batches"]
    Synth["Synthetic generator for contributors and CI"] --> Local
    Local --> Duck["DuckDB main_raw views"]
    Local --> Files["Databricks Files API"]
    Files --> Volume["Unity Catalog managed landing Volume"]
    Volume --> Delta["Databricks raw Delta tables via COPY INTO"]
    Duck --> Staging["Typed and versioned staging views"]
    Delta --> Staging
    Staging --> History["Product costs, invoice residuals, settlement, and stock movements"]
    Staging --> Snapshot["Product price snapshot"]
    History --> Marts["Finance, sales, and supply marts"]
    Marts --> Metrics["MetricFlow and dbt docs"]
    Marts --> BI["Finance and Supply Cockpit exposure"]
```

## Extract and land

- Odoo 20 Community is the primary target. The connector uses JSON-2 with a bearer key and the `X-Odoo-Database` header. A startup `fields_get` check catches field-map mismatches. The same interface supports the deprecated XML-RPC fallback for Odoo 17 and 18. The field map normalizes version-specific names for Odoo 17 through 20.
- Each table pages on `id` (`order "id asc"`, `["id", ">", last_id]`, offset 0) in batches of up to 500 rows. An incremental run also filters `write_date >=` the previous maximum minus ten minutes, truncated to whole seconds, so the next run rereads late updates. Odoo stores `write_date` with microseconds but returns whole seconds, so a `(write_date, id)` keyset cannot advance strictly. The watermark is the latest `write_date` observed. Retries back off on transient failures. Each API call runs in its own transaction, so related tables can reflect different points in time.
- Local Parquet batches are immutable and carry `_extracted_at` and `_batch_id`. IDs keep their source values, money is decimal, timestamps are microsecond UTC without timezone metadata, and many2one relationships become ID/name pairs. [Landing contract](landing_contract.md)
- Keep synthetic and live data in separate landing roots and use a separate Databricks schema for each stream. The default raw namespace is `workspace.erp_analytics_raw`. The Volume path is `/Volumes/workspace/erp_analytics_raw/landing/odoo/<table>/<batch_id>.parquet`.

## Stage and model

| Layer | DuckDB | Databricks |
| --- | --- | --- |
| Raw | `main_raw` views over versioned Parquet | `erp_analytics_raw` Delta tables populated by `COPY INTO` |
| Staging | `main_staging` | `erp_analytics_staging` |
| Intermediate | `main_intermediate` | `erp_analytics_intermediate` |
| Marts | `main_marts` | `erp_analytics_marts` |
| Snapshot and seed | `main_snapshots`, `main_seeds` | `erp_analytics_snapshots`, `erp_analytics_seeds` |

Staging casts columns and deduplicates repeated versions by source update time and extraction order. It keeps product and invoice versions for point-in-time analysis. Customer records sharing a normalized VAT are flagged and retain their source IDs. Archived products keep their historical joins.

The product snapshot tracks observed changes in standard cost and list price across dbt runs. Order-date costing uses landed product versions, which also carry the synthetic history across the initial build. Invoice versions provide month-end residual balances. Signed stock moves generate a daily balance by SKU and warehouse.

Incremental invoice, sales-line, and inventory marts use their declared unique keys with Delta `merge` or DuckDB `delete+insert`. Invoices and sales lines reprocess rows updated within `incremental_lookback_hours` (default 24) of the current maximum `updated_at`, which must exceed the extractor's ten-minute overlap so reread late commits are merged. Inventory rewrites `inventory_lookback_days` (default seven) before its latest date. Both are project variables in `dbt_project.yml`. Older corrections and retroactive cost changes can require a targeted full refresh and a rebuild of downstream marts. The [metric catalog](metrics.md) describes the accounting assumptions.

## Orchestration and recovery

The manual workflow installs locked dependencies and dbt packages, deploys the Declarative Automation Bundle (formerly Databricks Asset Bundles), extracts from Odoo, uploads Parquet, and runs one Lakeflow Job against the SQL warehouse. The job loads the raw tables, then builds dbt models, seeds, snapshots, and data tests. The bundle syncs dbt packages from the runner and uses the warehouse-mode generated profile. [Workflow](../.github/workflows/pipeline.yml)

With a persistent local landing directory, keep watermarks with the Parquet files. Watermarks advance after a successful local table write. After an interrupted upload, reuse the landed files and batch IDs. The uploader checks an existing file for identical bytes and `COPY INTO` skips already loaded file paths. A fresh GitHub-hosted runner starts without local watermarks and reads the current source extract each time. The Volume retains batches from completed uploads, and dbt deduplicates repeated source versions.

The Finance & Supply Cockpit dbt exposure records the dependencies for a future AI/BI dashboard. Power BI can also query marts over Databricks SQL. MetricFlow exposes the defined measures through a daily time spine. dbt docs shows lineage, descriptions, and tests.

## Validation

CI runs locally on a GitHub-hosted runner with actions pinned to commit SHAs. It parses both dbt targets with deprecations as errors, executes the build on DuckDB, rebuilds the three incremental marts in a second pass so their incremental SQL executes, validates the semantic layer, and emits dbt docs. Offline Databricks compilation exercises rendered SQL with a stubbed connection, twice: once as compiled without introspection (full-refresh branches) and once with `compile_incremental_branches: true`, a CI-only variable read by the project's `is_incremental()` override. SQLGlot checks the resulting syntax and rejects known DuckDB-only functions. The Databricks `stage_landing` operation is not compiled by this gate. Execution of Delta loads, merge materializations, contracts, and snapshots on the Databricks warehouse belongs to the [first workspace run](databricks-free-edition.md#first-run-checks).
