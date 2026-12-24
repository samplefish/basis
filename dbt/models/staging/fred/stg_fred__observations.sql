-- One row per series per observation date, from both FRED observation tables.
--
-- Same shape as stg_tiingo__daily_prices: explode each file's payload.observations array, then
-- keep the newest extraction per (series, date), so the daily DAG's revised values win over
-- older history pulls.
--
-- FRED writes "." for dates with no value (market holidays in daily series); those rows are
-- dropped rather than kept as NULLs. Values are the latest vintage as of extraction: FRED revises
-- (CPI, GDP), and this model does not keep the old vintages.

with files as (

    select data, series_id, loaded_at from {{ source('fred', 'fred_observations') }}
    union all
    select data, series_id, loaded_at from {{ source('fred', 'fred_observations_history') }}

),

observations as (

    select
        files.data,
        files.loaded_at,
        files.series_id,
        to_date(obs.value:date::string)                  as observation_date,
        obs.value:value::string                          as raw_value
    from files,
        lateral variant_explode(files.data:payload.observations) as obs

)

select
    series_id,
    observation_date,
    try_cast(raw_value as double)                        as value,
    data:_meta.extracted_at::timestamp                   as extracted_at,
    loaded_at
from observations
where raw_value <> '.'
{{ latest_extract('series_id, observation_date') }}
