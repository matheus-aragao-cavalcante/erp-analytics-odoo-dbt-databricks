select
    cast(id as bigint) as category_id,
    trim(cast(name as string)) as category_name,
    trim(cast(complete_name as string)) as complete_name,
    cast(parent_id as bigint) as parent_category_id,
    cast(create_date as timestamp) as created_at,
    cast(write_date as timestamp) as updated_at,
    cast(_extracted_at as timestamp) as _extracted_at,
    cast(_batch_id as string) as _batch_id
from {{ source('odoo', 'product_category') }}
qualify row_number() over (
    partition by id
    order by write_date desc, _extracted_at desc, _batch_id desc
) = 1
