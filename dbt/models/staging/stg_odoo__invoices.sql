select
    cast(id as bigint) as invoice_id,
    trim(cast(name as string)) as invoice_number,
    cast(partner_id as bigint) as partner_id,
    trim(cast(partner_name as string)) as partner_name,
    cast(currency_id as bigint) as currency_id,
    trim(cast(currency_name as string)) as currency_code,
    cast(invoice_payment_term_id as bigint) as payment_term_id,
    trim(cast(invoice_payment_term_name as string)) as payment_term_name,
    cast(reversed_entry_id as bigint) as reversed_invoice_id,
    cast(move_type as string) as move_type,
    cast(state as string) as invoice_state,
    cast(payment_state as string) as payment_state,
    cast(invoice_date as date) as invoice_date,
    cast(invoice_date_due as date) as due_date,
    trim(cast(invoice_origin as string)) as invoice_origin,
    cast(amount_untaxed as decimal(18, 2)) as amount_untaxed,
    cast(amount_tax as decimal(18, 2)) as amount_tax,
    cast(amount_total as decimal(18, 2)) as amount_total,
    cast(amount_residual as decimal(18, 2)) as amount_residual,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'account_move') }}
where cast(move_type as string) in ('out_invoice', 'out_refund', 'in_invoice')
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
