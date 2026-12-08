"""Sanity-check the DuckDB marts and regenerate docs/sample_results.md.

Usage:
    python scripts/kpi_snapshot.py [--db dbt/ci.duckdb] [--output docs/sample_results.md]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[1]


def _resolve_db(explicit: str | None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_db = os.environ.get("DUCKDB_PATH")
    if env_db:
        p = Path(env_db)
        candidates.append(p)
        if not p.is_absolute():
            candidates.append(REPO_ROOT / "dbt" / p)
    candidates.extend(
        [
            REPO_ROOT / "dbt" / "ci.duckdb",
            REPO_ROOT / "dbt" / "dev.duckdb",
            Path("ci.duckdb"),
            Path("dev.duckdb"),
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    tried = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(f"Could not find DuckDB warehouse. Tried: {tried}")


def _brl(value: float | None) -> str:
    if value is None:
        return "—"
    return f"BRL {value:,.2f}"


def _pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _days(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.1f} d"


def _run_sanity_checks(con: duckdb.DuckDBPyConnection, schema: str) -> list[str]:
    checks = [
        (
            "Vendor on_time_rate and avg_fill_rate in [0, 1]",
            f"""
            select count(*) from {schema}.dim_vendors
            where (on_time_rate is not null and (on_time_rate < 0 or on_time_rate > 1))
               or (avg_fill_rate is not null and (avg_fill_rate < 0 or avg_fill_rate > 1))
            """,
        ),
        (
            "Purchase line fill_rate in [0, 1]",
            f"""
            select count(*) from {schema}.fct_purchase_lines
            where fill_rate is not null and (fill_rate < 0 or fill_rate > 1)
            """,
        ),
        (
            "No negative sales revenue, COGS, or discount",
            f"""
            select count(*) from {schema}.fct_sales_order_lines
            where net_revenue < 0 or cogs < 0 or discount_amount < 0 or gross_amount < 0
            """,
        ),
        (
            "No negative invoice totals or residuals",
            f"""
            select count(*) from {schema}.fct_invoices
            where amount_total < 0 or amount_residual < 0
               or open_ar_residual < 0 or open_ap_residual < 0
            """,
        ),
        (
            "No negative inventory balances or valuation",
            f"""
            select count(*) from {schema}.fct_inventory_daily
            where on_hand_qty < -0.001 or inventory_value < -0.01
            """,
        ),
        (
            "Gross margin % within [-100%, 100%]",
            f"""
            select count(*) from {schema}.fct_gross_margin_monthly
            where gross_margin_pct < -1.0 or gross_margin_pct > 1.0
            """,
        ),
        (
            "CCC = DSO + DIO - DPO on every month",
            f"""
            select count(*) from {schema}.fct_working_capital_monthly
            where abs((dso_days + dio_days - dpo_days) - ccc_days) > 1e-6
            """,
        ),
        (
            "AR aging buckets sum to total_open_residual on every row",
            f"""
            select count(*) from {schema}.fct_ar_aging_monthly
            where abs(
                (current_amount + days_1_30_amount + days_31_60_amount
                 + days_61_90_amount + days_over_90_amount)
                - total_open_residual
            ) > 0.01
            """,
        ),
        (
            "Latest month-end AR aging reconciles to fct_invoices open AR",
            f"""
            select case when abs(
                (select coalesce(sum(total_open_residual), 0)
                 from {schema}.fct_ar_aging_monthly
                 where month_end_date = (select max(month_end_date) from {schema}.fct_ar_aging_monthly))
                - (select coalesce(sum(open_ar_residual), 0) from {schema}.fct_invoices)
            ) > 0.01 then 1 else 0 end
            """,
        ),
    ]
    failures: list[str] = []
    for label, sql in checks:
        bad = con.execute(sql).fetchone()[0]
        if bad != 0:
            failures.append(f"FAILED ({bad} violation(s)): {label}")
    return failures


def _build_markdown(con: duckdb.DuckDBPyConnection, schema: str) -> str:
    sales = con.execute(
        f"""
        select
            count(distinct sale_order_id) as total_orders,
            count(distinct case when is_cancelled then sale_order_id end) as cancelled_orders,
            sum(gross_amount) as gross_revenue,
            sum(discount_amount) as discount_amount,
            sum(net_revenue) as net_revenue,
            sum(cogs) as cogs,
            sum(gross_margin) as gross_margin,
            min(order_date) as min_date,
            max(order_date) as max_date
        from {schema}.fct_sales_order_lines
        """
    ).fetchone()
    (
        total_orders,
        cancelled_orders,
        gross_rev,
        disc_amt,
        net_rev,
        cogs,
        gm,
        min_date,
        max_date,
    ) = sales
    gm_pct = float(gm) / float(net_rev) if net_rev else 0.0
    cancel_rate = cancelled_orders / total_orders if total_orders else 0.0

    credits = con.execute(
        f"""
        select coalesce(sum(credit_notes_amount), 0)
        from {schema}.fct_gross_margin_monthly
        """
    ).fetchone()[0]

    ar_now = con.execute(
        f"""
        select
            coalesce(sum(open_ar_residual), 0) as open_ar,
            coalesce(sum(case when is_overdue then open_ar_residual else 0 end), 0) as overdue_ar,
            coalesce(sum(open_ap_residual), 0) as open_ap,
            avg(case when move_type = 'out_invoice' then days_to_pay end) as avg_days_to_pay
        from {schema}.fct_invoices
        """
    ).fetchone()
    open_ar, overdue_ar, open_ap, avg_days_to_pay = ar_now
    overdue_share = float(overdue_ar) / float(open_ar) if open_ar else 0.0

    # Headline on the latest CLOSED month: a month still in progress is measured to its
    # as-of date and is not comparable with full months. Fall back to the latest month if none closed.
    latest_wc = con.execute(
        f"""
        select year_month, snapshot_date, is_month_closed, dso_days, dio_days, dpo_days, ccc_days
        from {schema}.fct_working_capital_monthly
        order by is_month_closed desc, month_start_date desc
        limit 1
        """
    ).fetchone()
    wc_ym, wc_snapshot, wc_closed, latest_dso, latest_dio, latest_dpo, latest_ccc = latest_wc
    wc_label = wc_ym if wc_closed else f"{wc_ym}, to {wc_snapshot}"

    latest_inv = con.execute(
        f"""
        select
            inventory_date,
            sum(inventory_value) as total_inv_value,
            avg(case when is_stockout then 1.0 else 0.0 end) as stockout_rate,
            avg(days_of_supply) as avg_dos
        from {schema}.fct_inventory_daily
        where inventory_date = (select max(inventory_date) from {schema}.fct_inventory_daily)
        group by inventory_date
        """
    ).fetchone()
    inv_date, inv_value, stockout_rate, avg_dos = latest_inv

    # Confirmed purchase orders only; lines without a planned date have a null is_on_time and
    # stay out of the on-time average (docs/metrics.md) instead of counting as late.
    supply = con.execute(
        f"""
        select
            avg(
                case
                    when is_on_time is null then null
                    when is_on_time then 1.0
                    else 0.0
                end
            ) as on_time_rate,
            avg(fill_rate) as avg_fill_rate,
            avg(lead_time_days) as avg_lead_time
        from {schema}.fct_purchase_lines
        where received_date is not null
            and order_state = 'purchase'
        """
    ).fetchone()
    on_time_rate, avg_fill_rate, avg_lead_time = supply

    dims = con.execute(
        f"""
        select
            (select count(*) from {schema}.dim_customers) as customers,
            (select count(*) from {schema}.dim_customers where is_duplicate_vat) as dup_vats,
            (select count(*) from {schema}.dim_products) as products,
            (select count(*) from {schema}.dim_products where not is_active) as archived_products,
            (select count(*) from {schema}.dim_vendors) as vendors
        """
    ).fetchone()
    n_cust, n_dup_vat, n_prod, n_arch_prod, n_vend = dims

    abc_rows = con.execute(
        f"""
        select
            abc_class,
            count(*) as sku_count,
            sum(trailing_12m_revenue) as t12m_revenue
        from {schema}.dim_products
        group by abc_class
        order by abc_class
        """
    ).fetchall()
    total_t12m = sum(float(r[2]) for r in abc_rows) or 1.0

    trend_rows = con.execute(
        f"""
        select
            case
                when wc.is_month_closed then gm.year_month
                else gm.year_month || ' (to ' || cast(wc.snapshot_date as varchar) || ')'
            end as month_label,
            gm.net_revenue_after_credits,
            gm.gross_margin,
            gm.gross_margin_pct,
            wc.dso_days,
            wc.dio_days,
            wc.dpo_days,
            wc.ccc_days
        from {schema}.fct_gross_margin_monthly as gm
        inner join {schema}.fct_working_capital_monthly as wc
            on gm.month_start_date = wc.month_start_date
        order by gm.month_start_date desc
        limit 6
        """
    ).fetchall()

    aging_row = con.execute(
        f"""
        select
            month_end_date,
            snapshot_date,
            bool_and(is_month_closed) as is_month_closed,
            sum(current_amount) as current_amt,
            sum(days_1_30_amount) as d1_30,
            sum(days_31_60_amount) as d31_60,
            sum(days_61_90_amount) as d61_90,
            sum(days_over_90_amount) as d90_plus,
            sum(total_open_residual) as total_open
        from {schema}.fct_ar_aging_monthly
        where month_end_date = (select max(month_end_date) from {schema}.fct_ar_aging_monthly)
        group by month_end_date, snapshot_date
        """
    ).fetchone()

    top_skus = con.execute(
        f"""
        select sku, product_name, category_name, abc_class, trailing_12m_revenue
        from {schema}.dim_products
        order by trailing_12m_revenue desc, product_id asc
        limit 5
        """
    ).fetchall()

    lines = [
        "# Sample KPI Results (Synthetic Data)",
        "",
        "> All figures below are generated from deterministic synthetic data for the fictional",
        f"> distributor **Cobaltine Wholesale** ({min_date} to {max_date}, currency: BRL).",
        "> Regenerate after `dbt build` with `python scripts/kpi_snapshot.py`.",
        "",
        "## Headline KPIs",
        "",
        "| Metric | Value | Notes |",
        "| --- | ---: | --- |",
        f"| Delivered Net Revenue (24m) | {_brl(float(net_rev))} | Gross {_brl(float(gross_rev))} less {_brl(float(disc_amt))} discounts |",
        f"| COGS at Order-Date Cost (24m) | {_brl(float(cogs))} | Costed via SCD2 `int_product_cost_history` |",
        f"| Gross Margin (24m) | {_brl(float(gm))} | **{_pct(gm_pct)}** of delivered net revenue |",
        f"| Customer Credit Notes (24m) | {_brl(float(credits))} | Posted `out_refund` documents |",
        f"| Sales Orders (24m) | {total_orders:,} | Cancellation rate: {_pct(cancel_rate)} ({cancelled_orders:,} orders) |",
        f"| Open Receivables (current) | {_brl(float(open_ar))} | Overdue share: {_pct(overdue_share)}; avg days to pay: {_days(avg_days_to_pay)} |",
        f"| Open Payables (current) | {_brl(float(open_ap))} | Unpaid posted vendor bills |",
        f"| Working Capital ({wc_label}) | CCC **{_days(latest_ccc)}** | DSO {_days(latest_dso)} + DIO {_days(latest_dio)} − DPO {_days(latest_dpo)} (synthetic opening stock drives elevated DIO) |",
        f"| Inventory Valuation ({inv_date}) | {_brl(float(inv_value))} | Stockout rate: {_pct(stockout_rate)}; avg DoS: {_days(avg_dos)} |",
        f"| Vendor Delivery Performance | On-time {_pct(on_time_rate)} | Avg fill rate {_pct(avg_fill_rate)}; avg lead time {_days(avg_lead_time)} (includes synthetic chronic-late vendors) |",
        f"| Master Data Coverage | {n_cust} customers / {n_prod} SKUs / {n_vend} vendors | {n_dup_vat} duplicate-VAT partners flagged; {n_arch_prod} archived SKUs preserved |",
        "",
        "## ABC / Pareto SKU Concentration (Trailing 12 Months)",
        "",
        "| ABC Class | SKUs | Trailing 12m Revenue | Share of Revenue |",
        "| --- | ---: | ---: | ---: |",
    ]
    for abc_class, sku_count, rev in abc_rows:
        lines.append(
            f"| {abc_class} | {sku_count} | {_brl(float(rev))} | {_pct(float(rev) / total_t12m)} |"
        )

    lines.extend(
        [
            "",
            "## Recent 6 Months: Gross Margin & Working Capital",
            "",
            "| Month | Net Revenue (after credits) | Gross Margin | GM % | DSO | DIO | DPO | CCC |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for ym, nr, gm_m, gmp, dso, dio, dpo, ccc in reversed(trend_rows):
        lines.append(
            f"| {ym} | {_brl(float(nr))} | {_brl(float(gm_m))} | {_pct(gmp)} "
            f"| {_days(dso)} | {_days(dio)} | {_days(dpo)} | {_days(ccc)} |"
        )

    if aging_row:
        aging_month_end, aging_date, aging_closed, cur, b1, b2, b3, b4, tot = aging_row
        tot_f = float(tot) or 1.0
        aging_title = (
            f"## AR Aging Snapshot ({aging_date})"
            if aging_closed
            else f"## AR Aging Snapshot (as of {aging_date}, month ending {aging_month_end} in progress)"
        )
        lines.extend(
            [
                "",
                aging_title,
                "",
                "| Bucket | Open Balance | Share of Open AR |",
                "| --- | ---: | ---: |",
                f"| Current (≤ 0 days) | {_brl(float(cur))} | {_pct(float(cur) / tot_f)} |",
                f"| 1–30 days past due | {_brl(float(b1))} | {_pct(float(b1) / tot_f)} |",
                f"| 31–60 days past due | {_brl(float(b2))} | {_pct(float(b2) / tot_f)} |",
                f"| 61–90 days past due | {_brl(float(b3))} | {_pct(float(b3) / tot_f)} |",
                f"| 90+ days past due | {_brl(float(b4))} | {_pct(float(b4) / tot_f)} |",
                f"| **Total Open AR** | **{_brl(float(tot))}** | **100.0%** |",
            ]
        )

    lines.extend(
        [
            "",
            "## Top 5 SKUs by Trailing 12-Month Revenue",
            "",
            "| SKU | Product | Category | ABC | Trailing 12m Revenue |",
            "| --- | --- | --- | :---: | ---: |",
        ]
    )
    for sku, pname, cat, abc, rev in top_skus:
        lines.append(f"| `{sku}` | {pname} | {cat} | {abc} | {_brl(float(rev))} |")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=None, help="Path to DuckDB database file")
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "docs" / "sample_results.md"),
        help="Destination markdown path",
    )
    parser.add_argument("--schema", default="main_marts", help="DuckDB marts schema name")
    args = parser.parse_args()

    db_path = _resolve_db(args.db)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        failures = _run_sanity_checks(con, args.schema)
        if failures:
            for item in failures:
                print(item, file=sys.stderr)
            return 1
        markdown = _build_markdown(con, args.schema)
    finally:
        con.close()

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(markdown, encoding="utf-8")
    print(f"Sanity checks passed. Wrote {out_path} from {db_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
