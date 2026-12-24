"""Finnhub company news -> S3 -> Databricks volume -> workspace.raw.finnhub_company_news.

Runs every day (news doesn't stop at weekends) at 10:30 UTC and covers the UTC day before:

    s3://$S3_BUCKET/raw/finnhub/company_news/date=YYYY-MM-DD/ticker=AAPL.json

Why exactly one day per request: Finnhub returns at most ~250 articles per request (newest
first) and silently drops the rest. Busy names get 40-130 articles a day (NVDA overflowed even a
2-day window in testing), so a single day fits and anything longer risks gaps. Consecutive runs
cover consecutive days, so nothing falls between them. A response that still looks capped is
listed under "maybe_truncated" in the manifest. Articles Finnhub indexes after the run are
picked up by re-running that day.

History: unlike Tiingo/FRED there's no history DAG, because one request can't return a long
range. Backfill this DAG instead; each logical date becomes one day of news. The free tier goes
back about a year. Example, the last 90 days (~3,000 requests, ~1 hour at the paced rate):
    docker compose exec airflow-scheduler airflow backfill create --dag-id finnhub_raw_to_s3 \\
        --from-date 2026-09-24 --to-date 2026-12-22 --reprocess-behavior none

Re-running a day is safe, as in the other raw DAGs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from include.assets import FINNHUB_RAW_TABLES
from include.finnhub import COMPANY_NEWS, SOURCE


def _day(logical_date, dag_run) -> date:
    # The UTC day before the run, as in tiingo_raw_to_s3 (manual runs fall back to run_after).
    return ((logical_date or dag_run.run_after) - timedelta(days=1)).date()


@dag(
    dag_id="finnhub_raw_to_s3",
    schedule=CronTriggerTimetable("30 10 * * *", timezone="UTC"),
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    # Backfill runs may overlap; they still take turns on the 1-slot finnhub_api pool.
    max_active_runs=2,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "tickers": Param(None, type=["null", "array"],
                         description="Override the watchlist, e.g. [\"AAPL\"]. Empty = include/universe.py"),
    },
    tags=["finnhub", "raw", "s3", "databricks"],
)
def finnhub_raw_to_s3():

    @task
    def tickers_to_pull(params=None) -> list[str]:
        from include.universe import WATCHLIST
        return [t.upper() for t in (params["tickers"] or WATCHLIST)]

    @task(pool="finnhub_api", retries=3, retry_delay=timedelta(minutes=2))
    def extract(ticker: str, logical_date=None, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.finnhub.client import FinnhubClient
        from include.finnhub.extract import extract_company_news

        day = _day(logical_date, dag_run)
        return extract_company_news(FinnhubClient(), make_storage(params["storage"]), day, ticker, day, day)

    @task(trigger_rule="none_failed")
    def finalize(written, tickers: list[str], logical_date=None, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(logical_date, dag_run)
        results = list(written or [])
        truncated = [r["ticker"] for r in results if r["maybe_truncated"]]
        stale = finalize_partition(make_storage(params["storage"]), SOURCE, COMPANY_NEWS.dataset, day,
                                   [r["key"] for r in results], {
                                       "day": day.isoformat(), "airflow_run_id": dag_run.run_id,
                                       "finalized_at": datetime.now(timezone.utc).isoformat(),
                                       "tickers": tickers,
                                       "articles": {r["ticker"]: r["articles"] for r in results},
                                       "maybe_truncated": truncated,
                                   })
        print(f"{day}: {sum(r['articles'] for r in results)} articles in {len(results)} files; "
              f"maybe truncated: {truncated}; {len(stale)} stale deleted")
        return {"day": day.isoformat()}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume
        return copy_partition_to_volume(params["storage"], COMPANY_NEWS, date.fromisoformat(finalized["day"]))

    @task(outlets=[FINNHUB_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_table(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table
        return load_raw_table(COMPANY_NEWS, synced)

    tickers = tickers_to_pull()
    written = extract.expand(ticker=tickers)
    copy_into_raw_table(copy_to_volume(finalize(written, tickers)))


finnhub_raw_to_s3()
