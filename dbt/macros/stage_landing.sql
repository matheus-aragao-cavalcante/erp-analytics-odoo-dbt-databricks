{% macro stage_landing(landing_dir=none) %}
    {{ return(adapter.dispatch('stage_landing', 'erp_analytics')(landing_dir)) }}
{% endmacro %}


{% macro _odoo_landing_tables() %}
    {{ return([
        'res_partner',
        'product_category',
        'product_product',
        'sale_order',
        'sale_order_line',
        'purchase_order',
        'purchase_order_line',
        'account_move',
        'account_move_line',
        'stock_move',
    ]) }}
{% endmacro %}


{% macro duckdb__stage_landing(landing_dir=none) %}
    {#-
        LANDING_DIR shares the ingestion CLI's meaning: a relative value (default 'data/landing') is
        relative to the repository root. dbt commands run from dbt/, so such a value is prefixed with
        '../'. Absolute paths ('/...', a Windows drive such as 'C:/...', or a URI) are used as given.
        An explicit landing_dir argument is also used as given (relative to dbt/).
    -#}
    {%- set raw_schema = target.schema ~ '_raw' -%}
    {%- if landing_dir is not none -%}
        {%- set base_dir = landing_dir | replace('\\', '/') -%}
    {%- else -%}
        {%- set base_dir = env_var('LANDING_DIR', 'data/landing') | replace('\\', '/') -%}
        {%- set is_absolute = (
            base_dir.startswith('/')
            or (base_dir[1:2] == ':' and base_dir[0:1].isalpha())
            or '://' in base_dir
        ) -%}
        {%- if not is_absolute -%}
            {%- set base_dir = '../' ~ base_dir -%}
        {%- endif -%}
    {%- endif -%}
    {%- set base_dir = base_dir.rstrip('/') -%}
    {%- do run_query('create schema if not exists ' ~ raw_schema) -%}
    {%- for table_name in _odoo_landing_tables() -%}
        {%- set sql -%}
            create or replace view {{ raw_schema }}.{{ table_name }} as
            select *
            from read_parquet('{{ base_dir }}/odoo/{{ table_name }}/*.parquet', union_by_name = true)
        {%- endset -%}
        {%- do run_query(sql) -%}
        {%- do log('Staged DuckDB raw view: ' ~ raw_schema ~ '.' ~ table_name, info=true) -%}
    {%- endfor -%}
{% endmacro %}


{% macro databricks__stage_landing(landing_dir=none) %}
    {%- set catalog = target.catalog -%}
    {%- set raw_schema = target.schema ~ '_raw' -%}
    {%- set volume_root = (
        landing_dir
        if landing_dir is not none
        else '/Volumes/' ~ catalog ~ '/' ~ raw_schema ~ '/landing'
    ).rstrip('/') -%}
    {%- for table_name in _odoo_landing_tables() -%}
        {%- set target_table = catalog ~ '.' ~ raw_schema ~ '.' ~ table_name -%}
        {%- do run_query('CREATE TABLE IF NOT EXISTS ' ~ target_table) -%}
        {%- set copy_sql -%}
            COPY INTO {{ target_table }}
            FROM '{{ volume_root }}/odoo/{{ table_name }}'
            FILEFORMAT = PARQUET
            FORMAT_OPTIONS ('mergeSchema' = 'true')
            COPY_OPTIONS ('mergeSchema' = 'true')
        {%- endset -%}
        {%- do run_query(copy_sql) -%}
        {%- do log('Loaded Databricks raw table via COPY INTO: ' ~ target_table, info=true) -%}
    {%- endfor -%}
{% endmacro %}


{% macro default__stage_landing(landing_dir=none) %}
    {{ exceptions.raise_compiler_error('stage_landing is only implemented for duckdb and databricks adapters.') }}
{% endmacro %}
