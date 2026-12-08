with products as (
    select * from {{ ref('stg_odoo__products') }}
),

categories as (
    select
        category_id,
        category_name
    from {{ ref('stg_odoo__product_categories') }}
),

sales_lines as (
    select
        product_id,
        order_date,
        order_state,
        net_revenue
    from {{ ref('int_sales_lines_costed') }}
),

anchor as (
    select max(order_date) as max_order_date
    from sales_lines
    where order_state = 'sale'
),

trailing_12m as (
    select
        sales_lines.product_id,
        cast(sum(sales_lines.net_revenue) as decimal(18, 2)) as trailing_12m_revenue
    from sales_lines
    cross join anchor
    where sales_lines.order_state = 'sale'
        and anchor.max_order_date is not null
        and sales_lines.order_date > cast({{ dbt.dateadd('month', -12, 'anchor.max_order_date') }} as date)
        and sales_lines.order_date <= anchor.max_order_date
    group by sales_lines.product_id
),

product_revenue as (
    select
        products.product_id,
        products.sku,
        products.product_name,
        products.category_id,
        coalesce(categories.category_name, products.category_name) as category_name,
        products.uom_name,
        products.list_price as current_list_price,
        products.standard_price as current_standard_price,
        products.is_storable,
        products.is_active,
        cast(coalesce(trailing_12m.trailing_12m_revenue, 0.00) as decimal(18, 2)) as trailing_12m_revenue
    from products
    left join categories
        on products.category_id = categories.category_id
    left join trailing_12m
        on products.product_id = trailing_12m.product_id
),

ranked as (
    select
        *,
        row_number() over (
            order by trailing_12m_revenue desc, product_id asc
        ) as revenue_rank,
        sum(trailing_12m_revenue) over () as total_t12m_revenue,
        coalesce(
            sum(trailing_12m_revenue) over (
                order by trailing_12m_revenue desc, product_id asc
                rows between unbounded preceding and 1 preceding
            ),
            cast(0.00 as decimal(18, 2))
        ) as prev_cum_revenue,
        sum(trailing_12m_revenue) over (
            order by trailing_12m_revenue desc, product_id asc
            rows between unbounded preceding and current row
        ) as cum_revenue
    from product_revenue
),

classified as (
    select
        *,
        coalesce(
            round(
                cast(prev_cum_revenue as double) / nullif(cast(total_t12m_revenue as double), 0.0),
                6
            ),
            1.0
        ) as prev_cum_revenue_share,
        coalesce(
            round(
                cast(cum_revenue as double) / nullif(cast(total_t12m_revenue as double), 0.0),
                6
            ),
            1.0
        ) as cumulative_revenue_share
    from ranked
)

select
    cast(product_id as bigint) as product_id,
    cast(sku as string) as sku,
    cast(product_name as string) as product_name,
    cast(category_id as bigint) as category_id,
    cast(category_name as string) as category_name,
    cast(uom_name as string) as uom_name,
    cast(current_list_price as decimal(18, 2)) as current_list_price,
    cast(current_standard_price as decimal(18, 2)) as current_standard_price,
    cast(is_storable as boolean) as is_storable,
    cast(is_active as boolean) as is_active,
    cast(trailing_12m_revenue as decimal(18, 2)) as trailing_12m_revenue,
    cast(revenue_rank as int) as revenue_rank,
    cast(cumulative_revenue_share as double) as cumulative_revenue_share,
    cast(
        case
            when trailing_12m_revenue <= 0 then 'C'
            when prev_cum_revenue_share < 0.80 then 'A'
            when prev_cum_revenue_share < 0.95 then 'B'
            else 'C'
        end as string
    ) as abc_class
from classified
