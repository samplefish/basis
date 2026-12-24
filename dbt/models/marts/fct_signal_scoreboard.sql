-- How well the signal has done: hit rate and average excess return of its calls, for the
-- backtest and the live period, overall and per calendar year.
--
-- Scored on week-end calls only (see is_week_end in fct_signals), and only calls whose outcome
-- is known. base_rate is the honest comparison: the share of ALL scored stock-weeks that beat
-- SPY (for bullish) or lagged it (for bearish). A bullish hit rate of 55% means little if 54%
-- of stocks beat SPY anyway in that period.

with scored as (

    select *
    from {{ ref('fct_signals') }}
    where is_week_end
      and forward_excess_return is not null

),

periods as (

    select *, 'all' as period from scored
    union all
    select *, cast(year(signal_date) as string) as period from scored

),

base as (

    select
        sample,
        period,
        avg(cast(forward_excess_return > 0 as double))                 as share_beat_spy,
        avg(forward_excess_return)                                      as avg_excess_all
    from periods
    group by sample, period

),

calls as (

    select
        sample,
        period,
        signal,
        count(*)                                        as calls,
        sum(case when is_hit then 1 else 0 end)         as hits,
        avg(cast(is_hit as double))                     as hit_rate,   -- cast: avg of 1.0/0.0 literals would be a DECIMAL
        avg(forward_excess_return)                      as avg_excess_return,
        min(signal_date)                                as first_signal_date,
        max(signal_date)                                as last_signal_date
    from periods
    where signal in ('bullish', 'bearish')
    group by sample, period, signal

)

select
    c.sample,
    c.period,
    c.signal,
    c.calls,
    c.hits,
    c.hit_rate,
    case when c.signal = 'bullish' then b.share_beat_spy else 1 - b.share_beat_spy end  as base_rate,
    c.hit_rate - case when c.signal = 'bullish' then b.share_beat_spy else 1 - b.share_beat_spy end as hit_rate_edge,
    c.avg_excess_return,
    b.avg_excess_all,
    c.first_signal_date,
    c.last_signal_date
from calls as c
join base as b using (sample, period)
