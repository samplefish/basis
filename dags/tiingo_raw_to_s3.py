"""Tiingo daily prices -> S3 raw JSON -> Databricks volume -> workspace.raw.tiingo_daily_prices.

Runs Tue-Sat at 10:00 UTC (5-6am US Eastern), well after Tiingo's end-of-day data settles, and
covers the trading day before (its "day", which names the partition):

    s3://$S3_BUCKET/raw/tiingo/daily_prices/date=YYYY-MM-DD/ticker=AAPL.json

Each file holds a trailing window (`lookback_days`, default 7 calendar days) ending on that day,
not just the one day. That costs nothing extra (still one request per ticker) and means:
  - a missed or failed day is filled in by the next run, so this DAG rarely needs a backfill;
  - Tiingo's late corrections replace the earlier values (dbt keeps the newest extraction
    per ticker + date, see the latest_extract macro).
Long back history comes from the separate, manual tiingo_history_to_s3 DAG, not from backfills
here: one request returns decades for a ticker, while backfilling day by day costs one request
per ticker per day.

Rate limit: every extract runs in the 1-slot tiingo_api pool and the client paces itself
(see include/tiingo/client.py), so ~34 tickers take ~50 minutes. That's expected.

Re-running a day is safe: same keys get overwritten, finalize deletes files this run didn't
write (a ticker removed from the watchlist), and the raw table's rows for the day are replaced.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from include.assets import TIINGO_RAW_TABLES
from include.tiingo import DAILY_PRICES, RAW_TABLES, SOURCE


def _day(logical_date, dag_run) -> date:
    """The trading day a run covers: the UTC day before the run's logical date.

    A scheduled Tuesday 10:00 UTC run covers Monday. A manual trigger covers yesterday.
    (Manual runs may have no logical date in Airflow 3, hence the fallback to run_after.)
    """
    when = logical_date or dag_run.run_after
    return (when - timedelta(days=1)).date()


@dag(
    dag_id="tiingo_raw_to_s3",
    # CronTriggerTimetable: a run at each cron time, nothing more (no data interval). Tue-Sat so
    # each run follows a weekday session. Market holidays just give a window with one row fewer.
    schedule=CronTriggerTimetable("0 10 * * 2-6", timezone="UTC"),
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "tickers": Param(None, type=["null", "array"],
                         description="Override the watchlist, e.g. [\"AAPL\", \"MSFT\"]. Empty = include/universe.py"),
        "lookback_days": Param(7, type="integer", minimum=1, maximum=60,
                               description="Calendar days of prices per file, ending on the run's day"),
    },
    tags=["tiingo", "raw", "s3", "databricks"],
)
def tiingo_raw_to_s3():

    @task
    def tickers_to_pull(params=None) -> list[str]:
        from include.universe import WATCHLIST
        return [t.upper() for t in (params["tickers"] or WATCHLIST)]

    # Dynamic task mapping: one task instance per ticker, created at runtime. Each one shows up
    # in the UI and retries on its own. pool="tiingo_api" (1 slot) makes them run one at a time
    # across every Tiingo DAG. retry_delay is long because the usual failure is "over the hourly
    # limit", and the allocation needs time to refill; the slot is released while waiting.
    @task(pool="tiingo_api", retries=4, retry_delay=timedelta(minutes=20))
    def extract(ticker: str, logical_date=None, dag_run=None, params=None) -> str:
        from include.common.pipeline import make_storage
        from include.tiingo.client import TiingoClient
        from include.tiingo.extract import extract_prices

        day = _day(logical_date, dag_run)
        start = day - timedelta(days=params["lookback_days"] - 1)
        return extract_prices(TiingoClient(), make_storage(params["storage"]), DAILY_PRICES,
                              day, ticker, start, day)

    # none_failed: also runs when the ticker list was empty (mapped tasks "skipped"), so the
    # manifest is still written and stale files cleared. It does NOT run if any extract failed,
    # so a half-failed run never deletes good files.
    @task(trigger_rule="none_failed")
    def finalize(written, tickers: list[str], logical_date=None, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(logical_date, dag_run)
        keys = list(written or [])
        manifest = {
            "day": day.isoformat(),
            "airflow_run_id": dag_run.run_id,
            "finalized_at": datetime.now(timezone.utc).isoformat(),
            "tickers": tickers,
            "lookback_days": params["lookback_days"],
        }
        stale = finalize_partition(make_storage(params["storage"]), SOURCE, DAILY_PRICES.dataset,
                                   day, keys, manifest)
        print(f"{day}: {len(keys)} files written, {len(stale)} stale files deleted: {stale}")
        return {"day": day.isoformat(), "files": len(keys)}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume
        return copy_partition_to_volume(params["storage"], DAILY_PRICES, date.fromisoformat(finalized["day"]))

    # outlets: success records an update to the asset, which triggers dags/dbt_build.py.
    # pool: shares one slot with dbt_build, so dbt never reads the table between this task's
    # DELETE and COPY INTO.
    @task(outlets=[TIINGO_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_table(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table
        return load_raw_table(DAILY_PRICES, synced, create_also=RAW_TABLES)

    tickers = tickers_to_pull()
    written = extract.expand(ticker=tickers)
    copy_into_raw_table(copy_to_volume(finalize(written, tickers)))


tiingo_raw_to_s3()
