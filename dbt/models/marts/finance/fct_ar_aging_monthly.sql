-- Month-end AR aging per customer. Each month is measured at its snapshot_date: the month end for
-- closed months, or the latest extraction date (as_of_date) for the month still in progress, so a
-- mid-month run never ages balances against a future date.
with invoice_versions as (
    select *
    from {{ ref('int_invoice_version_history') }}
    where move_type = 'out_invoice'
        and invoice_state = 'posted'
),

as_of as (
    -- Same anchor as fct_invoices.days_past_due: the latest invoice extraction date.
    select max(as_of_date) as as_of_date
    from {{ ref('int_invoice_settlement') }}
),

bounds as (
    select min(invoice_date) as min_invoice_date
    from invoice_versions
),

month_ends as (
    -- From the first posted customer-invoice month through the month containing as_of_date, so
    -- months with collections but no new invoices still get a snapshot.
    select
        d.date_day as month_end_date,
        d.month_start_date,
        d.year_month,
        cast(
            case
                when d.date_day <= a.as_of_date then d.date_day
                else a.as_of_date
            end as date
        ) as snapshot_date,
        cast(d.date_day <= a.as_of_date as boolean) as is_month_closed
    from {{ ref('dim_date') }} as d
    cross join bounds as b
    cross join as_of as a
    where d.is_month_end
        and b.min_invoice_date is not null
        and a.as_of_date is not null
        and d.month_end_date >= cast({{ dbt.date_trunc('month', 'b.min_invoice_date') }} as date)
        and d.month_start_date <= cast({{ dbt.date_trunc('month', 'a.as_of_date') }} as date)
),

open_as_of_snapshot as (
    select
        m.month_end_date,
        m.month_start_date,
        m.year_month,
        m.snapshot_date,
        m.is_month_closed,
        v.partner_id as customer_id,
        v.invoice_id,
        v.amount_residual,
        cast(
            case
                when v.due_date < m.snapshot_date
                    then {{ dbt.datediff('v.due_date', 'm.snapshot_date', 'day') }}
                else 0
            end as int
        ) as days_past_due
    from month_ends as m
    inner join invoice_versions as v
        on m.snapshot_date >= v.valid_from_date
        and m.snapshot_date < v.valid_to_date
    where v.amount_residual > 0
),

bucketed as (
    select
        month_end_date,
        month_start_date,
        year_month,
        snapshot_date,
        is_month_closed,
        customer_id,
        count(distinct invoice_id) as open_invoice_count,
        sum(case when days_past_due <= 0 then amount_residual else cast(0.00 as decimal(18, 2)) end) as current_amount,
        sum(case when days_past_due between 1 and 30 then amount_residual else cast(0.00 as decimal(18, 2)) end) as days_1_30_amount,
        sum(case when days_past_due between 31 and 60 then amount_residual else cast(0.00 as decimal(18, 2)) end) as days_31_60_amount,
        sum(case when days_past_due between 61 and 90 then amount_residual else cast(0.00 as decimal(18, 2)) end) as days_61_90_amount,
        sum(case when days_past_due >= 91 then amount_residual else cast(0.00 as decimal(18, 2)) end) as days_over_90_amount,
        sum(amount_residual) as total_open_residual
    from open_as_of_snapshot
    group by
        month_end_date,
        month_start_date,
        year_month,
        snapshot_date,
        is_month_closed,
        customer_id
)

select
    cast({{ dbt_utils.generate_surrogate_key(['month_end_date', 'customer_id']) }} as string) as ar_aging_month_key,
    cast(month_end_date as date) as month_end_date,
    cast(month_start_date as date) as month_start_date,
    cast(year_month as string) as year_month,
    cast(snapshot_date as date) as snapshot_date,
    cast(is_month_closed as boolean) as is_month_closed,
    cast(customer_id as bigint) as customer_id,
    cast(open_invoice_count as bigint) as open_invoice_count,
    cast(current_amount as decimal(18, 2)) as current_amount,
    cast(days_1_30_amount as decimal(18, 2)) as days_1_30_amount,
    cast(days_31_60_amount as decimal(18, 2)) as days_31_60_amount,
    cast(days_61_90_amount as decimal(18, 2)) as days_61_90_amount,
    cast(days_over_90_amount as decimal(18, 2)) as days_over_90_amount,
    cast(total_open_residual as decimal(18, 2)) as total_open_residual
from bucketed
