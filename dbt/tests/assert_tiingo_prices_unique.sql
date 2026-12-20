-- Singular test: returns rows only if latest_extract failed to dedupe, i.e. a ticker has two
-- rows for the same trading day. Zero rows = pass. (dbt has no built-in multi-column unique
-- test without the dbt_utils package; this avoids adding a package for one check.)
select ticker, price_date, count(*) as n
from {{ ref('stg_tiingo__daily_prices') }}
group by ticker, price_date
having count(*) > 1
