# Architecture decision records

## ADR 1 · Extract outside Databricks

Run the Odoo client on a local machine or GitHub Actions and upload typed Parquet through the Files API. Free Edition restricts outbound internet access. This design also keeps source credentials in the runner and lets extraction recover independently of the SQL warehouse.

## ADR 2 · Use JSON-2 for Odoo 19 and 20

Target Odoo 20 Community using bearer keys, a database header, and a versioned field map checked at startup. Keep the deprecated XML-RPC fallback behind the same interface for Odoo 17 and 18. A dedicated read-only bot limits the source data the extractor can reach.

## ADR 3 · Preserve source versions in immutable batches

Filter on `write_date` with a ten-minute overlap and page on `id` (ADR 8). Persist batch IDs and deduplicate in staging. This keeps repeated reads safe and preserves captured cost and residual changes. Hard deletes, intermediate versions between polls, and records leaving filter scope require additional capture.

## ADR 4 · Share business logic across DuckDB and Databricks

Use DuckDB for local execution and CI. Use warehouse-mode dbt on Databricks for the bundle job. Adapter dispatch handles SQL differences at the landing and macro boundaries. CI compiles and checks Databricks SQL offline. The first workspace run verifies warehouse behavior.

## ADR 5 · Calculate finance metrics at their business grain

Cost delivered order lines using the captured standard cost valid at order time. Build monthly AR aging from invoice residual versions and CCC from closing balances and monthly flows. Reconciliation events, source currencies, and unit conversions would be needed to extend these models to more varied live datasets.

## ADR 6 · Validate on dbt Core 1.12

Use the Apache-2.0 dbt Core line with universal Python 3.12 locks. Define MetricFlow entities and simple metrics on models and ratios at project level. Run the 1.12 parse on both adapters with deprecations as errors and keep the v2 parser check non-blocking. The local workflow installs dbt packages from the package lock before staging.

## ADR 7 · Deploy into an existing Unity Catalog catalog

The bundle creates a raw schema, managed landing Volume, and one Lakeflow Job, using the existing serverless warehouse. Deploy before the first upload. Run jobs manually to manage Free Edition quota. Package sync brings dependencies from the runner and the job uses a generated Databricks profile.

## ADR 8 · Filter on write_date, page on id

This refines the earlier Odoo extraction decision (D4 in the research notes), which paged on a `(write_date, id)` keyset. Odoo stores `write_date` with microseconds (the transaction timestamp), but `search_read` returns whole seconds. A `write_date > second` clause rereads rows already landed in that second, and two transactions in the same second sort by their hidden microseconds, so a later-written lower ID follows a higher one and the tuple keyset cannot advance strictly. Each page therefore uses the static domain, `write_date >=` the previous watermark minus ten minutes truncated to whole seconds, and `id > last_id`, ordered by `id asc` with offset 0. A first run uses only the static domain and the ID keyset. The watermark keeps the latest observed `write_date` with the ID of a row carrying it, and only the date drives the next window. Rows updated while a run pages past them carry a newer `write_date`, so the next run's overlap rereads them.

## ADR 9 · Downgrade synthetic conventions to warnings on live builds

Some data tests encode conventions of the synthetic generator that a live Odoo database can legitimately break, such as unique SKUs, product lines with a product, mapped payment terms, and invoice headers that equal their product lines. They stay errors on DuckDB CI and become warnings on the Databricks target. [Severity policy](landing_contract.md#data-quality-severity-on-live-odoo)
