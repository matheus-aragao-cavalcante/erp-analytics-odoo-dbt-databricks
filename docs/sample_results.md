# Sample KPI Results (Synthetic Data)

> All figures below are generated from deterministic synthetic data for the fictional
> distributor **Cobaltine Wholesale** (2024-12-02 to 2026-11-29, currency: BRL).
> Regenerate after `dbt build` with `python scripts/kpi_snapshot.py`.

## Headline KPIs

| Metric | Value | Notes |
| --- | ---: | --- |
| Delivered Net Revenue (24m) | BRL 5,807,134.11 | Gross BRL 6,053,040.22 less BRL 245,906.11 discounts |
| COGS at Order-Date Cost (24m) | BRL 4,705,691.34 | Costed via SCD2 `int_product_cost_history` |
| Gross Margin (24m) | BRL 1,101,442.77 | **19.0%** of delivered net revenue |
| Customer Credit Notes (24m) | BRL 25,544.62 | Posted `out_refund` documents |
| Sales Orders (24m) | 4,460 | Cancellation rate: 3.2% (142 orders) |
| Open Receivables (current) | BRL 650,695.41 | Overdue share: 40.3%; avg days to pay: 49.9 d |
| Open Payables (current) | BRL 268,125.06 | Unpaid posted vendor bills |
| Working Capital (2026-11) | CCC **213.3 d** | DSO 70.1 d + DIO 175.6 d − DPO 32.5 d (synthetic opening stock drives elevated DIO) |
| Inventory Valuation (2026-11-30) | BRL 1,358,517.67 | Stockout rate: 1.5%; avg DoS: 159.5 d |
| Vendor Delivery Performance | On-time 41.1% | Avg fill rate 97.1%; avg lead time 12.0 d (includes synthetic chronic-late vendors) |
| Master Data Coverage | 400 customers / 300 SKUs / 40 vendors | 5 duplicate-VAT partners flagged; 11 archived SKUs preserved |

## ABC / Pareto SKU Concentration (Trailing 12 Months)

| ABC Class | SKUs | Trailing 12m Revenue | Share of Revenue |
| --- | ---: | ---: | ---: |
| A | 140 | BRL 2,625,457.65 | 80.1% |
| B | 87 | BRL 489,582.72 | 14.9% |
| C | 73 | BRL 161,289.70 | 4.9% |

## Recent 6 Months: Gross Margin & Working Capital

| Month | Net Revenue (after credits) | Gross Margin | GM % | DSO | DIO | DPO | CCC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-06 | BRL 271,962.55 | BRL 51,601.10 | 19.0% | 61.5 d | 186.8 d | 39.5 d | 208.8 d |
| 2026-07 | BRL 267,956.74 | BRL 48,709.93 | 18.2% | 66.7 d | 192.6 d | 36.9 d | 222.4 d |
| 2026-08 | BRL 268,757.80 | BRL 47,952.60 | 17.8% | 63.2 d | 192.7 d | 38.5 d | 217.5 d |
| 2026-09 | BRL 260,910.79 | BRL 46,294.40 | 17.7% | 62.7 d | 192.2 d | 38.9 d | 216.1 d |
| 2026-10 | BRL 313,556.23 | BRL 52,115.66 | 16.6% | 62.1 d | 158.6 d | 34.4 d | 186.2 d |
| 2026-11 | BRL 278,316.76 | BRL 46,273.70 | 16.6% | 70.1 d | 175.6 d | 32.5 d | 213.3 d |

## AR Aging Snapshot (as of 2026-12-01, month ending 2026-12-31 in progress)

| Bucket | Open Balance | Share of Open AR |
| --- | ---: | ---: |
| Current (≤ 0 days) | BRL 388,466.46 | 59.7% |
| 1–30 days past due | BRL 88,035.86 | 13.5% |
| 31–60 days past due | BRL 19,703.20 | 3.0% |
| 61–90 days past due | BRL 10,472.39 | 1.6% |
| 90+ days past due | BRL 144,017.50 | 22.1% |
| **Total Open AR** | **BRL 650,695.41** | **100.0%** |

## Top 5 SKUs by Trailing 12-Month Revenue

| SKU | Product | Category | ABC | Trailing 12m Revenue |
| --- | --- | --- | :---: | ---: |
| `SKU-0022` | Laundry Item 022 | Laundry | A | BRL 83,914.68 |
| `SKU-0013` | Rice and grains Item 013 | Rice and grains | A | BRL 76,394.91 |
| `SKU-0011` | Surface care Item 011 | Surface care | A | BRL 69,807.08 |
| `SKU-0016` | Cooking oil Item 016 | Cooking oil | A | BRL 57,856.37 |
| `SKU-0015` | Canned food Item 015 | Canned food | A | BRL 54,998.49 |
