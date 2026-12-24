"""Run `dbt build` (models + tests) whenever new raw data from any source lands in Databricks.

Why a separate DAG instead of a last task in each source's raw DAG:
- Raw DAGs run once per *day of data*, per source. A 30-day backfill is 30 runs, and dbt
  rebuilds from all the data, so 30 builds would give the same result as one.
- This DAG is scheduled on ANY_RAW_TABLES instead (see include/assets.py). Each successful load
  records an asset event. batch_asset_events=True plus max_active_runs=1 means events that
  arrive while dbt is running wait, and the next run consumes all of them at once. So a
  backfill triggers a few builds, not one per day, and four sources finishing around the same
  time trigger one or two builds, not four.
  (Without batching, Airflow 3.4's default, every event gets its own run.)

The build waits for a free slot in the 1-slot "databricks_raw" pool, which every raw load also
uses, so it only ever reads days that are fully loaded.

You can also trigger it by hand from the UI (e.g. after editing a model).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import dag
from airflow.timetables.assets import AssetTriggeredTimetable

from include.assets import ANY_RAW_TABLES, DBT_MARTS


@dag(
    dag_id="dbt_build",
    # Same as schedule=ANY_RAW_TABLES, plus batching (see docstring).
    schedule=AssetTriggeredTimetable(ANY_RAW_TABLES, batch_asset_events=True),
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,  # never two dbt builds at once: they'd replace the same tables
    # One retry for passing glitches (warehouse waking up, network). A failing dbt test will
    # fail again; that's intended, and the run turns red so you notice.
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["dbt", "databricks"],
)
def dbt_build():
    BashOperator(
        task_id="dbt_build",
        # dbt lives in its own virtualenv (see Dockerfile). DBT_PROJECT_DIR and DBT_PROFILES_DIR
        # come from docker-compose.yml, and the profile reads the DATABRICKS_* values from .env.
        # `build` runs models and tests in dependency order and stops downstream models when a
        # test fails, so a bad staging table never feeds the marts.
        # A non-zero exit code (any error or failed test) fails the task.
        # --no-partial-parse: re-read every file each build. dbt's parse cache (target/partial_parse.msgpack)
        # went stale once after models were added through the bind mount, and every test on the new
        # models failed with "unable to infer all dependencies". A full parse takes seconds here.
        bash_command="/opt/dbt-venv/bin/dbt build --no-partial-parse --project-dir $DBT_PROJECT_DIR --profiles-dir $DBT_PROFILES_DIR",
        env={"DBT_USE_COLORS": "false"},  # plain text in the Airflow log instead of colour codes
        append_env=True,                  # keep the container's environment and add to it
        # Shares one slot with every raw DAG's COPY INTO task, so dbt never runs while a day
        # is halfway through being reloaded (delete-then-copy leaves a gap in between).
        pool="databricks_raw",
        # A successful build (all tests passed) records a dbt_marts event, which starts publish_site.
        outlets=[DBT_MARTS],
    )


dbt_build()
