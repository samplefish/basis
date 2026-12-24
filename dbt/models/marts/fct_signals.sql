-- The "expected to go up / down" model: one call per stock per trading day, plus how it turned out.
--
-- The rule (classic cross-sectional momentum with a trend filter, kept deliberately simple so
-- it can be explained in one sentence on the site):
--   momentum = total return from 12 months ago to 1 month ago. Skipping the latest month is
--              standard: over a few weeks, stocks tend to partly reverse, which muddies the signal.
--   Rank the watchlist's stocks by momentum each day (ETFs are not ranked).
--   bullish = top third AND price above its 200-day average  -> expected to beat SPY
--   bearish = bottom third AND price below its 200-day average -> expected to lag SPY
--   neutral = everything else (no call)
--
-- Scoring: a call is a hit if the stock's total return over the next N trading days
-- (var signal_horizon_days) beats SPY for bullish, or trails it for bearish. Calls younger than
-- N days have NULL outcome: they are still open.
--
-- No look-ahead: a call on day t uses prices up to t only; outcomes use t+1 .. t+N.

{% set horizon = var('signal_horizon_days') %}

with metrics as (

    select
        m.ticker,
        m.price_date,
        m.total_return_index,
        m.above_ma_200d,
        lag(m.total_return_index, 21)  over (partition by m.ticker order by m.price_date)
            / lag(m.total_return_index, 252) over (partition by m.ticker order by m.price_date) - 1 as momentum_12_1,
        lead(m.total_return_index, {{ horizon }}) over (partition by m.ticker order by m.price_date)
            / m.total_return_index - 1                                                  as forward_return,
        lead(m.price_date, {{ horizon }}) over (partition by m.ticker order by m.price_date) as outcome_date,
        w.asset_type
    from {{ ref('fct_daily_metrics') }} as m
    join {{ ref('watchlist') }} as w using (ticker)

),

spy as (

    select price_date, forward_return as spy_forward_return
    from metrics
    where ticker = 'SPY'

),

ranked as (

    select
        m.*,
        s.spy_forward_return,
        percent_rank() over (partition by m.price_date order by m.momentum_12_1)  as momentum_percentile,
        count(*)       over (partition by m.price_date)                            as stocks_ranked
    from metrics as m
    join spy as s using (price_date)       -- only days SPY traded (the benchmark exists)
    where m.asset_type = 'stock'
      and m.momentum_12_1 is not null
      and m.above_ma_200d is not null

),

called as (

    select
        *,
        case
            when stocks_ranked < 10 then 'neutral'   -- too few stocks with a year of history (early 2000s)
            when momentum_percentile >= 2.0 / 3 and above_ma_200d     then 'bullish'
            when momentum_percentile <= 1.0 / 3 and not above_ma_200d then 'bearish'
            else 'neutral'
        end as signal
    from ranked

)

select
    ticker,
    price_date                                                       as signal_date,
    signal,
    momentum_12_1,
    momentum_percentile,
    above_ma_200d,
    stocks_ranked,
    outcome_date,
    forward_return,
    spy_forward_return,
    forward_return - spy_forward_return                              as forward_excess_return,
    case
        when signal = 'neutral' or forward_return is null or spy_forward_return is null then null
        when signal = 'bullish' then forward_return > spy_forward_return
        when signal = 'bearish' then forward_return < spy_forward_return
    end                                                              as is_hit,
    case when price_date >= date'{{ var("signal_live_since") }}' then 'live' else 'backtest' end as sample,
    -- Last trading day of each ISO week. The scoreboard scores weekly calls: daily calls with a
    -- 20-day horizon overlap so much that counting them all overstates how much evidence there is.
    price_date = max(price_date) over (partition by ticker, date_trunc('week', price_date)) as is_week_end
from called
