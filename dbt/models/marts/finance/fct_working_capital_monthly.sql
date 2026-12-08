-- Monthly Working Capital & Cash Conversion Cycle (CCC)
-- Each month is measured at snapshot_date = least(month_end_date, as_of_date), where as_of_date is the
-- latest extraction date. Closed months use the month end; the month in progress uses as_of_date.
-- Definitions (days_in_period = days from month_start_date to snapshot_date inclusive):
--   DSO (Days Sales Outstanding)     = (Ending AR / Net Credit Sales in period) * days_in_period
--   DIO (Days Inventory Outstanding) = (Ending Inventory Value / COGS in period) * days_in_period
--   DPO (Days Payable Outstanding)   = (Ending AP / Vendor Purchases in period) * days_in_period
--   CCC (Cash Conversion Cycle)      = DSO + DIO - DPO

with sales_bounds as (
    select
        min(order_date) as min_order_date,
        max(order_date) as max_order_date
    from {{ ref('fct_sales_order_lines') }}
    where order_state = 'sale'
),

as_of as (
    -- Same anchor as fct_invoices.days_past_due: the latest invoice extraction date.
    select max(as_of_date) as as_of_date
    from {{ ref('int_invoice_settlement') }}
),

months as (
    select
        d.month_start_date,
        d.date_day as month_end_date,
        d.year_month,
        cast({{ dbt.datediff('d.month_start_date', 'd.date_day', 'day') }} + 1 as int) as days_in_month,
        cast(
            case
                when d.date_day <= a.as_of_date then d.date_day
                else a.as_of_date
            end as date
        ) as snapshot_date,
        cast(d.date_day <= a.as_of_date as boolean) as is_month_closed
    from {{ ref('dim_date') }} as d
    cross join sales_bounds as b
    cross join as_of as a
    where d.is_month_end
        and b.min_order_date is not null
        and a.as_of_date is not null
        and d.month_start_date >= cast({{ dbt.date_trunc('month', 'b.min_order_date') }} as date)
        and d.month_start_date <= cast({{ dbt.date_trunc('month', 'b.max_order_date') }} as date)
        and d.month_start_date <= a.as_of_date
),

periods as (
    select
        month_start_date,
        month_end_date,
        year_month,
        days_in_month,
        snapshot_date,
        is_month_closed,
        cast({{ dbt.datediff('month_start_date', 'snapshot_date', 'day') }} + 1 as int) as days_in_period
    from months
),

ending_ar_ap as (
    select
        p.month_start_date,
        sum(
            case
                when v.move_type = 'out_invoice' then v.amount_residual
                else cast(0.00 as decimal(18, 2))
            end
        ) as ending_ar,
        sum(
            case
                when v.move_type = 'in_invoice' then v.amount_residual
                else cast(0.00 as decimal(18, 2))
            end
        ) as ending_ap
    from periods as p
    left join {{ ref('int_invoice_version_history') }} as v
        on p.snapshot_date >= v.valid_from_date
        and p.snapshot_date < v.valid_to_date
        and v.invoice_state = 'posted'
    group by p.month_start_date
),

monthly_invoices as (
    select
        cast({{ dbt.date_trunc('month', 'invoice_date') }} as date) as month_start_date,
        sum(
            case
                when move_type = 'out_invoice' then amount_total
                when move_type = 'out_refund' then -amount_total
                else cast(0.00 as decimal(18, 2))
            end
        ) as monthly_credit_sales,
        sum(
            case
                when move_type = 'in_invoice' then amount_total
                else cast(0.00 as decimal(18, 2))
            end
        ) as monthly_purchases
    from {{ ref('stg_odoo__invoices') }}
    where invoice_state = 'posted'
    group by cast({{ dbt.date_trunc('month', 'invoice_date') }} as date)
),

monthly_cogs as (
    -- Confirmed orders only; draft and sent quotations have no deliveries and no COGS.
    select
        cast({{ dbt.date_trunc('month', 'order_date') }} as date) as month_start_date,
        sum(cogs) as monthly_cogs
    from {{ ref('fct_sales_order_lines') }}
    where order_state = 'sale'
    group by cast({{ dbt.date_trunc('month', 'order_date') }} as date)
),

inventory_dates as (
    select distinct inventory_date
    from {{ ref('fct_inventory_daily') }}
),

valuation_dates as (
    -- Ending inventory is carried forward from the latest daily balance on or before snapshot_date,
    -- since fct_inventory_daily stops at the last stock move. Its grid is dense per product and
    -- warehouse from the first move onward, so every stocked pair has a row on that date.
    select
        p.month_start_date,
        max(d.inventory_date) as valuation_date
    from periods as p
    inner join inventory_dates as d
        on d.inventory_date <= p.snapshot_date
    group by p.month_start_date
),

ending_inventory as (
    select
        v.month_start_date,
        sum(i.inventory_value) as ending_inventory_value
    from valuation_dates as v
    inner join {{ ref('fct_inventory_daily') }} as i
        on i.inventory_date = v.valuation_date
    group by v.month_start_date
),

assembled as (
    select
        p.month_start_date,
        p.month_end_date,
        p.year_month,
        p.days_in_month,
        p.snapshot_date,
        p.is_month_closed,
        p.days_in_period,
        coalesce(ar_ap.ending_ar, cast(0.00 as decimal(18, 2))) as ending_ar,
        coalesce(ar_ap.ending_ap, cast(0.00 as decimal(18, 2))) as ending_ap,
        coalesce(inv.ending_inventory_value, cast(0.00 as decimal(18, 2))) as ending_inventory_value,
        coalesce(mi.monthly_credit_sales, cast(0.00 as decimal(18, 2))) as monthly_credit_sales,
        coalesce(mc.monthly_cogs, cast(0.00 as decimal(18, 2))) as monthly_cogs,
        coalesce(mi.monthly_purchases, cast(0.00 as decimal(18, 2))) as monthly_purchases
    from periods as p
    left join ending_ar_ap as ar_ap
        on p.month_start_date = ar_ap.month_start_date
    left join monthly_invoices as mi
        on p.month_start_date = mi.month_start_date
    left join monthly_cogs as mc
        on p.month_start_date = mc.month_start_date
    left join ending_inventory as inv
        on p.month_start_date = inv.month_start_date
),

metrics as (
    select
        month_start_date,
        month_end_date,
        year_month,
        days_in_month,
        snapshot_date,
        is_month_closed,
        days_in_period,
        ending_ar,
        ending_ap,
        ending_inventory_value,
        monthly_credit_sales,
        monthly_cogs,
        monthly_purchases,
        cast(ending_ar as double) / nullif(cast(monthly_credit_sales as double), 0.0) * cast(days_in_period as double) as dso_days,
        cast(ending_inventory_value as double) / nullif(cast(monthly_cogs as double), 0.0) * cast(days_in_period as double) as dio_days,
        cast(ending_ap as double) / nullif(cast(monthly_purchases as double), 0.0) * cast(days_in_period as double) as dpo_days
    from assembled
)

select
    cast(month_start_date as date) as month_start_date,
    cast(month_end_date as date) as month_end_date,
    cast(year_month as string) as year_month,
    cast(days_in_month as int) as days_in_month,
    cast(snapshot_date as date) as snapshot_date,
    cast(is_month_closed as boolean) as is_month_closed,
    cast(days_in_period as int) as days_in_period,
    cast(ending_ar as decimal(18, 2)) as ending_ar,
    cast(ending_ap as decimal(18, 2)) as ending_ap,
    cast(ending_inventory_value as decimal(18, 2)) as ending_inventory_value,
    cast(monthly_credit_sales as decimal(18, 2)) as monthly_credit_sales,
    cast(monthly_cogs as decimal(18, 2)) as monthly_cogs,
    cast(monthly_purchases as decimal(18, 2)) as monthly_purchases,
    cast(dso_days as double) as dso_days,
    cast(dio_days as double) as dio_days,
    cast(dpo_days as double) as dpo_days,
    cast(dso_days + dio_days - dpo_days as double) as ccc_days
from metrics
