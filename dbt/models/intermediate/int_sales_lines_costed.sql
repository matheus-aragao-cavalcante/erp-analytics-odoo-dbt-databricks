with lines as (
    select * from {{ ref('stg_odoo__sale_order_lines') }}
),

orders as (
    select * from {{ ref('stg_odoo__sale_orders') }}
),

cost_history as (
    select * from {{ ref('int_product_cost_history') }}
),

current_products as (
    select
        product_id,
        standard_price
    from {{ ref('stg_odoo__products') }}
),

joined as (
    select
        lines.sale_order_line_id,
        lines.sale_order_id,
        orders.order_name,
        orders.customer_id,
        lines.product_id,
        orders.warehouse_id,
        orders.warehouse_name,
        orders.order_at,
        orders.order_date,
        orders.order_state,
        cast(orders.order_state = 'cancel' as boolean) as is_cancelled,
        lines.ordered_qty,
        cast(
            case
                when orders.order_state = 'cancel' then 0.0
                else lines.delivered_qty
            end as double
        ) as delivered_qty,
        lines.unit_price,
        lines.discount_pct,
        lines.line_subtotal as ordered_amount,
        -- Prefer historical cost valid on the exact order timestamp; fall back to current cost
        -- only if an order predates the earliest captured product version (e.g., initial live extract).
        cast(coalesce(cost_history.standard_price, current_products.standard_price) as decimal(18, 2)) as unit_cost,
        cast(
            case
                when lines.updated_at >= orders.updated_at then lines.updated_at
                else orders.updated_at
            end as timestamp
        ) as updated_at
    from lines
    inner join orders
        on lines.sale_order_id = orders.sale_order_id
    left join cost_history
        on lines.product_id = cost_history.product_id
        and orders.order_at >= cost_history.valid_from
        and orders.order_at < cost_history.valid_to
    left join current_products
        on lines.product_id = current_products.product_id
),

calculated as (
    select
        sale_order_line_id,
        sale_order_id,
        order_name,
        customer_id,
        product_id,
        warehouse_id,
        warehouse_name,
        order_at,
        order_date,
        order_state,
        is_cancelled,
        ordered_qty,
        delivered_qty,
        unit_price,
        discount_pct,
        unit_cost,
        ordered_amount,
        cast(round(cast(unit_price as double) * delivered_qty, 2) as decimal(18, 2)) as gross_amount,
        cast(
            round(
                cast(unit_price as double)
                * (1.0 - coalesce(discount_pct, 0.0) / 100.0)
                * delivered_qty,
                2
            ) as decimal(18, 2)
        ) as net_revenue,
        cast(round(cast(unit_cost as double) * delivered_qty, 2) as decimal(18, 2)) as cogs,
        updated_at
    from joined
)

select
    sale_order_line_id,
    sale_order_id,
    order_name,
    customer_id,
    product_id,
    warehouse_id,
    warehouse_name,
    order_at,
    order_date,
    order_state,
    is_cancelled,
    ordered_qty,
    delivered_qty,
    unit_price,
    discount_pct,
    unit_cost,
    ordered_amount,
    gross_amount,
    cast(gross_amount - net_revenue as decimal(18, 2)) as discount_amount,
    net_revenue,
    cogs,
    cast(net_revenue - cogs as decimal(18, 2)) as gross_margin,
    cast(
        case
            when net_revenue > 0
                then cast(net_revenue - cogs as double) / cast(net_revenue as double)
            else null
        end as double
    ) as gross_margin_pct,
    updated_at
from calculated
