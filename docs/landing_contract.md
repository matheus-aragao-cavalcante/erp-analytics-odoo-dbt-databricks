# Odoo landing contract

The examples use the default catalog `workspace` and project schema `erp_analytics`.

- Local path `data/landing/odoo/<table>/<batch_id>.parquet`. `LANDING_DIR` overrides `data/landing`; a relative value is resolved against the repository root by both the ingestion CLI and the DuckDB `stage_landing` macro.
- Volume path `/Volumes/workspace/erp_analytics_raw/landing/odoo/<table>/<batch_id>.parquet`

Each table has a source primary key `id`. A landed row is a version, and a given source version can recur in later batches. For current state, partition by `id` and order by `write_date desc, _extracted_at desc, _batch_id desc`. For history, first deduplicate on `(id, write_date)` with the same extraction-order tiebreakers. The synthetic history intentionally includes multiple versions of one ID in a batch.

## Columns shared by every table

| Column | Arrow type | Notes |
| --- | --- | --- |
| `id` | `int64` | Required Odoo primary key |
| `create_date` | `timestamp[us]` | Original source creation time, nullable |
| `write_date` | `timestamp[us]` | Required UTC source update time and incremental window filter |
| `_extracted_at` | `timestamp[us]` | Required UTC batch extraction time |
| `_batch_id` | `string` | Required immutable batch identifier |

On **every table**, live extraction filters `write_date` and pages on `id`. An incremental run reads `write_date >=` the previous maximum minus ten minutes, truncated to whole seconds, and pages with `id > last_id` in ascending ID order from ID 0. Odoo returns `write_date` in whole seconds while it stores microseconds, so the timestamp cannot serve as a strict page cursor. The landed `write_date` therefore has second precision on live extracts. Timestamps are naive UTC. `date32` columns represent calendar dates. Every monetary field is `decimal128(18, 2)`, rounded half up. Quantities and percentage discounts use `float64`. All table-specific columns are nullable. Unset values become null and Boolean false is preserved. Selection values keep Odoo's raw codes.

Each name in the **many2one pair prefixes** column represents two physical columns, `<prefix>_id` as `int64` and `<prefix>_name` as `string`. Odoo can return a related ID with an unset display name. The landed pair preserves the ID and stores a null name. Join on IDs.

The synthetic history covers December 2024 through November 2026, with opening stock on December 1, 2024. It has one initial batch and two incremental batches. Every synthetic `write_date` precedes December 1, 2026, and the final `_extracted_at` is December 1, 2026 at 00:00 UTC.

## Dimensions

| Landed table and Odoo model | Many2one pair prefixes | Other columns and types |
| --- | --- | --- |
| `res_partner` / `res.partner` | `country`, `state`, `parent` | `name`, `ref`, `vat`, `city` (string). `is_company`, `active` (boolean). `customer_rank`, `supplier_rank` (int64). |
| `product_category` / `product.category` | `parent` | `name`, `complete_name` (string). |
| `product_product` / `product.product` | `product_tmpl`, `categ`, `uom` | `name`, `default_code`, `type` (string). `list_price`, `standard_price` (decimal128). `is_storable`, `active` (boolean). |

Odoo 20 computes `is_company` using VAT. Synthetic buyer `ref` values start with their business segment. Odoo 17 derives `is_storable` from `type = 'product'`. Product prices and costs reflect the values visible to the bot's current company context. Landed versions bound what historical cost can be recovered. The synthetic product history has effective monthly updates, and a first live extraction starts with the currently visible costs.

## Sales and procurement

| Landed table and Odoo model | Many2one pair prefixes | Other columns and types |
| --- | --- | --- |
| `sale_order` / `sale.order` | `partner`, `warehouse`, `currency` | `name`, `state`, `invoice_status` (string). `locked` (boolean). `date_order`, `commitment_date` (timestamp[us]). `amount_untaxed`, `amount_tax`, `amount_total` (decimal128). |
| `sale_order_line` / `sale.order.line` | `order`, `product`, `uom` | `display_type` (string). `product_uom_qty`, `qty_delivered`, `qty_invoiced`, `discount` (float64). `price_unit`, `price_subtotal`, `price_total` (decimal128). |
| `purchase_order` / `purchase.order` | `partner`, `currency` | `name`, `state`, `invoice_status` (string). `locked` (boolean). `date_order`, `date_approve`, `date_planned` (timestamp[us]). `amount_untaxed`, `amount_tax`, `amount_total` (decimal128). |
| `purchase_order_line` / `purchase.order.line` | `order`, `product`, `uom` | `display_type` (string). `date_planned` (timestamp[us]). `product_qty`, `qty_received`, `qty_invoiced`, `discount` (float64). `price_unit`, `price_subtotal`, `price_total` (decimal128). |

Odoo 17/18 purchase orders preserve the raw `done` state and derive `locked` from it. Staging can map `done` to `purchase`. Sale and purchase lines can include display rows. Use the order and product IDs when selecting merchandise rows.

## Invoices and inventory

| Landed table and Odoo model | Many2one pair prefixes | Other columns and types |
| --- | --- | --- |
| `account_move` / `account.move` | `partner`, `currency`, `invoice_payment_term`, `reversed_entry` | `name`, `move_type`, `state`, `payment_state`, `invoice_origin` (string). `invoice_date`, `invoice_date_due` (date32). `amount_untaxed`, `amount_tax`, `amount_total`, `amount_residual` (decimal128). |
| `account_move_line` / `account.move.line` | `move`, `product`, `uom` | `name`, `display_type`, `parent_state` (string). `quantity`, `discount` (float64). `price_unit`, `price_subtotal`, `price_total`, `balance` (decimal128). |
| `stock_move` / `stock.move` | `product`, `uom`, `location`, `location_dest`, `sale_line`, `purchase_line`, `location_warehouse`, `location_dest_warehouse` | `origin`, `state`, `location_usage`, `location_dest_usage` (string). `date`, `date_deadline` (timestamp[us]). `quantity`, `product_uom_qty`, `product_qty` (float64). |

The invoice filter includes customer invoices (`out_invoice`), customer refunds (`out_refund`), and vendor bills (`in_invoice`). Lines require `display_type = 'product'` on those documents. Use `move_type` when signing credits for reporting and preserve `blocked` as a source payment state where available. Synthetic invoices have zero tax and their totals reconcile to product lines. Live invoices can include taxes, rounding, or other accounting lines outside this extract. Payment terms are validated by display name against `seed_payment_terms`, because Odoo assigns term IDs sequentially per database. The seed lists the synthetic net-days terms; a live deployment maintains it for its own terms, and end-of-month or installment terms have no fixed day count to check. A live residual is the outstanding amount at the observed version. Historical aging before extraction and exact payment dates require payment and reconciliation records.

Stock moves require `state = 'done'`. `quantity` is the done quantity in the move UoM. Warehouse IDs are resolved by walking each location's ancestry to a warehouse's view location. The two usages and warehouse pairs are enriched from the current location and warehouse lookups at extraction time. External locations and internal locations outside a visible warehouse can have null warehouse columns. For stock balances, subtract done quantities from the internal source warehouse and add them to the internal destination warehouse, after UoM normalization if needed. For purchase lead time, join `stock_move.purchase_line_id` to `purchase_order_line.id` and use the movement date.

## Version map and capture limits

| UoM source field | Odoo 17 | Odoo 18 | Odoo 19 | Odoo 20 |
| --- | --- | --- | --- | --- |
| `product.product` | `uom_id` | `uom_id` | `uom_id` | `uom_id` |
| `sale.order.line` | `product_uom` | `product_uom` | `product_uom_id` | `product_uom_id` |
| `purchase.order.line` | `product_uom` | `product_uom` | `product_uom_id` | `uom_id` |
| `account.move.line` | `product_uom_id` | `product_uom_id` | `product_uom_id` | `product_uom_id` |
| `stock.move` | `product_uom` | `product_uom` | `product_uom` | `uom_id` |

Live extraction includes archived records using `active_test=false`. Hard deletes and records that move out of a source filter produce no tombstone. Incremental coverage depends on changes updating the Odoo row's `write_date`. The overlap covers commits visible within the reread window, and each page runs in a separate Odoo transaction.

## Data-quality severity on live Odoo

Some data tests encode conventions that the synthetic generator guarantees but a live Odoo database can legitimately break. They use target-aware severity: errors on the DuckDB targets, which build synthetic data in CI, and warnings on the Databricks target, which builds live data. Generic tests set `config: {severity: "{{ 'warn' if target.type == 'databricks' else 'error' }}"}` and singular tests call `config(severity=...)` with the same expression.

| Test | Why it can fail on live Odoo |
| --- | --- |
| `unique` and `not_null` on `stg_odoo__products.sku` and `dim_products.sku` | Odoo requires neither a value nor uniqueness for `default_code` |
| `not_null` on `stg_odoo__invoice_lines.product_id` | Product-type invoice lines can have no product |
| `relationships` from `stg_odoo__invoices.payment_term_name` to `seed_payment_terms` | The seed lists only the terms you maintain |
| `assert_payment_term_days_match_seed` | End-of-month or installment terms do not equal a fixed day count |
| `assert_invoice_header_equals_lines` | Taxes, rounding, and non-product lines are outside the extract |

`assert_inventory_not_negative` warns on every target. Purchase order lines without a product are dropped in staging, so their tests keep error severity.
