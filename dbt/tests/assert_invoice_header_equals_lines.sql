-- Synthetic-data convention: error on DuckDB, warn on a live Databricks build, where invoices can carry
-- taxes, rounding, or non-product lines outside the extract (docs/landing_contract.md).
{{ config(severity=('warn' if target.type == 'databricks' else 'error')) }}

-- Reconcile posted invoice headers against the sum of product lines.
-- Fails if untaxed header differs from summed line subtotals or if total != untaxed + tax.

with header as (
    select
        invoice_id,
        invoice_number,
        amount_untaxed,
        amount_tax,
        amount_total
    from {{ ref('stg_odoo__invoices') }}
    where invoice_state = 'posted'
),

lines as (
    select
        invoice_id,
        sum(line_subtotal) as sum_line_subtotal
    from {{ ref('stg_odoo__invoice_lines') }}
    group by invoice_id
)

select
    h.invoice_id,
    h.invoice_number,
    h.amount_untaxed,
    h.amount_tax,
    h.amount_total,
    coalesce(l.sum_line_subtotal, cast(0.00 as decimal(18, 2))) as sum_line_subtotal
from header as h
left join lines as l
    on h.invoice_id = l.invoice_id
where abs(h.amount_untaxed - coalesce(l.sum_line_subtotal, cast(0.00 as decimal(18, 2)))) > 0.01
    or abs(h.amount_total - (h.amount_untaxed + h.amount_tax)) > 0.01
