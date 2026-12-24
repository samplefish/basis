-- Daily returns and cumulative indexes per ticker, computed from raw close + splits + dividends.
--
-- Why not use Tiingo's adj_close: it is only as current as the file it came from. The history
-- pull and the daily pulls were extracted at different times, so after a split the newer rows'
-- adj_close is on the post-split basis and the older rows' is not. Returns computed from one
-- day to the next don't have that problem.
--
-- For day t (split_factor and dividend both take effect on their ex-date t):
--   price return  = close_t * split_t / close_{t-1} - 1                  (split-adjusted only)
--   total return  = (close_t + dividend_t) * split_t / close_{t-1} - 1   (dividends reinvested)
-- e.g. a 4:1 split: close drops from 400 to 100, split_t = 4, return = 100*4/400 - 1 = 0.
--
-- The indexes chain the returns: index_t = product of (1 + r) up to t, starting at 1.0 on the
-- ticker's first day. Spark has no product() window, so it's exp(sum(ln(1 + r))).
-- Index ratios give any period's return: index_t / index_{t-5} - 1 is the 5-day return.
--
-- A table, not a view (the folder default): three marts read it, and the window over each
-- ticker's whole history should run once per build, not three times.

{{ config(materialized='table') }}

with prices as (

    select
        ticker,
        price_date,
        close,
        volume,
        coalesce(dividend_cash, 0)                                      as dividend_cash,
        coalesce(nullif(split_factor, 0), 1)                            as split_factor,
        lag(close) over (partition by ticker order by price_date)      as prev_close
    from {{ ref('stg_tiingo__daily_prices') }}
    where close > 0

),

returns as (

    select
        *,
        coalesce(close * split_factor / prev_close - 1, 0)                     as price_return_1d,
        coalesce((close + dividend_cash) * split_factor / prev_close - 1, 0)   as total_return_1d
    from prices

)

select
    ticker,
    price_date,
    close,
    volume,
    dividend_cash,
    split_factor,
    price_return_1d,
    total_return_1d,
    exp(sum(ln(1 + price_return_1d)) over w)                            as price_index,
    exp(sum(ln(1 + total_return_1d)) over w)                            as total_return_index,
    -- Volume in today's share terms: a 4:1 split makes later volumes 4x larger, so older
    -- volumes are scaled up by every split after them. Keeps "volume vs average" honest.
    volume * exp(
        coalesce(sum(ln(split_factor)) over (partition by ticker order by price_date
                 rows between 1 following and unbounded following), 0)
    )                                                                   as split_adjusted_volume
from returns
window w as (partition by ticker order by price_date rows between unbounded preceding and current row)
