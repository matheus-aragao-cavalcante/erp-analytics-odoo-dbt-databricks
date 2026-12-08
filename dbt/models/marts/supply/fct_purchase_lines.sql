with po_lines as (
    select * from {{ ref('stg_odoo__purchase_order_lines') }}
),

po_headers as (
    select * from {{ ref('stg_odoo__purchase_orders') }}
),

receipts as (
    select
        purchase_order_line_id,
        min(move_at) as first_receipt_at,
        max(move_at) as last_receipt_at,
        sum(done_qty) as stock_received_qty,
        max(dest_warehouse_id) as warehouse_id,
        max(dest_warehouse_name) as warehouse_name
    from {{ ref('stg_odoo__stock_moves') }}
    -- Only the vendor leg (supplier -> internal) counts as a receipt; with 2/3-step receiving the
    -- internal putaway legs carry the same purchase line and would double count stock_received_qty.
    where purchase_order_line_id is not null
        and source_location_usage = 'supplier'
        and dest_location_usage = 'internal'
    group by purchase_order_line_id
),

joined as (
    select
        pol.purchase_order_line_id,
        pol.purchase_order_id,
        po.order_name,
        po.vendor_id,
        pol.product_id,
        r.warehouse_id,
        r.warehouse_name,
        po.order_state,
        cast(po.order_at as date) as order_date,
        cast(coalesce(po.approved_at, po.order_at) as date) as approved_date,
        cast(coalesce(pol.planned_at, po.planned_at) as date) as planned_date,
        cast(r.last_receipt_at as date) as received_date,
        pol.ordered_qty,
        pol.received_qty,
        coalesce(r.stock_received_qty, 0.0) as stock_received_qty,
        pol.unit_price,
        pol.line_subtotal as line_amount
    from po_lines as pol
    inner join po_headers as po
        on pol.purchase_order_id = po.purchase_order_id
    left join receipts as r
        on pol.purchase_order_line_id = r.purchase_order_line_id
)

select
    cast(purchase_order_line_id as bigint) as purchase_order_line_id,
    cast(purchase_order_id as bigint) as purchase_order_id,
    cast(order_name as string) as order_name,
    cast(vendor_id as bigint) as vendor_id,
    cast(product_id as bigint) as product_id,
    cast(warehouse_id as bigint) as warehouse_id,
    cast(warehouse_name as string) as warehouse_name,
    cast(order_state as string) as order_state,
    order_date,
    approved_date,
    planned_date,
    received_date,
    cast(ordered_qty as double) as ordered_qty,
    cast(received_qty as double) as received_qty,
    cast(stock_received_qty as double) as stock_received_qty,
    cast(unit_price as decimal(18, 2)) as unit_price,
    cast(line_amount as decimal(18, 2)) as line_amount,
    cast(
        case
            when received_date is not null
                then {{ dbt.datediff('approved_date', 'received_date', 'day') }}
            else null
        end as int
    ) as lead_time_days,
    cast(
        case
            when planned_date is not null
                then {{ dbt.datediff('approved_date', 'planned_date', 'day') }}
            else null
        end as int
    ) as planned_lead_time_days,
    cast(
        case
            when received_date is not null and planned_date is not null
                then {{ dbt.datediff('planned_date', 'received_date', 'day') }}
            else null
        end as int
    ) as delay_days,
    cast(
        case
            when received_date is not null and planned_date is not null
                then received_date <= planned_date
            else null
        end as boolean
    ) as is_on_time,
    cast(
        case
            when ordered_qty <= 0.0 then null
            when received_qty >= ordered_qty then 1.0
            when received_qty <= 0.0 then 0.0
            else cast(received_qty as double) / cast(ordered_qty as double)
        end as double
    ) as fill_rate,
    cast(received_qty >= ordered_qty as boolean) as is_full_delivery
from joined
