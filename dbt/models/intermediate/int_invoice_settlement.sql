with invoices as (
    select * from {{ ref('stg_odoo__invoices') }}
),

versions as (
    select * from {{ ref('stg_odoo__invoice_versions') }}
),

latest_unsettled as (
    select
        invoice_id,
        max(updated_at) as last_unsettled_at
    from versions
    where not (payment_state = 'paid' and invoice_state = 'posted')
    group by invoice_id
),

first_paid as (
    -- First captured version of the current paid streak: a paid version followed by an
    -- unpaid one (un-reconciled, reset, cancelled) no longer dates the settlement.
    select
        versions.invoice_id,
        min(cast(versions.updated_at as date)) as paid_date
    from versions
    left join latest_unsettled
        on versions.invoice_id = latest_unsettled.invoice_id
    where versions.payment_state = 'paid'
        and versions.invoice_state = 'posted'
        and (
            latest_unsettled.last_unsettled_at is null
            or versions.updated_at > latest_unsettled.last_unsettled_at
        )
    group by versions.invoice_id
),

current_paid as (
    -- A paid date only stands while the invoice is still posted and paid: an invoice that was
    -- un-reconciled, reset to draft, or cancelled after payment has no current settlement.
    select
        invoices.invoice_id,
        first_paid.paid_date
    from invoices
    inner join first_paid
        on invoices.invoice_id = first_paid.invoice_id
    where invoices.invoice_state = 'posted'
        and invoices.payment_state = 'paid'
),

as_of as (
    -- Anchor snapshot age to the latest extraction date so days_past_due is deterministic
    -- across synthetic runs and matches today's run date in live daily pipelines.
    select cast(max(_extracted_at) as date) as as_of_date
    from invoices
)

select
    cast(invoices.invoice_id as bigint) as invoice_id,
    cast(current_paid.paid_date as date) as paid_date,
    cast(
        coalesce(
            case
                when invoices.invoice_date is not null and invoices.due_date is not null
                    then {{ dbt.datediff('invoices.invoice_date', 'invoices.due_date', 'day') }}
                else null
            end,
            0
        ) as int
    ) as payment_term_days,
    cast(
        case
            when current_paid.paid_date is not null
                then {{ dbt.datediff('invoices.invoice_date', 'current_paid.paid_date', 'day') }}
            else null
        end as int
    ) as days_to_pay,
    cast(
        case
            when invoices.invoice_state = 'posted'
                and invoices.amount_residual > 0
                and invoices.due_date < as_of.as_of_date
                then {{ dbt.datediff('invoices.due_date', 'as_of.as_of_date', 'day') }}
            else 0
        end as int
    ) as days_past_due,
    cast(
        invoices.invoice_state = 'posted'
        and invoices.amount_residual > 0
        and invoices.due_date < as_of.as_of_date as boolean
    ) as is_overdue,
    cast(invoices.amount_residual as decimal(18, 2)) as open_residual,
    cast(as_of.as_of_date as date) as as_of_date
from invoices
left join current_paid
    on invoices.invoice_id = current_paid.invoice_id
cross join as_of
