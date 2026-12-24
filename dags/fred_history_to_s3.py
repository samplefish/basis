"""FRED full history -> S3 -> Databricks volume -> workspace.raw.fred_observations_history. Manual only.

One request per series returns every observation since the series began (DGS10: daily since 1962),
so this is how the past gets loaded; the daily DAG only refreshes a trailing window. Trigger it:
  - once, for every series in include/fred/__init__.py (leave `series` empty);
  - again when you add a series: {"series": ["NEW"]};
  - now and then if you care about revisions older than the daily DAG's window.

Same layout and additive partition as tiingo_history_to_s3 (see its docstring):

    s3://$S3_BUCKET/raw/fred/observations_history/date=YYYY-MM-DD/series_id=DGS10.json
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task

from include.assets import FRED_RAW_TABLES
from include.fred import OBSERVATIONS_HISTORY, RAW_TABLES, SOURCE


def _day(dag_run) -> date:
    return dag_run.run_after.date()


@dag(
    dag_id="fred_history_to_s3",
    schedule=None,  # manual only
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "series": Param(None, type=["null", "array"],
                        description="Series to pull, e.g. [\"DGS10\"]. Empty = every series in the list"),
    },
    tags=["fred", "raw", "s3", "databricks", "history"],
)
def fred_history_to_s3():

    @task
    def series_to_pull(params=None) -> list[str]:
        from include.fred import SERIES
        return [s.upper() for s in (params["series"] or SERIES)]

    @task(pool="fred_api", retries=3, retry_delay=timedelta(minutes=5))
    def extract(series_id: str, dag_run=None, params=None) -> str:
        from include.common.pipeline import make_storage
        from include.fred.client import FredClient
        from include.fred.extract import extract_observations

        return extract_observations(FredClient(), make_storage(params["storage"]), OBSERVATIONS_HISTORY,
                                    _day(dag_run), series_id, None, None)

    @task(trigger_rule="none_failed")
    def finalize(written, series: list[str], dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(dag_run)
        keys = list(written or [])
        finalize_partition(make_storage(params["storage"]), SOURCE, OBSERVATIONS_HISTORY.dataset, day, keys,
                           {"day": day.isoformat(), "airflow_run_id": dag_run.run_id,
                            "finalized_at": datetime.now(timezone.utc).isoformat(), "series": series},
                           delete_stale=False)  # additive, like tiingo_history_to_s3
        return {"day": day.isoformat()}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume
        return copy_partition_to_volume(params["storage"], OBSERVATIONS_HISTORY, date.fromisoformat(finalized["day"]))

    @task(outlets=[FRED_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_table(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table
        return load_raw_table(OBSERVATIONS_HISTORY, synced, create_also=RAW_TABLES)

    series = series_to_pull()
    written = extract.expand(series_id=series)
    copy_into_raw_table(copy_to_volume(finalize(written, series)))


fred_history_to_s3()
