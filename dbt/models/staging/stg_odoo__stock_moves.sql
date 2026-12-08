select
    cast(id as bigint) as stock_move_id,
    cast(product_id as bigint) as product_id,
    trim(cast(product_name as string)) as product_name,
    cast(uom_id as bigint) as uom_id,
    trim(cast(uom_name as string)) as uom_name,
    cast(location_id as bigint) as source_location_id,
    trim(cast(location_name as string)) as source_location_name,
    cast(location_usage as string) as source_location_usage,
    cast(location_warehouse_id as bigint) as source_warehouse_id,
    trim(cast(location_warehouse_name as string)) as source_warehouse_name,
    cast(location_dest_id as bigint) as dest_location_id,
    trim(cast(location_dest_name as string)) as dest_location_name,
    cast(location_dest_usage as string) as dest_location_usage,
    cast(location_dest_warehouse_id as bigint) as dest_warehouse_id,
    trim(cast(location_dest_warehouse_name as string)) as dest_warehouse_name,
    cast(sale_line_id as bigint) as sale_order_line_id,
    cast(purchase_line_id as bigint) as purchase_order_line_id,
    trim(cast(origin as string)) as origin,
    cast(state as string) as move_state,
    cast(date as timestamp) as move_at,
    cast(date as date) as move_date,
    cast(date_deadline as timestamp) as deadline_at,
    cast(quantity as double) as done_qty,
    cast(product_uom_qty as double) as demand_qty,
    cast(product_qty as double) as product_qty,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'stock_move') }}
where cast(state as string) = 'done'
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
