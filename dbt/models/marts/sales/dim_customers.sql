-- Customers are partners with a customer rank plus any partner referenced as a customer by a sales
-- order or customer invoice/credit note: live Odoo can leave customer_rank at 0 for such contacts,
-- and the facts' relationships tests need every referenced partner here.
with referenced_customers as (
    select customer_id as partner_id
    from {{ ref('stg_odoo__sale_orders') }}

    union

    select partner_id
    from {{ ref('stg_odoo__invoices') }}
    where move_type in ('out_invoice', 'out_refund')
),

customers as (
    select partners.*
    from {{ ref('stg_odoo__partners') }} as partners
    where partners.is_customer
        or partners.partner_id in (select partner_id from referenced_customers)
),

order_stats as (
    select
        customer_id,
        min(order_date) as first_order_date,
        max(order_date) as last_order_date,
        count(*) as lifetime_orders
    from {{ ref('stg_odoo__sale_orders') }}
    where order_state = 'sale'
    group by customer_id
)

select
    cast(customers.partner_id as bigint) as customer_id,
    cast(customers.canonical_partner_id as bigint) as canonical_customer_id,
    cast(customers.is_duplicate_vat as boolean) as is_duplicate_vat,
    cast(customers.partner_name as string) as customer_name,
    cast(customers.partner_ref as string) as customer_ref,
    cast(customers.vat as string) as vat,
    cast(coalesce(customers.customer_segment, 'unknown') as string) as customer_segment,
    cast(customers.city as string) as city,
    cast(customers.country_name as string) as country_name,
    cast(customers.is_company as boolean) as is_company,
    cast(customers.is_active as boolean) as is_active,
    cast(order_stats.first_order_date as date) as first_order_date,
    cast(order_stats.last_order_date as date) as last_order_date,
    cast(coalesce(order_stats.lifetime_orders, 0) as bigint) as lifetime_orders
from customers
left join order_stats
    on customers.partner_id = order_stats.customer_id
