{#-
    Root-project override of dbt's is_incremental().
    The offline Databricks gate compiles with --no-introspect, where is_incremental() is always false,
    so incremental branches would never reach the SQL check. CI sets --vars '{compile_incremental_branches: true}'
    on a second offline compile to render them. Every other run defers to dbt's built-in macro.
-#}
{% macro is_incremental() %}
    {#- CI-only switch: lets the offline Databricks compile render incremental branches. -#}
    {%- if var('compile_incremental_branches', false) -%}{{ return(true) }}{%- else -%}{{ return(dbt.is_incremental()) }}{%- endif -%}
{% endmacro %}
