-- One row per reported XBRL value: company, concept (e.g. us-gaap Revenues), unit, period, value,
-- and the filing it came from.
--
-- A table, not a view like the other staging models: unpacking ~25k values per company out of
-- 4 MB JSON documents is the heaviest step in the project, so do it once per build instead of
-- every time something queries it (Free Edition has a daily compute quota).
--
-- Only each company's newest snapshot is unpacked: companyfacts is cumulative, so the latest
-- file already contains every value the older ones had (plus new filings).
--
-- Point-in-time rule: the same period can be reported several times (a 10-Q, then again as the
-- prior-year comparison in later filings, sometimes restated). Each row keeps its own `filed`
-- date and accession number; anything asking "what was known on date X" must filter on
-- filed_date <= X, never on period_end.

{{ config(materialized='table') }}

with latest_files as (

    select data, cik, loaded_at
    from {{ source('sec', 'sec_companyfacts') }}
    {{ latest_extract('cik') }}

),

-- payload.facts is nested: taxonomy (us-gaap, dei, ...) -> concept -> units (USD, shares, ...)
-- -> array of values. Each variant_explode peels off one level.
facts as (

    select
        f.cik,
        f.data:payload.entityName::string                as entity_name,
        taxonomy.key                                      as taxonomy,
        concept.key                                       as concept,
        concept.value:label::string                       as concept_label,
        unit.key                                          as unit,
        fact.value                                        as fact,
        f.data:_meta.extracted_at::timestamp              as extracted_at
    from latest_files as f,
        lateral variant_explode(f.data:payload.facts)    as taxonomy,
        lateral variant_explode(taxonomy.value)          as concept,
        lateral variant_explode(concept.value:units)     as unit,
        lateral variant_explode(unit.value)              as fact

)

select
    cik,
    entity_name,
    taxonomy,
    concept,
    concept_label,
    unit,
    -- variant_get with a JSON path instead of fact:end, because `end` is an SQL keyword.
    variant_get(fact, '$.start', 'date')                 as period_start,   -- NULL for point-in-time values (balance sheet)
    variant_get(fact, '$.end', 'date')                   as period_end,
    variant_get(fact, '$.val', 'decimal(38,6)')          as value,
    variant_get(fact, '$.accn', 'string')                as accession_number,
    variant_get(fact, '$.fy', 'int')                     as fiscal_year,     -- fiscal year of the *filing*, not of the period
    variant_get(fact, '$.fp', 'string')                  as fiscal_period,   -- FY, Q1, Q2, Q3 (of the filing)
    variant_get(fact, '$.form', 'string')                as form,            -- 10-K, 10-Q, 8-K, ...
    variant_get(fact, '$.filed', 'date')                 as filed_date,
    variant_get(fact, '$.frame', 'string')               as frame,           -- e.g. CY2024Q3: SEC's pick of one value per calendar period
    extracted_at
from facts
