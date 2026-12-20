-- One row per ticker per trading day, from both Tiingo raw tables.
--
-- Each raw row is a whole file whose payload is a JSON array of daily bars. variant_explode
-- turns that array into one row per bar. The same (ticker, date) appears in several files:
-- overlapping 7-day windows from the daily DAG, plus the history pull. latest_extract keeps the
-- most recently extracted one, so corrections and fresh adjusted values win.

with files as (

    select data, ticker, loaded_at, 'daily' as extract_kind
    from {{ source('tiingo', 'tiingo_daily_prices') }}

    union all

    select data, ticker, loaded_at, 'history' as extract_kind
    from {{ source('tiingo', 'tiingo_daily_prices_history') }}

),

bars as (

    select
        files.data,
        files.loaded_at,
        files.extract_kind,
        files.ticker,
        bar.value                                        as bar,
        -- Tiingo dates look like 2026-12-17T00:00:00.000Z: the session date at midnight UTC.
        to_date(left(bar.value:date::string, 10))        as price_date
    from files,
        lateral variant_explode(files.data:payload) as bar

)

select
    ticker,
    price_date,

    -- As traded (not adjusted). Use these with split_factor/dividend_cash to compute your own
    -- adjustments; Tiingo's adj_* columns are only as current as the file they came from.
    bar:open::double                                     as open,
    bar:high::double                                     as high,
    bar:low::double                                      as low,
    bar:close::double                                    as close,
    bar:volume::bigint                                   as volume,

    -- Split- and dividend-adjusted, as of extracted_at.
    bar:adjOpen::double                                  as adj_open,
    bar:adjHigh::double                                  as adj_high,
    bar:adjLow::double                                   as adj_low,
    bar:adjClose::double                                 as adj_close,
    bar:adjVolume::double                                as adj_volume,

    bar:divCash::double                                  as dividend_cash,   -- cash dividend with ex-date = price_date
    bar:splitFactor::double                              as split_factor,    -- 1.0 = no split that day

    extract_kind,
    data:_meta.extracted_at::timestamp                   as extracted_at,
    loaded_at

from bars
{{ latest_extract('ticker, price_date') }}
