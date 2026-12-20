"""Tiingo end-of-day prices: client (pacing, retries) and extract functions."""

from include.common.databricks_load import RawTable

SOURCE = "tiingo"

# Daily DAG: a short trailing window per ticker, every weekday.
DAILY_PRICES = RawTable(SOURCE, "daily_prices", entity="ticker")
# History DAG: full back history per ticker, run by hand (once, then for newly added tickers).
DAILY_PRICES_HISTORY = RawTable(SOURCE, "daily_prices_history", entity="ticker")

# Every Tiingo raw table. Each load creates all of them (if missing), so the dbt staging model
# that unions them never fails on a table whose DAG hasn't run yet.
RAW_TABLES = [DAILY_PRICES, DAILY_PRICES_HISTORY]
