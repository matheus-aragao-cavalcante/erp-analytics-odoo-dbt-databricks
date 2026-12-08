-- Verify that:
--   1. Every row's AR aging buckets sum exactly to total_open_residual.
--   2. The latest month-end total in fct_ar_aging_monthly reconciles to total open_ar_residual in fct_invoices.

with row_checks as (
    select
        cast('row_bucket_sum' as string) as check_name,
        cast(total_open_residual as decimal(18, 2)) as expected_amount,
        cast(
            current_amount
            + days_1_30_amount
            + days_31_60_amount
            + days_61_90_amount
            + days_over_90_amount as decimal(18, 2)
        ) as actual_amount,
        cast(
            (
                current_amount
                + days_1_30_amount
                + days_31_60_amount
                + days_61_90_amount
                + days_over_90_amount
            ) - total_open_residual as decimal(18, 2)
        ) as diff_amount
    from {{ ref('fct_ar_aging_monthly') }}
    where abs(
        (
            current_amount
            + days_1_30_amount
            + days_31_60_amount
            + days_61_90_amount
            + days_over_90_amount
        ) - total_open_residual
    ) > 0.01
),

latest_aging as (
    select
        coalesce(sum(total_open_residual), cast(0.00 as decimal(18, 2))) as aging_total
    from {{ ref('fct_ar_aging_monthly') }}
    where month_end_date = (select max(month_end_date) from {{ ref('fct_ar_aging_monthly') }})
),

current_invoices as (
    select
        coalesce(sum(open_ar_residual), cast(0.00 as decimal(18, 2))) as invoices_total
    from {{ ref('fct_invoices') }}
),

latest_check as (
    select
        cast('latest_month_end_vs_fct_invoices' as string) as check_name,
        cast(i.invoices_total as decimal(18, 2)) as expected_amount,
        cast(a.aging_total as decimal(18, 2)) as actual_amount,
        cast(a.aging_total - i.invoices_total as decimal(18, 2)) as diff_amount
    from latest_aging as a
    cross join current_invoices as i
    where abs(a.aging_total - i.invoices_total) > 0.01
)

select * from row_checks
union all
select * from latest_check
