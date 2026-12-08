select
    cast(id as bigint) as product_id,
    cast(product_tmpl_id as bigint) as product_template_id,
    trim(cast(name as string)) as product_name,
    upper(trim(cast(default_code as string))) as sku,
    cast(default_code as string) as raw_default_code,
    cast(categ_id as bigint) as category_id,
    trim(cast(categ_name as string)) as category_name,
    cast(uom_id as bigint) as uom_id,
    trim(cast(uom_name as string)) as uom_name,
    cast(list_price as decimal(18, 2)) as list_price,
    cast(standard_price as decimal(18, 2)) as standard_price,
    cast(type as string) as product_type,
    coalesce(cast(is_storable as boolean), cast(type as string) = 'product') as is_storable,
    coalesce(cast(active as boolean), true) as is_active,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'product_product') }}
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
