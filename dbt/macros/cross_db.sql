{% macro day_of_week_iso(date_expr) %}
    {{ return(adapter.dispatch('day_of_week_iso', 'erp_analytics')(date_expr)) }}
{% endmacro %}


{% macro databricks__day_of_week_iso(date_expr) %}
    cast(weekday({{ date_expr }}) + 1 as int)
{% endmacro %}


{% macro default__day_of_week_iso(date_expr) %}
    cast(case when dayofweek({{ date_expr }}) = 0 then 7 else dayofweek({{ date_expr }}) end as int)
{% endmacro %}
