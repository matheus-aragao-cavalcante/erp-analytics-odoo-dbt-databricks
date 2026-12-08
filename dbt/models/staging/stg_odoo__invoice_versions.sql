with deduped_versions as (
    select
        cast(id as bigint) as invoice_id,
        cast(partner_id as bigint) as partner_id,
        cast(move_type as string) as move_type,
        cast(state as string) as invoice_state,
        cast(payment_state as string) as payment_state,
        cast(invoice_date as date) as invoice_date,
        cast(invoice_date_due as date) as due_date,
        cast(amount_total as decimal(18, 2)) as amount_total,
        cast(amount_residual as decimal(18, 2)) as amount_residual,
        cast(create_date as timestamp) as created_at,
        cast(write_date as timestamp) as updated_at,
        cast(_extracted_at as timestamp) as _extracted_at,
        cast(_batch_id as string) as _batch_id
    from {{ source('odoo', 'account_move') }}
    where cast(move_type as string) in ('out_invoice', 'out_refund', 'in_invoice')
    qualify row_number() over (
        partition by id, write_date
        order by _extracted_at desc, _batch_id desc
    ) = 1
)

select
    cast({{ dbt_utils.generate_surrogate_key(['invoice_id', 'updated_at']) }} as string) as invoice_version_key,
    invoice_id,
    partner_id,
    move_type,
    invoice_state,
    payment_state,
    invoice_date,
    due_date,
    amount_total,
    amount_residual,
    created_at,
    updated_at,
    _extracted_at,
    _batch_id
from deduped_versions
