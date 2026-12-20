"""Tiingo back history -> S3 -> Databricks volume -> workspace.raw.tiingo_daily_prices_history. Manual only.

One request per ticker returns its whole history from `start_date`, so loading 25 years for the
watchlist costs ~34 requests instead of one per ticker per day. Trigger it:
  - once, for the whole watchlist (leave `tickers` empty);
  - again whenever a ticker is added to include/universe.py: {"tickers": ["NEW"]};
  - after a split/dividend if you want Tiingo's adjusted columns refreshed for old dates.

Files land in the partition of the day you trigger it:

    s3://$S3_BUCKET/raw/tiingo/daily_prices_history/date=YYYY-MM-DD/ticker=AAPL.json

This partition is additive: two runs on the same day (watchlist, then one new ticker) keep both
sets of files, so finalize runs with delete_stale=False. Re-running for a ticker overwrites its
file. dbt unions this table with tiingo_daily_prices and keeps the newest extraction per ticker
and date, so the daily DAG's fresher rows win where the two overlap.

Shares the tiingo_api pool with the daily DAG, so running both at once can't break the rate limit;
they simply take turns.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task

from include.assets import TIINGO_RAW_TABLES
from include.tiingo import DAILY_PRICES_HISTORY, RAW_TABLES, SOURCE


def _day(dag_run) -> date:
    # Partition = the UTC day of the trigger. run_after is always set (logical_date may not be
    # on manual runs in Airflow 3).
    return dag_run.run_after.date()


@dag(
    dag_id="tiingo_history_to_s3",
    schedule=None,  # manual only
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "tickers": Param(None, type=["null", "array"],
                         description="Tickers to pull, e.g. [\"NVDA\"]. Empty = the whole watchlist"),
        "start_date": Param("2000-01-01", type="string", format="date",
                            description="Earliest date to request (Tiingo returns from listing if later)"),
    },
    tags=["tiingo", "raw", "s3", "databricks", "history"],
)
def tiingo_history_to_s3():

    @task
    def tickers_to_pull(params=None) -> list[str]:
        from include.universe import WATCHLIST
        return [t.upper() for t in (params["tickers"] or WATCHLIST)]

    # Same pool, retries and pacing as the daily DAG's extract; see its comments.
    @task(pool="tiingo_api", retries=4, retry_delay=timedelta(minutes=20))
    def extract(ticker: str, dag_run=None, params=None) -> str:
        from include.common.pipeline import make_storage
        from include.tiingo.client import TiingoClient
        from include.tiingo.extract import extract_prices

        return extract_prices(TiingoClient(), make_storage(params["storage"]), DAILY_PRICES_HISTORY,
                              _day(dag_run), ticker, date.fromisoformat(params["start_date"]), None)

    @task(trigger_rule="none_failed")
    def finalize(written, tickers: list[str], dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(dag_run)
        keys = list(written or [])
        manifest = {
            "day": day.isoformat(),
            "airflow_run_id": dag_run.run_id,
            "finalized_at": datetime.now(timezone.utc).isoformat(),
            "tickers": tickers,
            "start_date": params["start_date"],
        }
        # Additive partition: keep files from earlier runs today (see docstring).
        finalize_partition(make_storage(params["storage"]), SOURCE, DAILY_PRICES_HISTORY.dataset,
                           day, keys, manifest, delete_stale=False)
        print(f"{day}: {len(keys)} files written")
        return {"day": day.isoformat(), "files": len(keys)}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume
        return copy_partition_to_volume(params["storage"], DAILY_PRICES_HISTORY,
                                        date.fromisoformat(finalized["day"]))

    @task(outlets=[TIINGO_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_table(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table
        return load_raw_table(DAILY_PRICES_HISTORY, synced, create_also=RAW_TABLES)

    tickers = tickers_to_pull()
    written = extract.expand(ticker=tickers)
    copy_into_raw_table(copy_to_volume(finalize(written, tickers)))


tiingo_history_to_s3()
