-- Vendors are partners with a supplier rank plus any partner referenced by a purchase order or
-- vendor bill: live Odoo can leave supplier_rank at 0 for such contacts.
with referenced_vendors as (
    select vendor_id as partner_id
    from {{ ref('stg_odoo__purchase_orders') }}

    union

    select partner_id
    from {{ ref('stg_odoo__invoices') }}
    where move_type = 'in_invoice'
),

vendors as (
    select partners.*
    from {{ ref('stg_odoo__partners') }} as partners
    where partners.is_vendor
        or partners.partner_id in (select partner_id from referenced_vendors)
),

-- Only the vendor leg (supplier -> internal) counts as a receipt; with 2/3-step receiving the
-- internal putaway legs carry the same purchase line and would double count.
receipts as (
    select
        purchase_order_line_id,
        max(move_at) as last_receipt_at
    from {{ ref('stg_odoo__stock_moves') }}
    where purchase_order_line_id is not null
        and source_location_usage = 'supplier'
        and dest_location_usage = 'internal'
    group by purchase_order_line_id
),

po_line_metrics as (
    select
        po.vendor_id,
        po.purchase_order_id,
        pol.purchase_order_line_id,
        pol.line_subtotal as line_amount,
        cast(coalesce(po.approved_at, po.order_at) as date) as approved_date,
        cast(coalesce(pol.planned_at, po.planned_at) as date) as planned_date,
        cast(r.last_receipt_at as date) as received_date,
        case
            when pol.ordered_qty <= 0.0 then null
            when pol.received_qty >= pol.ordered_qty then 1.0
            when pol.received_qty <= 0.0 then 0.0
            else cast(pol.received_qty as double) / cast(pol.ordered_qty as double)
        end as fill_rate
    from {{ ref('stg_odoo__purchase_order_lines') }} as pol
    inner join {{ ref('stg_odoo__purchase_orders') }} as po
        on pol.purchase_order_id = po.purchase_order_id
    left join receipts as r
        on pol.purchase_order_line_id = r.purchase_order_line_id
    -- Confirmed purchase orders only (Odoo 17/18 'done' is normalized to 'purchase' in staging);
    -- draft, sent, and to-approve RFQs would inflate counts and spend and drag fill rate to zero.
    where po.order_state = 'purchase'
),

vendor_agg as (
    select
        vendor_id,
        count(distinct purchase_order_id) as purchase_order_count,
        count(*) as purchase_line_count,
        sum(line_amount) as total_purchase_spend,
        avg(
            case
                when received_date is not null
                    then cast({{ dbt.datediff('approved_date', 'received_date', 'day') }} as double)
                else null
            end
        ) as avg_lead_time_days,
        avg(
            case
                when received_date is not null and planned_date is not null
                    then case when received_date <= planned_date then 1.0 else 0.0 end
                else null
            end
        ) as on_time_rate,
        avg(fill_rate) as avg_fill_rate
    from po_line_metrics
    group by vendor_id
)

select
    cast(v.partner_id as bigint) as vendor_id,
    cast(v.partner_name as string) as vendor_name,
    cast(v.partner_ref as string) as vendor_ref,
    cast(v.vat as string) as vat,
    cast(v.city as string) as city,
    cast(v.country_name as string) as country_name,
    cast(v.is_active as boolean) as is_active,
    cast(coalesce(a.purchase_order_count, 0) as bigint) as purchase_order_count,
    cast(coalesce(a.purchase_line_count, 0) as bigint) as purchase_line_count,
    cast(coalesce(a.total_purchase_spend, 0.00) as decimal(18, 2)) as total_purchase_spend,
    cast(a.avg_lead_time_days as double) as avg_lead_time_days,
    cast(a.on_time_rate as double) as on_time_rate,
    cast(a.avg_fill_rate as double) as avg_fill_rate
from vendors as v
left join vendor_agg as a
    on v.partner_id = a.vendor_id
