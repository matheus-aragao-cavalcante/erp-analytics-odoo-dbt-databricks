{{
    config(
        materialized='incremental',
        unique_key='inventory_day_key',
        incremental_strategy=('merge' if target.type == 'databricks' else 'delete+insert')
    )
}}

{% set lookback_days = var('inventory_lookback_days', 7) | int %}

with movements as (
    select * from {{ ref('int_inventory_movements') }}
),

bounds as (
    select
        min(move_date) as min_move_date,
        max(move_date) as max_move_date
    from movements
),

product_warehouses as (
    select
        product_id,
        warehouse_id,
        max(warehouse_name) as warehouse_name,
        min(move_date) as first_move_date
    from movements
    group by
        product_id,
        warehouse_id
),

calendar as (
    select d.date_day as inventory_date
    from {{ ref('dim_date') }} as d
    cross join bounds as b
    where b.min_move_date is not null
        and d.date_day between b.min_move_date and b.max_move_date
),

-- Each product/warehouse series starts at its own first move (no fabricated zero-stock days
-- before it) and runs to the global last move date.
daily_grid as (
    select
        pw.product_id,
        pw.warehouse_id,
        pw.warehouse_name,
        c.inventory_date,
        coalesce(m.net_qty_change, 0.0) as net_qty_change,
        coalesce(m.receipt_qty, 0.0) as receipt_qty,
        coalesce(m.delivery_qty, 0.0) as delivery_qty,
        coalesce(m.transfer_net_qty, 0.0) as transfer_net_qty,
        coalesce(m.adjustment_net_qty, 0.0) as adjustment_net_qty
    from product_warehouses as pw
    inner join calendar as c
        on c.inventory_date >= pw.first_move_date
    left join movements as m
        on pw.product_id = m.product_id
        and pw.warehouse_id = m.warehouse_id
        and c.inventory_date = m.move_date
),

running as (
    select
        product_id,
        warehouse_id,
        warehouse_name,
        inventory_date,
        net_qty_change,
        receipt_qty,
        delivery_qty,
        transfer_net_qty,
        adjustment_net_qty,
        sum(net_qty_change) over (
            partition by product_id, warehouse_id
            order by inventory_date asc
            rows between unbounded preceding and current row
        ) as on_hand_qty,
        sum(delivery_qty) over (
            partition by product_id, warehouse_id
            order by inventory_date asc
            rows between 27 preceding and current row
        ) as trailing_28d_demand_qty
    from daily_grid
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

valued as (
    select
        r.product_id,
        r.warehouse_id,
        r.warehouse_name,
        r.inventory_date,
        r.net_qty_change,
        r.receipt_qty,
        r.delivery_qty,
        r.transfer_net_qty,
        r.adjustment_net_qty,
        r.on_hand_qty,
        r.trailing_28d_demand_qty,
        r.trailing_28d_demand_qty / 28.0 as avg_daily_demand_28d,
        coalesce(ch.standard_price, cp.standard_price) as unit_cost
    from running as r
    -- End-of-day stock is valued at the cost version active just before the next midnight, so an
    -- intraday cost change applies on its own day. Cost windows are half-open [valid_from, valid_to).
    left join cost_history as ch
        on r.product_id = ch.product_id
        and ch.valid_from < cast({{ dbt.dateadd('day', 1, 'r.inventory_date') }} as timestamp)
        and ch.valid_to >= cast({{ dbt.dateadd('day', 1, 'r.inventory_date') }} as timestamp)
    left join current_products as cp
        on r.product_id = cp.product_id
)

select
    cast({{ dbt_utils.generate_surrogate_key(['product_id', 'warehouse_id', 'inventory_date']) }} as string) as inventory_day_key,
    cast(product_id as bigint) as product_id,
    cast(warehouse_id as bigint) as warehouse_id,
    cast(warehouse_name as string) as warehouse_name,
    cast(inventory_date as date) as inventory_date,
    cast(net_qty_change as double) as net_qty_change,
    cast(receipt_qty as double) as receipt_qty,
    cast(delivery_qty as double) as delivery_qty,
    cast(on_hand_qty as double) as on_hand_qty,
    cast(unit_cost as decimal(18, 2)) as unit_cost,
    cast(round(on_hand_qty * cast(unit_cost as double), 2) as decimal(18, 2)) as inventory_value,
    cast(trailing_28d_demand_qty as double) as trailing_28d_demand_qty,
    cast(avg_daily_demand_28d as double) as avg_daily_demand_28d,
    cast(
        case
            when avg_daily_demand_28d > 0.0
                then on_hand_qty / avg_daily_demand_28d
            else null
        end as double
    ) as days_of_supply,
    cast(on_hand_qty <= 0.0 as boolean) as is_stockout
from valued
{% if is_incremental() %}
    -- Reprocess a rolling lookback window (var inventory_lookback_days, default 7) before
    -- max(inventory_date) so late-arriving stock moves correct recent daily balances;
    -- corrections older than the lookback window require dbt run --full-refresh.
    where inventory_date >= (
        select cast({{ dbt.dateadd('day', -lookback_days, 'max_inventory_date') }} as date)
        from (
            select coalesce(max(inventory_date), cast('1900-01-01' as date)) as max_inventory_date
            from {{ this }}
        ) as watermark
    )
{% endif %}
