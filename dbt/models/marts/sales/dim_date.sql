with spine as (
    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="cast('2024-01-01' as date)",
        end_date="cast('2027-06-01' as date)"
    ) }}
),

with_month_start as (
    select
        cast(date_day as date) as date_day,
        cast(extract(year from date_day) as int) as year_number,
        cast(extract(quarter from date_day) as int) as quarter_number,
        cast(extract(month from date_day) as int) as month_number,
        cast(extract(day from date_day) as int) as day_of_month,
        {{ day_of_week_iso('date_day') }} as day_of_week,
        cast({{ dbt.date_trunc('month', 'date_day') }} as date) as month_start_date
    from spine
),

with_next_month as (
    select
        *,
        cast({{ dbt.dateadd('month', 1, 'month_start_date') }} as date) as next_month_start_date
    from with_month_start
),

enriched as (
    select
        date_day,
        year_number,
        quarter_number,
        month_number,
        day_of_month,
        day_of_week,
        month_start_date,
        cast({{ dbt.dateadd('day', -1, 'next_month_start_date') }} as date) as month_end_date
    from with_next_month
)

select
    date_day,
    year_number,
    quarter_number,
    month_number,
    day_of_month,
    day_of_week,
    cast(
        {{ dbt.concat([
            "cast(year_number as string)",
            "'-'",
            "lpad(cast(month_number as string), 2, '0')"
        ]) }} as string
    ) as year_month,
    month_start_date,
    month_end_date,
    cast(
        case month_number
            when 1 then 'January'
            when 2 then 'February'
            when 3 then 'March'
            when 4 then 'April'
            when 5 then 'May'
            when 6 then 'June'
            when 7 then 'July'
            when 8 then 'August'
            when 9 then 'September'
            when 10 then 'October'
            when 11 then 'November'
            when 12 then 'December'
        end as string
    ) as month_name,
    cast(
        case day_of_week
            when 1 then 'Monday'
            when 2 then 'Tuesday'
            when 3 then 'Wednesday'
            when 4 then 'Thursday'
            when 5 then 'Friday'
            when 6 then 'Saturday'
            when 7 then 'Sunday'
        end as string
    ) as day_name,
    cast(day_of_week in (6, 7) as boolean) as is_weekend,
    cast(date_day = month_end_date as boolean) as is_month_end
from enriched
