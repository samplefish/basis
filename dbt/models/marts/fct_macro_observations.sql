-- FRED observations with series metadata and year-over-year change for level series
-- (CPI, GDP), ready for charts.
--
-- is_public: most FRED series are US government data (public domain), but some are only
-- licensed to FRED: VIXCLS (Cboe) and BAMLH0A0HYM2 (ICE BofA) are copyrighted, so the public
-- site doesn't publish them. They stay here for analysis.

with obs as (

    select
        o.series_id,
        s.title,
        s.units,
        s.frequency_short,
        o.observation_date,
        o.value,
        -- lag() needs a constant offset, so take both and pick by frequency.
        case s.frequency_short
            when 'M' then lag(o.value, 12) over (partition by o.series_id order by o.observation_date)
            when 'Q' then lag(o.value, 4)  over (partition by o.series_id order by o.observation_date)
        end                                                                     as value_year_ago
    from {{ ref('stg_fred__observations') }} as o
    left join {{ ref('stg_fred__series') }} as s using (series_id)

)

select
    series_id,
    title,
    units,
    frequency_short,
    observation_date,
    value,
    value / nullif(value_year_ago, 0) - 1                                     as change_yoy,
    series_id not in ('VIXCLS', 'BAMLH0A0HYM2')                               as is_public
from obs
