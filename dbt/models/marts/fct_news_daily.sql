-- Article count per ticker per UTC day, with zero-filled days, plus the trailing 30-day
-- average to spot unusual news activity.
--
-- The calendar comes from the news itself (first to last published day), crossed with the
-- watchlist, so a quiet day is a 0 row rather than a missing one; otherwise "average articles
-- per day" would only average the busy days.

with news as (

    select ticker, published_date, count(*) as articles
    from {{ ref('stg_finnhub__company_news') }}
    group by ticker, published_date

),

calendar as (

    select explode(sequence(min(published_date), max(published_date), interval 1 day)) as news_date
    from news

),

grid as (

    select w.ticker, c.news_date
    from {{ ref('watchlist') }} as w
    cross join calendar as c

)

select
    g.ticker,
    g.news_date,
    coalesce(n.articles, 0)                                                 as articles,
    avg(coalesce(n.articles, 0)) over (
        partition by g.ticker order by g.news_date rows between 30 preceding and 1 preceding
    )                                                                       as avg_articles_prior_30d,
    count(*) over (
        partition by g.ticker order by g.news_date rows between 30 preceding and 1 preceding
    )                                                                       as days_in_baseline
from grid as g
left join news as n
    on n.ticker = g.ticker and n.published_date = g.news_date
