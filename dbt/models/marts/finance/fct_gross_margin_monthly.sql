with sales_monthly as (
    -- Confirmed orders only: draft and sent quotations would inflate order_count
    -- (their delivered revenue and COGS are already zero).
    select
        cast({{ dbt.date_trunc('month', 'order_date') }} as date) as month_start_date,
        count(distinct sale_order_id) as order_count,
        sum(delivered_qty) as delivered_units,
        sum(gross_amount) as gross_revenue,
        sum(discount_amount) as discount_amount,
        sum(net_revenue) as net_sales_revenue,
        sum(cogs) as cogs
    from {{ ref('fct_sales_order_lines') }}
    where order_state = 'sale'
    group by cast({{ dbt.date_trunc('month', 'order_date') }} as date)
),

credit_notes_monthly as (
    select
        cast({{ dbt.date_trunc('month', 'invoice_date') }} as date) as month_start_date,
        -- Untaxed, like the delivered sales revenue they reduce (amount_total includes taxes on live Odoo).
        sum(amount_untaxed) as credit_notes_amount
    from {{ ref('stg_odoo__invoices') }}
    where move_type = 'out_refund'
        and invoice_state = 'posted'
    group by cast({{ dbt.date_trunc('month', 'invoice_date') }} as date)
),

months as (
    select distinct
        month_start_date,
        month_end_date,
        year_month
    from {{ ref('dim_date') }}
),

combined as (
    select
        m.month_start_date,
        m.month_end_date,
        m.year_month,
        s.order_count,
        s.delivered_units,
        s.gross_revenue,
        s.discount_amount,
        s.net_sales_revenue,
        coalesce(c.credit_notes_amount, cast(0.00 as decimal(18, 2))) as credit_notes_amount,
        cast(s.net_sales_revenue - coalesce(c.credit_notes_amount, cast(0.00 as decimal(18, 2))) as decimal(18, 2)) as net_revenue_after_credits,
        s.cogs
    from sales_monthly as s
    inner join months as m
        on s.month_start_date = m.month_start_date
    left join credit_notes_monthly as c
        on s.month_start_date = c.month_start_date
)

select
    cast(month_start_date as date) as month_start_date,
    cast(month_end_date as date) as month_end_date,
    cast(year_month as string) as year_month,
    cast(order_count as bigint) as order_count,
    cast(delivered_units as double) as delivered_units,
    cast(gross_revenue as decimal(18, 2)) as gross_revenue,
    cast(discount_amount as decimal(18, 2)) as discount_amount,
    cast(net_sales_revenue as decimal(18, 2)) as net_sales_revenue,
    cast(credit_notes_amount as decimal(18, 2)) as credit_notes_amount,
    cast(net_revenue_after_credits as decimal(18, 2)) as net_revenue_after_credits,
    cast(cogs as decimal(18, 2)) as cogs,
    cast(net_revenue_after_credits - cogs as decimal(18, 2)) as gross_margin,
    -- Undefined unless revenue after credits is positive: a month where credits exceed sales
    -- would otherwise produce a misleading ratio.
    cast(
        case
            when net_revenue_after_credits > 0
                then cast(net_revenue_after_credits - cogs as double) / cast(net_revenue_after_credits as double)
            else null
        end as double
    ) as gross_margin_pct,
    cast(
        cast(discount_amount as double)
        / nullif(cast(gross_revenue as double), 0.0) as double
    ) as effective_discount_rate
from combined
