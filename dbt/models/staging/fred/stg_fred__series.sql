-- One row per FRED series: what it is and how to read it (units, frequency, seasonal adjustment).
-- From the newest metadata file per series. The API wraps the single series in a list
-- ("seriess", sic), hence the [0].

with latest_files as (

    select data, series_id, loaded_at
    from {{ source('fred', 'fred_series') }}
    {{ latest_extract('series_id') }}

)

select
    series_id,
    data:payload.seriess[0].title::string                        as title,
    data:payload.seriess[0].frequency::string                    as frequency,          -- Daily, Monthly, Quarterly, ...
    data:payload.seriess[0].frequency_short::string              as frequency_short,    -- D, M, Q, ...
    data:payload.seriess[0].units::string                        as units,              -- e.g. Percent, Index 1982-1984=100
    data:payload.seriess[0].seasonal_adjustment_short::string    as seasonal_adjustment, -- SA, NSA, SAAR
    to_date(data:payload.seriess[0].observation_start::string)   as first_observation_date,
    to_date(data:payload.seriess[0].observation_end::string)     as last_observation_date,
    -- e.g. "2026-12-22 15:21:03-06": FRED's local time with offset; keep the text, it's informational.
    data:payload.seriess[0].last_updated::string                 as fred_last_updated,
    data:payload.seriess[0].notes::string                        as notes,
    data:_meta.extracted_at::timestamp                           as extracted_at
from latest_files
