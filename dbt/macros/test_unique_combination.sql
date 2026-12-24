{#
  Generic test: no two rows share the same values in `columns` (a multi-column primary key).
  dbt's built-in `unique` checks one column; dbt_utils has a version of this, but one small
  macro is lighter than adding a package. Zero rows returned = pass.

  Usage, under a model in a .yml file:
      data_tests:
        - unique_combination:
            arguments:
              columns: [ticker, price_date]
#}
{% test unique_combination(model, columns) %}
select {{ columns | join(', ') }}, count(*) as n
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1
{% endtest %}
