with moves as (
    select * from {{ ref('stg_odoo__stock_moves') }}
),

-- Unpivot each completed stock move into internal warehouse inflow (+) and outflow (-) legs
-- so inter-warehouse transfers properly debit the source warehouse and credit the destination warehouse.
legs as (
    select
        product_id,
        dest_warehouse_id as warehouse_id,
        dest_warehouse_name as warehouse_name,
        move_date,
        cast(done_qty as double) as signed_qty,
        case
            when source_location_usage = 'supplier' then 'receipt'
            when source_location_usage = 'internal' then 'transfer_in'
            when source_location_usage = 'customer' then 'customer_return'
            else 'adjustment_in'
        end as movement_type
    from moves
    where dest_location_usage = 'internal'
        and dest_warehouse_id is not null

    union all

    select
        product_id,
        source_warehouse_id as warehouse_id,
        source_warehouse_name as warehouse_name,
        move_date,
        cast(-done_qty as double) as signed_qty,
        case
            when dest_location_usage = 'customer' then 'delivery'
            when dest_location_usage = 'internal' then 'transfer_out'
            when dest_location_usage = 'supplier' then 'vendor_return'
            else 'adjustment_out'
        end as movement_type
    from moves
    where source_location_usage = 'internal'
        and source_warehouse_id is not null
),

daily as (
    select
        product_id,
        warehouse_id,
        max(warehouse_name) as warehouse_name,
        move_date,
        sum(signed_qty) as net_qty_change,
        sum(case when movement_type = 'receipt' then signed_qty else 0.0 end) as receipt_qty,
        sum(case when movement_type = 'delivery' then -signed_qty else 0.0 end) as delivery_qty,
        sum(case when movement_type in ('transfer_in', 'transfer_out') then signed_qty else 0.0 end) as transfer_net_qty,
        sum(case when movement_type in ('adjustment_in', 'adjustment_out') then signed_qty else 0.0 end) as adjustment_net_qty
    from legs
    group by
        product_id,
        warehouse_id,
        move_date
)

select
    cast({{ dbt_utils.generate_surrogate_key(['product_id', 'warehouse_id', 'move_date']) }} as string) as inventory_movement_key,
    cast(product_id as bigint) as product_id,
    cast(warehouse_id as bigint) as warehouse_id,
    cast(warehouse_name as string) as warehouse_name,
    cast(move_date as date) as move_date,
    cast(net_qty_change as double) as net_qty_change,
    cast(receipt_qty as double) as receipt_qty,
    cast(delivery_qty as double) as delivery_qty,
    cast(transfer_net_qty as double) as transfer_net_qty,
    cast(adjustment_net_qty as double) as adjustment_net_qty
from daily
