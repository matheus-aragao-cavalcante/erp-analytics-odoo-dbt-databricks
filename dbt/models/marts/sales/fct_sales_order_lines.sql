{{
    config(
        materialized='incremental',
        unique_key='sale_order_line_id',
        incremental_strategy=('merge' if target.type == 'databricks' else 'delete+insert'),
        on_schema_change='append_new_columns'
    )
}}

{% set lookback_hours = var('incremental_lookback_hours', 24) | int %}

with costed_lines as (
    select *
    from {{ ref('int_sales_lines_costed') }}
    {% if is_incremental() %}
        -- Reprocess a lookback window (var incremental_lookback_hours) behind the current max(updated_at):
        -- the extractor's ten-minute overlap lands late-committed rows whose write_date is older
        -- than the mart's maximum. Older corrections need --full-refresh.
        where updated_at >= (
            select
                {{ dbt.dateadd(
                    'hour',
                    -lookback_hours,
                    "coalesce(max(updated_at), cast('1900-01-01 00:00:00' as timestamp))"
                ) }}
            from {{ this }}
        )
    {% endif %}
)

select
    cast(sale_order_line_id as bigint) as sale_order_line_id,
    cast(sale_order_id as bigint) as sale_order_id,
    cast(order_name as string) as order_name,
    cast(customer_id as bigint) as customer_id,
    cast(product_id as bigint) as product_id,
    cast(warehouse_id as bigint) as warehouse_id,
    cast(warehouse_name as string) as warehouse_name,
    cast(order_date as date) as order_date,
    cast(order_state as string) as order_state,
    cast(is_cancelled as boolean) as is_cancelled,
    cast(ordered_qty as double) as ordered_qty,
    cast(delivered_qty as double) as delivered_qty,
    cast(unit_price as decimal(18, 2)) as unit_price,
    cast(discount_pct as double) as discount_pct,
    cast(unit_cost as decimal(18, 2)) as unit_cost,
    cast(ordered_amount as decimal(18, 2)) as ordered_amount,
    cast(gross_amount as decimal(18, 2)) as gross_amount,
    cast(discount_amount as decimal(18, 2)) as discount_amount,
    cast(net_revenue as decimal(18, 2)) as net_revenue,
    cast(cogs as decimal(18, 2)) as cogs,
    cast(gross_margin as decimal(18, 2)) as gross_margin,
    cast(gross_margin_pct as double) as gross_margin_pct,
    cast(updated_at as timestamp) as updated_at
from costed_lines
