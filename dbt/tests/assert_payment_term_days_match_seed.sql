-- Synthetic-data convention: error on DuckDB, warn on a live Databricks build (docs/landing_contract.md).
{{ config(severity=('warn' if target.type == 'databricks' else 'error')) }}

-- Verify that derived payment_term_days (due_date - invoice_date) matches the
-- reference mapping in seed_payment_terms for every invoice carrying a mapped payment term.
-- Terms join on their display name: Odoo payment term IDs are sequential per database.

select
    inv.invoice_id,
    inv.payment_term_name,
    settlement.payment_term_days as derived_payment_term_days,
    terms.payment_term_days as seed_payment_term_days
from {{ ref('stg_odoo__invoices') }} as inv
inner join {{ ref('int_invoice_settlement') }} as settlement
    on inv.invoice_id = settlement.invoice_id
inner join {{ ref('seed_payment_terms') }} as terms
    on inv.payment_term_name = terms.payment_term_name
where settlement.payment_term_days != terms.payment_term_days
