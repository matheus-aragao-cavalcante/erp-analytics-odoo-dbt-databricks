-- Daily version ranges across ALL invoice states. Validity windows must be computed before any
-- state filter: a posted version that is later cancelled or reset to draft has to close on the
-- day of that change. Consumers keep only invoice_state = 'posted' rows when measuring balances.
with daily_versions as (
    select
        invoice_id,
        partner_id,
        move_type,
        invoice_state,
        payment_state,
        invoice_date,
        due_date,
        amount_total,
        amount_residual,
        cast(updated_at as date) as version_date,
        updated_at
    from {{ ref('stg_odoo__invoice_versions') }}
    qualify row_number() over (
        partition by invoice_id, cast(updated_at as date)
        order by updated_at desc
    ) = 1
),

sequenced as (
    select
        invoice_id,
        partner_id,
        move_type,
        invoice_state,
        payment_state,
        invoice_date,
        due_date,
        amount_total,
        amount_residual,
        version_date,
        row_number() over (
            partition by invoice_id
            order by version_date asc
        ) as version_seq,
        lead(version_date) over (
            partition by invoice_id
            order by version_date asc
        ) as next_version_date
    from daily_versions
),

ranged as (
    select
        invoice_id,
        partner_id,
        move_type,
        invoice_state,
        payment_state,
        invoice_date,
        due_date,
        amount_total,
        amount_residual,
        -- The first captured version is backdated to the invoice date (e.g., invoices posted
        -- before the first extraction); later versions start on their own update date.
        cast(
            case
                when version_seq = 1 and invoice_date <= version_date then invoice_date
                else version_date
            end as date
        ) as valid_from_date,
        cast(coalesce(next_version_date, cast('9999-12-31' as date)) as date) as valid_to_date
    from sequenced
)

select
    cast({{ dbt_utils.generate_surrogate_key(['invoice_id', 'valid_from_date']) }} as string) as invoice_version_day_key,
    cast(invoice_id as bigint) as invoice_id,
    cast(partner_id as bigint) as partner_id,
    cast(move_type as string) as move_type,
    cast(invoice_state as string) as invoice_state,
    cast(payment_state as string) as payment_state,
    cast(invoice_date as date) as invoice_date,
    cast(due_date as date) as due_date,
    cast(amount_total as decimal(18, 2)) as amount_total,
    cast(amount_residual as decimal(18, 2)) as amount_residual,
    valid_from_date,
    valid_to_date
from ranged
