"""FRED (St. Louis Fed) macro series: client (key redaction, pacing) and extract functions."""

from include.common.databricks_load import RawTable

SOURCE = "fred"

# Which macro series to pull. Add one here, then run fred_history_to_s3 with {"series": ["NEW"]}
# so it gets its back history. IDs are the ones in FRED's URLs: fred.stlouisfed.org/series/<ID>
SERIES: list[str] = [
    "DGS10",          # 10-year Treasury yield, daily
    "DGS2",           # 2-year Treasury yield, daily
    "T10Y2Y",         # 10y minus 2y spread (yield-curve inversion), daily
    "FEDFUNDS",       # effective federal funds rate, monthly
    "CPIAUCSL",       # CPI, all urban consumers, seasonally adjusted, monthly
    "UNRATE",         # unemployment rate, monthly
    "VIXCLS",         # CBOE VIX close, daily
    "BAMLH0A0HYM2",   # high-yield credit spread (ICE BofA), daily
    "DTWEXBGS",       # trade-weighted US dollar index (broad), daily
    "GDPC1",          # real GDP, quarterly
]

# Daily DAG: per series, a trailing window of observations + the series' metadata.
OBSERVATIONS = RawTable(SOURCE, "observations", entity="series_id")
SERIES_INFO = RawTable(SOURCE, "series", entity="series_id")
# History DAG: per series, every observation since the series began. Run by hand.
OBSERVATIONS_HISTORY = RawTable(SOURCE, "observations_history", entity="series_id")

RAW_TABLES = [OBSERVATIONS, SERIES_INFO, OBSERVATIONS_HISTORY]
