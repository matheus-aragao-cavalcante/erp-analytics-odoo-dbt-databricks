select
    cast(id as bigint) as purchase_order_id,
    trim(cast(name as string)) as order_name,
    cast(partner_id as bigint) as vendor_id,
    trim(cast(partner_name as string)) as vendor_name,
    cast(currency_id as bigint) as currency_id,
    trim(cast(currency_name as string)) as currency_code,
    cast(date_order as timestamp) as order_at,
    cast(date_approve as timestamp) as approved_at,
    cast(date_planned as timestamp) as planned_at,
    -- Normalize Odoo 17/18 'done' state to Odoo 19/20 'purchase' + locked=true
    cast(
        case
            when cast(state as string) = 'done' then 'purchase'
            else cast(state as string)
        end as string
    ) as order_state,
    coalesce(cast(locked as boolean), cast(state as string) = 'done') as is_locked,
    cast(invoice_status as string) as invoice_status,
    cast(amount_untaxed as decimal(18, 2)) as amount_untaxed,
    cast(amount_tax as decimal(18, 2)) as amount_tax,
    cast(amount_total as decimal(18, 2)) as amount_total,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'purchase_order') }}
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
