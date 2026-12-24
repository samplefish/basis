"""FRED macro series -> S3 -> Databricks volume -> workspace.raw.fred_observations / fred_series.

Runs Tue-Sat at 11:00 UTC and covers the day before (its "day", which names the partition):

    s3://$S3_BUCKET/raw/fred/observations/date=YYYY-MM-DD/series_id=DGS10.json
    s3://$S3_BUCKET/raw/fred/series/date=YYYY-MM-DD/series_id=DGS10.json      (title, units, frequency)

Each observations file holds a trailing window (`lookback_days`, default 400) rather than one day:
  - monthly/quarterly series publish with a lag (CPI for November arrives mid-December), so a
    window is needed to catch new points at all;
  - FRED revises recent values (CPI, payrolls, GDP), and a ~13-month window picks up the usual
    revisions; dbt keeps the newest extraction per series + date.
Long back history comes from the manual fred_history_to_s3 DAG (one request per series).

Two requests per series per run (observations + metadata), ~20 in total: tiny next to the limit.
Re-running a day is safe, as in the other raw DAGs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from include.assets import FRED_RAW_TABLES
from include.fred import OBSERVATIONS, RAW_TABLES, SERIES_INFO, SOURCE


def _day(logical_date, dag_run) -> date:
    # The day before the run, as in tiingo_raw_to_s3 (manual runs fall back to run_after).
    return ((logical_date or dag_run.run_after) - timedelta(days=1)).date()


@dag(
    dag_id="fred_raw_to_s3",
    schedule=CronTriggerTimetable("0 11 * * 2-6", timezone="UTC"),
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "series": Param(None, type=["null", "array"],
                        description="Override the series list, e.g. [\"DGS10\"]. Empty = include/fred/__init__.py"),
        "lookback_days": Param(400, type="integer", minimum=1, maximum=3660,
                               description="Calendar days of observations per file, ending on the run's day"),
    },
    tags=["fred", "raw", "s3", "databricks"],
)
def fred_raw_to_s3():

    @task
    def series_to_pull(params=None) -> list[str]:
        from include.fred import SERIES
        return [s.upper() for s in (params["series"] or SERIES)]

    # One task per series; the 1-slot fred_api pool + client pacing keep us under the rate limit.
    @task(pool="fred_api", retries=3, retry_delay=timedelta(minutes=5))
    def extract(series_id: str, logical_date=None, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.fred.client import FredClient
        from include.fred.extract import extract_observations, extract_series_info

        day = _day(logical_date, dag_run)
        client, storage = FredClient(), make_storage(params["storage"])
        start = day - timedelta(days=params["lookback_days"] - 1)
        return {
            "observations": extract_observations(client, storage, OBSERVATIONS, day, series_id, start, day),
            "series": extract_series_info(client, storage, day, series_id),
        }

    @task(trigger_rule="none_failed")
    def finalize(written, series: list[str], logical_date=None, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(logical_date, dag_run)
        storage = make_storage(params["storage"])
        results = list(written or [])
        manifest = {"day": day.isoformat(), "airflow_run_id": dag_run.run_id,
                    "finalized_at": datetime.now(timezone.utc).isoformat(),
                    "series": series, "lookback_days": params["lookback_days"]}
        for table in (OBSERVATIONS, SERIES_INFO):
            keys = [r[table.dataset] for r in results]
            stale = finalize_partition(storage, SOURCE, table.dataset, day, keys, manifest)
            print(f"{table.name} {day}: {len(keys)} files, {len(stale)} stale deleted: {stale}")
        return {"day": day.isoformat()}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume

        day = date.fromisoformat(finalized["day"])
        return {t.name: copy_partition_to_volume(params["storage"], t, day) for t in (OBSERVATIONS, SERIES_INFO)}

    @task(outlets=[FRED_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_tables(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table

        return {t.name: load_raw_table(t, synced[t.name], create_also=RAW_TABLES)
                for t in (OBSERVATIONS, SERIES_INFO)}

    series = series_to_pull()
    written = extract.expand(series_id=series)
    copy_into_raw_tables(copy_to_volume(finalize(written, series)))


fred_raw_to_s3()
