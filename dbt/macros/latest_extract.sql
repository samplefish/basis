{#
  Keep one raw row per key: the most recently extracted one.

  Raw tables hold one row per file per partition day, so the same entity shows up once per
  day it was pulled (e.g. a ticker's company facts snapshot every day, or overlapping
  price windows). The newest extraction is the most current one, so it wins.

  Relies on the envelope every extractor writes: data:_meta.extracted_at (see include/common/storage.py).

  Usage, at the end of a select from a raw table:
      {{ latest_extract('ticker') }}
      {{ latest_extract('ticker, price_date') }}   -- after exploding payload rows
#}
{% macro latest_extract(key) -%}
    qualify row_number() over (
        partition by {{ key }}
        order by data:_meta.extracted_at::timestamp desc, loaded_at desc
    ) = 1
{%- endmacro %}
