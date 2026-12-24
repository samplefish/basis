-- Ticker -> CIK -> company name, from the newest company_tickers.json snapshot only.
-- (Older snapshots stay in the raw table, but a ticker map is only useful as of now.)
--
-- The payload is an object keyed "0", "1", ... ; variant_explode on an object gives one row per
-- key, and we only need the value: {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}.

with latest_file as (

    select data, loaded_at
    from {{ source('sec', 'sec_company_tickers') }}
    -- No partition key, so latest_extract() doesn't fit: keep the single newest file overall.
    qualify row_number() over (order by data:_meta.extracted_at::timestamp desc, loaded_at desc) = 1

)

select
    lpad(cast(company.value:cik_str::bigint as string), 10, '0')  as cik,          -- 10-digit, like SEC URLs
    upper(company.value:ticker::string)                           as ticker,
    company.value:title::string                                   as company_name,
    latest_file.data:_meta.extracted_at::timestamp                as extracted_at
from latest_file,
    lateral variant_explode(latest_file.data:payload) as company
