select
    cast(id as bigint) as sale_order_line_id,
    cast(order_id as bigint) as sale_order_id,
    trim(cast(order_name as string)) as order_name,
    cast(product_id as bigint) as product_id,
    trim(cast(product_name as string)) as product_name,
    cast(uom_id as bigint) as uom_id,
    trim(cast(uom_name as string)) as uom_name,
    cast(product_uom_qty as double) as ordered_qty,
    coalesce(cast(qty_delivered as double), 0.0) as delivered_qty,
    coalesce(cast(qty_invoiced as double), 0.0) as invoiced_qty,
    cast(price_unit as decimal(18, 2)) as unit_price,
    coalesce(cast(discount as double), 0.0) as discount_pct,
    cast(price_subtotal as decimal(18, 2)) as line_subtotal,
    cast(price_total as decimal(18, 2)) as line_total,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'sale_order_line') }}
where (display_type is null or trim(cast(display_type as string)) = '')
    and product_id is not null
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
