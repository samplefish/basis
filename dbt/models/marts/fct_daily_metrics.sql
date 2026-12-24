-- One row per ticker per trading day: trailing returns, 52-week range, moving average, volume
-- and volatility. Everything the findings and the site's ticker pages read about prices.
--
-- Windows count trading days (rows), not calendar days: 5 = a week, 21 = a month,
-- 63 = a quarter, 252 = a year. A ticker's first year has NULL 1-year values, not partial ones.

with base as (

    select * from {{ ref('int_prices__daily_returns') }}

),

windows as (

    select
        ticker,
        price_date,
        close,
        volume,
        split_adjusted_volume,
        price_index,
        total_return_index,
        total_return_1d,

        -- Total-return (dividends included) over trailing windows.
        total_return_index / lag(total_return_index, 5)   over w - 1       as return_5d,
        total_return_index / lag(total_return_index, 21)  over w - 1       as return_21d,
        total_return_index / lag(total_return_index, 63)  over w - 1       as return_63d,
        total_return_index / lag(total_return_index, 252) over w - 1       as return_252d,

        -- 52-week range on the price index (split-adjusted, no dividends: what a chart of the
        -- share price shows). Divide by today's index to get "x% below the high".
        max(price_index) over (partition by ticker order by price_date rows between 251 preceding and current row) as high_252d,
        min(price_index) over (partition by ticker order by price_date rows between 251 preceding and current row) as low_252d,
        avg(price_index) over (partition by ticker order by price_date rows between 199 preceding and current row) as ma_200d,
        count(*)         over (partition by ticker order by price_date rows between 251 preceding and current row) as days_in_252d,

        -- Today's volume vs the 50 days before it (not including today, so a spike doesn't
        -- dilute its own baseline).
        avg(split_adjusted_volume) over (partition by ticker order by price_date rows between 50 preceding and 1 preceding) as avg_volume_50d,

        -- Annualized volatility of daily total returns over the last 21 days.
        stddev_samp(total_return_1d) over (partition by ticker order by price_date rows between 20 preceding and current row) * sqrt(252) as volatility_21d
    from base
    window w as (partition by ticker order by price_date)

)

select
    w.ticker,
    w.price_date,
    w.close,
    w.volume,
    w.price_index,
    w.total_return_index,
    w.total_return_1d                                                        as return_1d,
    w.return_5d,
    w.return_21d,
    w.return_63d,
    w.return_252d,
    -- Excess over the S&P 500 (SPY), same window. Positive = beat the market.
    w.return_5d  - spy.return_5d                                             as excess_return_5d,
    w.return_21d - spy.return_21d                                            as excess_return_21d,
    case when w.days_in_252d = 252 then w.high_252d end                      as high_252d,
    case when w.days_in_252d = 252 then w.low_252d end                       as low_252d,
    case when w.days_in_252d = 252 then w.price_index / w.high_252d - 1 end  as pct_from_high_252d,
    case when w.days_in_252d >= 200 then w.ma_200d end                       as ma_200d,
    case when w.days_in_252d >= 200 then w.price_index > w.ma_200d end       as above_ma_200d,
    w.split_adjusted_volume / nullif(w.avg_volume_50d, 0)                    as volume_ratio_50d,
    w.volatility_21d
from windows as w
left join windows as spy
    on spy.ticker = 'SPY' and spy.price_date = w.price_date
