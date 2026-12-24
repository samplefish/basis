"""Airflow Assets shared between DAGs.

An Asset is a named piece of data. A task that lists it in `outlets` records an "asset event"
each time it succeeds; a DAG with `schedule=[asset]` runs when such events arrive. That lets
one DAG start another based on data, instead of guessing with clock times.

One asset per source: each source's raw DAG puts its asset in the `outlets` of the task that
finishes loading its workspace.raw.<source>_* tables. Names only, no URIs: a databricks:// URI
must name a single catalog.schema.table, and each asset stands for all of a source's raw tables.
"""

from airflow.sdk import Asset

TIINGO_RAW_TABLES = Asset(name="tiingo_raw_tables")    # daily prices
SEC_RAW_TABLES = Asset(name="sec_raw_tables")          # company_tickers.json + XBRL companyfacts
FINNHUB_RAW_TABLES = Asset(name="finnhub_raw_tables")  # company news
FRED_RAW_TABLES = Asset(name="fred_raw_tables")        # macro series observations

# Consumed by the dbt_build DAG. `|` means "any of": a new load from any source triggers a build.
# (`&` would mean "wait until all of them have updated since the last build".)
ANY_RAW_TABLES = TIINGO_RAW_TABLES | SEC_RAW_TABLES | FINNHUB_RAW_TABLES | FRED_RAW_TABLES

# Emitted by dbt_build after a successful build: the marts were rebuilt. Consumed by
# publish_site, which exports them to the website.
DBT_MARTS = Asset(name="dbt_marts")
