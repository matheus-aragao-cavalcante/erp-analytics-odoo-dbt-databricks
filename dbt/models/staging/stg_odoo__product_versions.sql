with deduped_versions as (
    select
        cast(id as bigint) as product_id,
        upper(trim(cast(default_code as string))) as sku,
        cast(list_price as decimal(18, 2)) as list_price,
        cast(standard_price as decimal(18, 2)) as standard_price,
        coalesce(cast(active as boolean), true) as is_active,
        cast(create_date as timestamp) as created_at,
        cast(write_date as timestamp) as updated_at,
        cast(_extracted_at as timestamp) as _extracted_at,
        cast(_batch_id as string) as _batch_id
    from {{ source('odoo', 'product_product') }}
    qualify row_number() over (
        partition by id, write_date
        order by _extracted_at desc, _batch_id desc
    ) = 1
)

select
    cast({{ dbt_utils.generate_surrogate_key(['product_id', 'updated_at']) }} as string) as product_version_key,
    product_id,
    sku,
    list_price,
    standard_price,
    is_active,
    created_at,
    updated_at,
    _extracted_at,
    _batch_id
from deduped_versions
