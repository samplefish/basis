-- The site's headline cards: short, rule-based statements about the latest data, e.g.
-- "NVDA is up 8.2% this week" or "Model turned bullish on LLY".
--
-- One row per finding, all as of the latest trading day SPY has (as_of_date). Every rule is a
-- CTE below with the same columns, then they're unioned:
--   ticker     NULL for market-wide findings (macro)
--   kind       which rule fired (the site can group or filter on it)
--   direction  up / down / neutral, for the card's arrow
--   score      how unusual it is; the site sorts by it. Roughly "standard deviations from
--              normal": 2 is notable, 4 is rare. Macro context gets a fixed low score.
--   headline / detail  the text, written here so the wording is versioned with the rules
--
-- Rules are thresholds, not statistics tests: they say what happened, not why.

with as_of as (

    select max(price_date) as as_of_date
    from {{ ref('fct_daily_metrics') }}
    where ticker = 'SPY'

),

today as (

    select m.*, t.name, t.asset_type, a.as_of_date
    from {{ ref('fct_daily_metrics') }} as m
    join as_of as a on m.price_date = a.as_of_date
    join {{ ref('dim_ticker') }} as t using (ticker)

),

spy as (

    select * from today where ticker = 'SPY'

),

-- Weekly movers: a 5-day move compared with the ticker's own recent volatility (a 5% week is
-- routine for NVDA, rare for KO). Always shows the week's best and worst, plus anything 2+
-- "weekly standard deviations" out.
movers as (

    select
        t.*,
        abs(t.return_5d) / nullif(t.volatility_21d * sqrt(5.0 / 252), 0)          as z,
        row_number() over (order by t.return_5d desc)                             as rank_up,
        row_number() over (order by t.return_5d asc)                              as rank_down
    from today as t
    where t.ticker <> 'SPY' and t.return_5d is not null

),

f_movers as (

    select
        m.ticker,
        'weekly_move'                                                             as kind,
        case when m.return_5d >= 0 then 'up' else 'down' end                      as direction,
        coalesce(m.z, 0)                                                          as score,
        format_string('%s is %s %.1f%% this week', m.ticker,
            case when m.return_5d >= 0 then 'up' else 'down' end, abs(m.return_5d) * 100) as headline,
        format_string('%s returned %+.1f%% over the last 5 trading days, vs %+.1f%% for the S&P 500 (SPY).',
            m.name, m.return_5d * 100, s.return_5d * 100)                         as detail
    from movers as m
    cross join spy as s
    where (m.rank_up = 1 and m.return_5d > 0.01)
       or (m.rank_down = 1 and m.return_5d < -0.01)
       or (m.z >= 2 and abs(m.return_5d) >= 0.04)

),

f_52w as (

    select
        t.ticker,
        case when t.price_index >= t.high_252d then 'high_52w' else 'low_52w' end as kind,
        case when t.price_index >= t.high_252d then 'up' else 'down' end           as direction,
        2.5                                                                         as score,
        format_string('%s closed at a 52-week %s', t.ticker,
            case when t.price_index >= t.high_252d then 'high' else 'low' end)      as headline,
        format_string('%s is %+.1f%% over the past year, vs %+.1f%% for the S&P 500.',
            t.name, t.return_252d * 100, s.return_252d * 100)                       as detail
    from today as t
    cross join spy as s
    where t.high_252d is not null
      and (t.price_index >= t.high_252d or t.price_index <= t.low_252d)

),

f_volume as (

    select
        t.ticker,
        'volume_spike'                                                              as kind,
        case when t.return_1d >= 0 then 'up' else 'down' end                        as direction,
        t.volume_ratio_50d                                                          as score,
        format_string('Heavy trading in %s: %.1f× normal volume', t.ticker, t.volume_ratio_50d) as headline,
        format_string('%s moved %+.1f%% on the day, on %.1f× its 50-day average volume.',
            t.name, t.return_1d * 100, t.volume_ratio_50d)                          as detail
    from today as t
    where t.volume_ratio_50d >= 2.5

),

-- News: the latest complete UTC day of news (the news DAG runs for the previous day).
news_latest as (

    select n.*, t.name
    from {{ ref('fct_news_daily') }} as n
    join {{ ref('dim_ticker') }} as t using (ticker)
    where n.news_date = (select max(news_date) from {{ ref('fct_news_daily') }})

),

f_news as (

    select
        ticker,
        'news_spike'                                                                as kind,
        'neutral'                                                                   as direction,
        articles / greatest(avg_articles_prior_30d, 1)                              as score,
        format_string('News spike for %s: %d articles on %s', ticker, articles,
            date_format(news_date, 'MMM d'))                                        as headline,
        format_string('About %.0f a day over the previous 30 days. Source: Finnhub company news.',
            avg_articles_prior_30d)                                                 as detail
    from news_latest
    where days_in_baseline >= 14
      and articles >= 10
      and articles >= 3 * avg_articles_prior_30d

),

-- Signal: new calls this week (the call differs from 5 trading days ago).
signals as (

    select
        s.*,
        lag(s.signal, 5) over (partition by s.ticker order by s.signal_date)       as signal_week_ago
    from {{ ref('fct_signals') }} as s

),

backtest as (

    select signal, hit_rate, base_rate, calls
    from {{ ref('fct_signal_scoreboard') }}
    where sample = 'backtest' and period = 'all'

),

f_signal_changes as (

    select
        s.ticker,
        'signal_' || s.signal                                                       as kind,
        case s.signal when 'bullish' then 'up' else 'down' end                      as direction,
        3.0                                                                         as score,
        format_string('Model turned %s on %s', s.signal, s.ticker)                  as headline,
        format_string('%s: expected to %s the S&P 500 over the next %d trading days. In the backtest, %s calls were right %.0f%% of the time (vs %.0f%% by chance, %d calls).',
            case s.signal
                when 'bullish' then 'Top-third 12-month momentum and above its 200-day average'
                else 'Bottom-third 12-month momentum and below its 200-day average' end,
            case s.signal when 'bullish' then 'beat' else 'trail' end,
            {{ var('signal_horizon_days') }},
            s.signal, b.hit_rate * 100, b.base_rate * 100, b.calls)                 as detail
    from signals as s
    join as_of as a on s.signal_date = a.as_of_date
    join backtest as b on b.signal = s.signal
    where s.signal <> 'neutral'
      and s.signal <> coalesce(s.signal_week_ago, 'neutral')

),

f_signal_summary as (

    select
        cast(null as string)                                                        as ticker,
        'signal_summary'                                                            as kind,
        'neutral'                                                                   as direction,
        1.5                                                                         as score,
        format_string('%d bullish and %d bearish calls today',
            count_if(s.signal = 'bullish'), count_if(s.signal = 'bearish'))         as headline,
        concat(
            'Bullish: ', coalesce(nullif(array_join(array_sort(collect_list(case when s.signal = 'bullish' then s.ticker end)), ', '), ''), 'none'),
            '. Bearish: ', coalesce(nullif(array_join(array_sort(collect_list(case when s.signal = 'bearish' then s.ticker end)), ', '), ''), 'none'),
            '.')                                                                    as detail
    from {{ ref('fct_signals') }} as s
    join as_of as a on s.signal_date = a.as_of_date

),

-- Fundamentals: revenue growth speeding up or slowing down in a quarter filed recently.
quarters as (

    select
        q.*,
        lag(q.revenue_yoy) over (partition by q.ticker order by q.period_end)       as prev_revenue_yoy,
        row_number() over (partition by q.ticker order by q.period_end desc)        as recency
    from {{ ref('fct_fundamentals_quarterly') }} as q

),

f_revenue as (

    select
        q.ticker,
        'revenue_growth'                                                            as kind,
        case when q.revenue_yoy > q.prev_revenue_yoy then 'up' else 'down' end      as direction,
        abs(q.revenue_yoy - q.prev_revenue_yoy) * 10                                as score,  -- 20 pts swing = 2
        format_string('%s revenue growth %s to %.0f%% year over year', q.ticker,
            case when q.revenue_yoy > q.prev_revenue_yoy then 'accelerated' else 'slowed' end,
            q.revenue_yoy * 100)                                                    as headline,
        format_string('%s quarter (filed %s), from %.0f%% the quarter before. Source: SEC 10-Q/10-K filings.',
            q.calendar_quarter, date_format(q.filed_date, 'MMM d, yyyy'), q.prev_revenue_yoy * 100) as detail
    from quarters as q
    cross join as_of as a
    where q.recency = 1
      and q.filed_date >= date_sub(a.as_of_date, 100)
      and abs(q.revenue_yoy - q.prev_revenue_yoy) >= 0.05

),

-- Macro context: always present, low score, so they sit at the end of the list.
macro_latest as (

    select
        series_id,
        observation_date,
        value,
        change_yoy,
        value - lag(value, 63) over (partition by series_id order by observation_date) as change_3m,
        row_number() over (partition by series_id order by observation_date desc)       as recency
    from {{ ref('fct_macro_observations') }}
    where series_id in ('T10Y2Y', 'CPIAUCSL', 'UNRATE')

),

f_macro as (

    select
        cast(null as string)                                                        as ticker,
        'macro_' || lower(series_id)                                                as kind,
        'neutral'                                                                   as direction,
        case series_id when 'T10Y2Y' then 1.2 when 'CPIAUCSL' then 1.1 else 1.0 end as score,
        case series_id
            when 'T10Y2Y' then
                format_string('The yield curve is %s: 10-year minus 2-year Treasury at %+.2f pts',
                    case when value < 0 then 'inverted' else 'positive' end, value)
            when 'CPIAUCSL' then
                format_string('Inflation is running at %.1f%% (CPI, %s)', change_yoy * 100,
                    date_format(observation_date, 'MMMM yyyy'))
            when 'UNRATE' then
                format_string('Unemployment is %.1f%% (%s)', value, date_format(observation_date, 'MMMM yyyy'))
        end                                                                         as headline,
        case series_id
            when 'T10Y2Y' then format_string('%+.2f pts over the last 3 months. An inverted curve has preceded most US recessions. Source: FRED.', change_3m)
            when 'CPIAUCSL' then 'Year-over-year change in the Consumer Price Index. Source: FRED (BLS).'
            when 'UNRATE' then 'Source: FRED (BLS).'
        end                                                                         as detail
    from macro_latest
    where recency = 1

),

all_findings as (

    select * from f_movers
    union all select * from f_52w
    union all select * from f_volume
    union all select * from f_news
    union all select * from f_signal_changes
    union all select * from f_signal_summary
    union all select * from f_revenue
    union all select * from f_macro

)

select
    concat_ws(':', kind, coalesce(ticker, 'market'))                                as finding_id,
    a.as_of_date,
    f.ticker,
    f.kind,
    f.direction,
    round(f.score, 3)                                                               as score,
    f.headline,
    f.detail
from all_findings as f
cross join as_of as a
