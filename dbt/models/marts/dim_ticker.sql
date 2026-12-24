-- One row per watchlist ticker: display name, sector, stock vs ETF, and the SEC CIK (NULL for
-- ETFs and anything SEC doesn't list), so marts can join prices, news and filings.

select
    w.ticker,
    w.name,
    w.sector,
    w.asset_type,
    s.cik,
    s.company_name                       as sec_company_name
from {{ ref('watchlist') }} as w
left join {{ ref('stg_sec__company_tickers') }} as s
    on s.ticker = w.ticker
-- SEC lists a few companies under several tickers; one CIK per watchlist ticker is all we need.
qualify row_number() over (partition by w.ticker order by s.cik) = 1
