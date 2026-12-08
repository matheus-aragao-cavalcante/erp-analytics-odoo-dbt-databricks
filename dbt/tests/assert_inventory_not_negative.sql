{{ config(severity='warn') }}

-- Warn if any product/warehouse daily balance drops below zero beyond floating-point tolerance.

select
    inventory_day_key,
    product_id,
    warehouse_id,
    inventory_date,
    on_hand_qty
from {{ ref('fct_inventory_daily') }}
where on_hand_qty < -0.001
