{{
    config(
        materialized='incremental',
        unique_key='invoice_id',
        incremental_strategy=('merge' if target.type == 'databricks' else 'delete+insert'),
        on_schema_change='append_new_columns'
    )
}}

{% set lookback_hours = var('incremental_lookback_hours', 24) | int %}

with invoices as (
    select *
    from {{ ref('stg_odoo__invoices') }}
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
            -- Reprocess still-open posted documents even when source write_date did not change
            -- so days_past_due and is_overdue refresh against the latest extraction as-of date.
            or (invoice_state = 'posted' and amount_residual > 0)
    {% endif %}
),

settlement as (
    select * from {{ ref('int_invoice_settlement') }}
)

select
    cast(invoices.invoice_id as bigint) as invoice_id,
    cast(invoices.invoice_number as string) as invoice_number,
    cast(invoices.partner_id as bigint) as partner_id,
    cast(invoices.move_type as string) as move_type,
    cast(invoices.invoice_state as string) as invoice_state,
    cast(invoices.payment_state as string) as payment_state,
    cast(invoices.invoice_origin as string) as invoice_origin,
    cast(invoices.reversed_invoice_id as bigint) as reversed_invoice_id,
    cast(invoices.invoice_date as date) as invoice_date,
    cast(invoices.due_date as date) as due_date,
    cast(settlement.paid_date as date) as paid_date,
    cast(settlement.payment_term_days as int) as payment_term_days,
    cast(invoices.amount_untaxed as decimal(18, 2)) as amount_untaxed,
    cast(invoices.amount_tax as decimal(18, 2)) as amount_tax,
    cast(invoices.amount_total as decimal(18, 2)) as amount_total,
    cast(
        case
            when invoices.move_type = 'out_invoice' then invoices.amount_total
            when invoices.move_type = 'out_refund' then -invoices.amount_total
            else cast(0.00 as decimal(18, 2))
        end as decimal(18, 2)
    ) as signed_ar_amount,
    cast(invoices.amount_residual as decimal(18, 2)) as amount_residual,
    cast(
        case
            when invoices.move_type = 'out_invoice' and invoices.invoice_state = 'posted'
                then invoices.amount_residual
            else cast(0.00 as decimal(18, 2))
        end as decimal(18, 2)
    ) as open_ar_residual,
    cast(
        case
            when invoices.move_type = 'in_invoice' and invoices.invoice_state = 'posted'
                then invoices.amount_residual
            else cast(0.00 as decimal(18, 2))
        end as decimal(18, 2)
    ) as open_ap_residual,
    cast(settlement.days_to_pay as int) as days_to_pay,
    cast(coalesce(settlement.days_past_due, 0) as int) as days_past_due,
    cast(coalesce(settlement.is_overdue, false) as boolean) as is_overdue,
    cast(invoices.updated_at as timestamp) as updated_at
from invoices
left join settlement
    on invoices.invoice_id = settlement.invoice_id
