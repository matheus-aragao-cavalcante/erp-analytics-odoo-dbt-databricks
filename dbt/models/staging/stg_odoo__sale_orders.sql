select
    cast(id as bigint) as sale_order_id,
    trim(cast(name as string)) as order_name,
    cast(partner_id as bigint) as customer_id,
    trim(cast(partner_name as string)) as customer_name,
    cast(warehouse_id as bigint) as warehouse_id,
    trim(cast(warehouse_name as string)) as warehouse_name,
    cast(currency_id as bigint) as currency_id,
    trim(cast(currency_name as string)) as currency_code,
    cast(date_order as timestamp) as order_at,
    cast(date_order as date) as order_date,
    cast(commitment_date as timestamp) as commitment_at,
    cast(state as string) as order_state,
    coalesce(cast(locked as boolean), false) as is_locked,
    cast(invoice_status as string) as invoice_status,
    cast(amount_untaxed as decimal(18, 2)) as amount_untaxed,
    cast(amount_tax as decimal(18, 2)) as amount_tax,
    cast(amount_total as decimal(18, 2)) as amount_total,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'sale_order') }}
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
