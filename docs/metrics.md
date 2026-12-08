# Metric catalog

All sample money is in BRL. Sales reporting dates delivered order quantities by order date. Accounting reporting dates invoices, credit notes, and vendor bills by document date. Stock reporting follows completed movement dates. Ratios with an undefined denominator are null.

## MetricFlow metrics

| Metric | Definition and formula | Grain and dbt model | Caveats |
| --- | --- | --- | --- |
| `net_revenue` | Sum of delivered units × unit price × (1 − discount % ÷ 100), rounded on each line | Sales order line by `order_date`, `fct_sales_order_lines` | Cancelled lines contribute zero. Posted credit notes are applied in the monthly finance mart. |
| `cogs` | Sum of delivered units × effective standard cost, rounded on each line | Sales order line by `order_date`, `fct_sales_order_lines` | Cost comes from the half-open validity interval containing the order timestamp. Orders before the first captured version use current standard cost. |
| `gross_margin` | Sum of line net revenue minus COGS | Sales order line by `order_date`, `fct_sales_order_lines` | Uses delivered sales before posted credit notes. |
| `gross_margin_pct` | Total `gross_margin` ÷ total `net_revenue` | Ratio over selected sales lines and dates, `fct_sales_order_lines` | Use the ratio of sums for rollups. |
| `sales_order_lines` | Count of modeled sales order lines | Sales order line by `order_date`, `fct_sales_order_lines` | Includes cancelled lines and counts line items. |
| `open_receivables` | Sum of the latest residual for posted customer invoices | Accounting document by `invoice_date`, `fct_invoices` | Grouping by date shows current balances by invoice cohort. Use the aging mart for month-end balances. |
| `open_payables` | Sum of the latest residual for posted vendor bills | Accounting document by `invoice_date`, `fct_invoices` | Grouping by date shows current balances by bill cohort. |
| `invoices` | Count of modeled accounting documents | Accounting document by `invoice_date`, `fct_invoices` | Includes customer invoices, customer credit notes, and vendor bills across modeled states. Filter by document type and state for a posted-invoice count. |

The date dimensions use a daily grain. Balances are stocks measured as of a date. Summing balances across snapshot dates overstates the balance.

## Finance marts

| Metric | Definition and formula | Grain and dbt model | Caveats |
| --- | --- | --- | --- |
| Days to pay | Days from the invoice date to the first captured posted `paid` version of the current paid streak | Accounting document, `fct_invoices` | Null unless the invoice is currently posted and paid, so a payment that was undone or a document reset or cancelled after payment has no stale date. The version's update date approximates settlement. |
| Days past due | Days from the due date to the latest invoice extraction date for open posted documents past due | Accounting document, `fct_invoices` | Zero for other documents. The extraction date anchors the calculation. |
| Month-end AR aging | Sum of positive posted customer-invoice residuals in the version valid on `snapshot_date`. Buckets use days past due at `snapshot_date` of ≤0, 1–30, 31–60, 61–90, and ≥91. | Customer × month, `fct_ar_aging_monthly` | `snapshot_date` is the month end for closed months and the latest extraction date for the month in progress (`is_month_closed` false). Months run from the first posted customer invoice through the month of the latest extraction. A version stops counting when the invoice is cancelled or reset to draft. Missing due dates enter the current bucket. The earliest observed posted version can extend back to the invoice date. A first live extract can therefore project today's residual into earlier months. Historical balances need captured versions or reconciliation events. |
| Monthly gross margin after credits | Delivered net sales − untaxed posted customer credit notes − COGS. Margin % divides this amount by delivered net sales less credits. | Calendar month, `fct_gross_margin_monthly` | Only confirmed orders count, including in `order_count`. Sales and credits enter by order date and invoice date respectively. Credits reduce revenue at their untaxed amount without reversing COGS. Margin % is null unless net revenue after credits is positive. The mart outputs months with sales activity. |
| DSO · days sales outstanding | Ending AR ÷ net credit sales in the period × `days_in_period` | Calendar month, `fct_working_capital_monthly` | Credit sales are posted customer invoice totals less posted customer credit notes. Uses the AR balance at `snapshot_date`. |
| DIO · days inventory outstanding | Ending inventory value ÷ COGS in the period × `days_in_period` | Calendar month, `fct_working_capital_monthly` | Uses the latest daily inventory balance on or before `snapshot_date` at standard cost, carried forward when the last stock move is earlier. COGS covers confirmed orders. Synthetic opening balances raise the example DIO. |
| DPO · days payable outstanding | Ending AP ÷ vendor purchases in the period × `days_in_period` | Calendar month, `fct_working_capital_monthly` | Purchases are posted vendor bill totals. Uses the AP balance at `snapshot_date`. |
| CCC · cash conversion cycle | DSO + DIO − DPO | Calendar month, `fct_working_capital_monthly` | Null when a component is unavailable. A month with sparse transactions can have a volatile ratio. |

Working capital measures closing balances at `snapshot_date`, which is the month end for closed months and the latest extraction date for the month in progress (`is_month_closed` false). Flows cover the month through that date, and `days_in_period` counts the days from the month start through `snapshot_date` inclusive, so it equals `days_in_month` for closed months. The monthly credit sales and purchase denominators use document totals, which are tax-free in the synthetic dataset. Larger live deployments need explicit tax and currency policies before comparing periods or companies.

## Inventory and vendor marts

| Metric | Definition and formula | Grain and dbt model | Caveats |
| --- | --- | --- | --- |
| ABC / Pareto class | Rank SKUs by delivered net sales for the latest trailing 12 months. A applies while prior cumulative share is below 80%, B below 95%, and C to the rest. | Product, `dim_products` | Uses the latest confirmed order date as the anchor and product ID for ties. A threshold-crossing SKU stays in the prior class. Non-positive revenue is C. |
| On-hand quantity | Cumulative signed quantity of completed movements into and out of a warehouse | SKU × warehouse × day, `fct_inventory_daily` | Depends on complete opening stock and movements expressed in a consistent UoM. Transfers move stock between warehouses. |
| Inventory value | End-of-day on-hand quantity × the standard cost version active just before the next midnight | SKU × warehouse × day, `fct_inventory_daily` | An intraday cost change applies on its own day. Uses current cost when no captured version covers that day. Uses standard cost as an operational valuation. |
| Days of supply | On-hand ÷ (delivered demand in the trailing 28 calendar days ÷ 28) | SKU × warehouse × day, `fct_inventory_daily` | Null when trailing demand is zero. Delivered demand excludes lost sales and may understate demand after a stockout. |
| Stockout | On-hand quantity ≤ 0. Stockout rate is the share of flagged rows in the selected snapshot or period. | SKU × warehouse × day, `fct_inventory_daily` | Represents zero or negative stock at daily grain. A SKU and warehouse enter the daily grid at their first stock move, so days before it are not counted as stockouts. |
| Lead time | Calendar days from order approval, or order date if missing, to the last completed vendor receipt (supplier to internal location) | Purchase order line, `fct_purchase_lines` | Null for unreceived lines. Partial deliveries can change the last receipt date as stock arrives. |
| On-time rate | Share of eligible lines whose last completed receipt date is on or before the planned date | Vendor across eligible purchase order lines, `dim_vendors`; line flag in `fct_purchase_lines` | Vendor rollups use confirmed purchase orders only. Lines need both a receipt and a planned delivery date; lines without one have a null flag and stay out of the rate. |
| Fill rate | Received quantity ÷ ordered quantity, bounded to 0–100%. Vendor fill rate averages eligible line rates. | Purchase order line in `fct_purchase_lines` and vendor in `dim_vendors` | Null when ordered quantity is non-positive. Vendor average weights lines equally over confirmed purchase orders. |

[Synthetic KPI report](sample_results.md)
