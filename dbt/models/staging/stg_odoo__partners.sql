with source_deduped as (
    select
        cast(id as bigint) as partner_id,
        trim(cast(name as string)) as partner_name,
        nullif(trim(cast(ref as string)), '') as partner_ref,
        nullif(upper(trim(cast(vat as string))), '') as vat,
        coalesce(nullif(trim(cast(city as string)), ''), 'Unknown') as city,
        cast(country_id as bigint) as country_id,
        trim(cast(country_name as string)) as country_name,
        cast(state_id as bigint) as state_id,
        trim(cast(state_name as string)) as state_name,
        cast(parent_id as bigint) as parent_partner_id,
        coalesce(cast(is_company as boolean), false) as is_company,
        coalesce(cast(active as boolean), true) as is_active,
        coalesce(cast(customer_rank as bigint), 0) as customer_rank,
        coalesce(cast(supplier_rank as bigint), 0) as supplier_rank,
        cast(create_date as timestamp) as created_at,
        cast(write_date as timestamp) as updated_at,
        cast(_extracted_at as timestamp) as _extracted_at,
        cast(_batch_id as string) as _batch_id
    from {{ source('odoo', 'res_partner') }}
    qualify row_number() over (
        partition by id
        order by write_date desc, _extracted_at desc, _batch_id desc
    ) = 1
),

with_canonical as (
    select
        partner_id,
        partner_name,
        partner_ref,
        vat,
        cast(
            case
                when vat is not null
                    then min(partner_id) over (partition by vat)
                else partner_id
            end as bigint
        ) as canonical_partner_id,
        city,
        country_id,
        country_name,
        state_id,
        state_name,
        parent_partner_id,
        is_company,
        is_active,
        customer_rank,
        supplier_rank,
        cast(customer_rank > 0 as boolean) as is_customer,
        cast(supplier_rank > 0 as boolean) as is_vendor,
        -- Only the known 'segment:' prefixes map to a segment; any other ref (live Odoo refs can
        -- contain colons for unrelated reasons) leaves the customer in 'unknown'.
        cast(
            case
                when customer_rank > 0
                    and partner_ref like '%:%'
                    and lower(trim({{ dbt.split_part('partner_ref', "':'", 1) }}))
                    in ('supermarket', 'convenience', 'restaurant', 'institutional')
                    then lower(trim({{ dbt.split_part('partner_ref', "':'", 1) }}))
                when customer_rank > 0
                    then 'unknown'
                else null
            end as string
        ) as customer_segment,
        created_at,
        updated_at,
        _extracted_at,
        _batch_id
    from source_deduped
)

select
    partner_id,
    canonical_partner_id,
    cast(partner_id != canonical_partner_id as boolean) as is_duplicate_vat,
    partner_name,
    partner_ref,
    vat,
    customer_segment,
    city,
    country_id,
    country_name,
    state_id,
    state_name,
    parent_partner_id,
    is_company,
    is_active,
    customer_rank,
    supplier_rank,
    is_customer,
    is_vendor,
    created_at,
    updated_at,
    _extracted_at,
    _batch_id
from with_canonical
