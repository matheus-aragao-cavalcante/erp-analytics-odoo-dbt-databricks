select
    cast(id as bigint) as invoice_line_id,
    cast(move_id as bigint) as invoice_id,
    trim(cast(move_name as string)) as invoice_number,
    cast(product_id as bigint) as product_id,
    trim(cast(product_name as string)) as product_name,
    cast(uom_id as bigint) as uom_id,
    trim(cast(uom_name as string)) as uom_name,
    trim(cast(name as string)) as line_name,
    cast(display_type as string) as display_type,
    cast(parent_state as string) as parent_state,
    cast(quantity as double) as quantity,
    cast(price_unit as decimal(18, 2)) as unit_price,
    coalesce(cast(discount as double), 0.0) as discount_pct,
    cast(price_subtotal as decimal(18, 2)) as line_subtotal,
    cast(price_total as decimal(18, 2)) as line_total,
    cast(balance as decimal(18, 2)) as balance,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'account_move_line') }}
where cast(display_type as string) = 'product'
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
