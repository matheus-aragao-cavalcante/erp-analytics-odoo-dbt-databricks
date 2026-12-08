with version_changes as (
    select
        product_id,
        sku,
        standard_price,
        list_price,
        updated_at,
        lag(standard_price) over (
            partition by product_id
            order by updated_at asc
        ) as prev_standard_price,
        lag(list_price) over (
            partition by product_id
            order by updated_at asc
        ) as prev_list_price
    from {{ ref('stg_odoo__product_versions') }}
),

effective_versions as (
    select
        product_id,
        sku,
        standard_price,
        list_price,
        updated_at as valid_from
    from version_changes
    where prev_standard_price is null
        or standard_price != prev_standard_price
        or list_price != prev_list_price
),

with_windows as (
    select
        product_id,
        sku,
        standard_price,
        list_price,
        valid_from,
        lead(valid_from) over (
            partition by product_id
            order by valid_from asc
        ) as next_valid_from
    from effective_versions
)

select
    cast({{ dbt_utils.generate_surrogate_key(['product_id', 'valid_from']) }} as string) as product_cost_version_key,
    cast(product_id as bigint) as product_id,
    cast(sku as string) as sku,
    cast(standard_price as decimal(18, 2)) as standard_price,
    cast(list_price as decimal(18, 2)) as list_price,
    cast(valid_from as timestamp) as valid_from,
    cast(coalesce(next_valid_from, cast('9999-12-31 23:59:59' as timestamp)) as timestamp) as valid_to,
    cast(next_valid_from is null as boolean) as is_current_cost
from with_windows
