-- Quarterly revenue and net income per company, from SEC XBRL filings, with year-over-year growth.
--
-- Three wrinkles of XBRL handled here:
-- 1. Concept names vary. Revenue is "Revenues" for some filers, the ASC 606 name
--    "RevenueFromContractWithCustomerExcludingAssessedTax" for most since 2018, older ones
--    "SalesRevenueNet", banks "RevenuesNetOfInterestExpense". Per period, the first concept in
--    the priority list that exists wins.
-- 2. Each period is reported several times (the original 10-Q, then as last year's comparison
--    in later filings, sometimes restated). Keep the most recently filed value per period, and
--    its filed_date.
-- 3. Companies usually don't report Q4 on its own: the 10-K has the full year. Q4 is derived
--    as full year - the three quarters inside it, when exactly those three exist.
--
-- Quarters are labelled by the calendar quarter most of the period falls in (period end - 45
-- days), e.g. Apple's quarter ending 2024-12-28 is 2024-Q4. Fiscal years differ by company;
-- calendar labels make companies comparable.

{% set metrics = {
    'revenue': [
        'Revenues',
        'RevenueFromContractWithCustomerExcludingAssessedTax',
        'SalesRevenueNet',
        'RevenuesNetOfInterestExpense',
        'RevenueFromContractWithCustomerIncludingAssessedTax',
    ],
    'net_income': ['NetIncomeLoss', 'ProfitLoss'],
} %}

with facts as (

    select
        cik,
        case
            {% for metric, concepts in metrics.items() -%}
            when concept in ('{{ concepts | join("', '") }}') then '{{ metric }}'
            {% endfor -%}
        end                                                         as metric,
        case concept
            {% for metric, concepts in metrics.items() -%}
            {% for c in concepts -%}
            when '{{ c }}' then {{ loop.index }}
            {% endfor -%}
            {% endfor -%}
        end                                                         as priority,
        period_start,
        period_end,
        datediff(period_end, period_start)                          as days,
        cast(value as double)                                       as value,
        filed_date,
        form
    from {{ ref('stg_sec__companyfacts') }}
    where taxonomy = 'us-gaap'
      and unit = 'USD'
      and period_start is not null
      and concept in (
          {%- for concepts in metrics.values() -%}
          '{{ concepts | join("', '") }}'{{ ", " if not loop.last }}
          {%- endfor -%}
      )

),

one_per_period as (

    select *
    from facts
    qualify row_number() over (
        partition by cik, metric, period_start, period_end
        order by priority, filed_date desc
    ) = 1

),

quarters as (

    select cik, metric, period_start, period_end, value, filed_date, false as is_derived
    from one_per_period
    where days between 80 and 100
    -- Keep one concept per quarter: if a filer reported a quarter under two revenue concepts
    -- with slightly different start dates, the priority list decides.
    qualify row_number() over (partition by cik, metric, period_end order by priority, filed_date desc) = 1

),

years as (

    select cik, metric, period_start, period_end, value, filed_date
    from one_per_period
    where days between 350 and 380
    qualify row_number() over (partition by cik, metric, period_end order by priority, filed_date desc) = 1

),

derived_q4 as (

    select
        y.cik,
        y.metric,
        date_add(max(q.period_end), 1)                              as period_start,
        y.period_end,
        y.value - sum(q.value)                                      as value,
        y.filed_date,
        true                                                        as is_derived
    from years as y
    join quarters as q
        on  q.cik = y.cik
        and q.metric = y.metric
        and q.period_start >= date_sub(y.period_start, 7)
        and q.period_end   <= y.period_end
    group by y.cik, y.metric, y.period_start, y.period_end, y.value, y.filed_date
    -- Exactly three quarters, and none of them ends with the year: the missing one is Q4.
    having count(*) = 3 and max(q.period_end) < date_sub(y.period_end, 60)

),

all_quarters as (

    select * from quarters
    union all
    select * from derived_q4

),

labelled as (

    select
        *,
        concat(year(date_sub(period_end, 45)), '-Q', quarter(date_sub(period_end, 45))) as calendar_quarter
    from all_quarters

),

pivoted as (

    select
        cik,
        calendar_quarter,
        max(period_end)                                               as period_end,
        max(case when metric = 'revenue'    then value end)           as revenue,
        max(case when metric = 'net_income' then value end)           as net_income,
        max(filed_date)                                               as filed_date,
        max(is_derived)                                               as has_derived_q4
    from labelled
    group by cik, calendar_quarter

),

with_prior as (

    select
        p.*,
        lag(p.revenue, 4)    over w                                   as revenue_year_ago,
        lag(p.net_income, 4) over w                                   as net_income_year_ago,
        -- lag(4) is only "the same quarter last year" if no quarter is missing in between.
        datediff(p.period_end, lag(p.period_end, 4) over w) between 350 and 380 as has_year_ago
    from pivoted as p
    window w as (partition by p.cik order by p.period_end)

)

select
    t.ticker,
    p.cik,
    p.calendar_quarter,
    p.period_end,
    p.revenue,
    p.net_income,
    p.net_income / nullif(p.revenue, 0)                                           as net_margin,
    case when p.has_year_ago then p.revenue / nullif(p.revenue_year_ago, 0) - 1 end as revenue_yoy,
    -- Divide by |last year| so a loss shrinking to a smaller loss reads as growth, not decline.
    case when p.has_year_ago then (p.net_income - p.net_income_year_ago)
                                  / nullif(abs(p.net_income_year_ago), 0) end    as net_income_yoy,
    p.filed_date,
    p.has_derived_q4
from with_prior as p
join {{ ref('dim_ticker') }} as t on t.cik = p.cik
