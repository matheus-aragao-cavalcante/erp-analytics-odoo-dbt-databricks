-- Verify gross margin percentage stays within [-100%, 100%] on both line-level and monthly marts.

select
    cast('fct_sales_order_lines' as string) as model_name,
    cast(sale_order_line_id as string) as record_key,
    gross_margin_pct
from {{ ref('fct_sales_order_lines') }}
where net_revenue > 0
    and (gross_margin_pct < -1.0 or gross_margin_pct > 1.0)

union all

select
    cast('fct_gross_margin_monthly' as string) as model_name,
    year_month as record_key,
    gross_margin_pct
from {{ ref('fct_gross_margin_monthly') }}
where net_revenue_after_credits > 0
    and (gross_margin_pct < -1.0 or gross_margin_pct > 1.0)
