-- One row per (ticker, article). The grain is the pair, not the article: one article can be
-- returned for several watchlist tickers (e.g. a piece on both AAPL and MSFT), and "which
-- company was this news fetched for" is what later joins to prices need.
--
-- The same article can also arrive in more than one file (a day re-run, or Finnhub listing it
-- under neighbouring days), so latest_extract keeps one copy per pair.

with files as (

    select data, ticker, loaded_at
    from {{ source('finnhub', 'finnhub_company_news') }}

),

articles as (

    select
        files.data,
        files.loaded_at,
        files.ticker,
        article.value                                        as article,
        article.value:id::bigint                             as article_id
    from files,
        lateral variant_explode(files.data:payload) as article

)

select
    ticker,
    article_id,
    timestamp_seconds(article:datetime::bigint)              as published_at,   -- UTC; Finnhub sends Unix seconds
    to_date(timestamp_seconds(article:datetime::bigint))     as published_date,
    article:headline::string                                 as headline,
    article:summary::string                                  as summary,
    article:source::string                                   as source,         -- publisher, e.g. Yahoo, MarketWatch
    article:category::string                                 as category,
    article:related::string                                  as related_tickers, -- Finnhub's comma-separated tag list
    article:url::string                                      as url,
    data:_meta.extracted_at::timestamp                       as extracted_at,
    loaded_at
from articles
{{ latest_extract('ticker, article_id') }}
