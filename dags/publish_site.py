"""Export the marts to JSON and deploy the static site to Firebase Hosting, after every dbt build.

    dbt_build succeeds -> dbt_marts asset event -> this DAG:
      export_site_data: ~10 queries against workspace.marts -> site/public/data/*.json
      deploy_site:      site/dist (the built React app) + fresh data -> Firebase Hosting

The React app itself is built on your machine (cd site && npm run build) and only changes when
you change the frontend. Day to day, only the data files change; the deploy uploads just those.

deploy_site is skipped (not failed) until Firebase is configured in .env (FIREBASE_SITE_ID and
the service-account key at FIREBASE_CREDENTIALS), and while site/dist doesn't exist yet, so
the export still runs and `npm run dev` shows fresh data locally.
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from airflow.sdk import dag, task
from airflow.timetables.assets import AssetTriggeredTimetable

from include.assets import DBT_MARTS

SITE_DIR = Path(os.environ.get("SITE_DIR", "/opt/airflow/site"))


@dag(
    dag_id="publish_site",
    # Batched like dbt_build: several builds in a row (a backfill) give one publish, not many.
    schedule=AssetTriggeredTimetable(DBT_MARTS, batch_asset_events=True),
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["site", "firebase"],
)
def publish_site():

    # Same pool as dbt_build: never read the marts while dbt is replacing them.
    @task(pool="databricks_raw")
    def export_site_data() -> dict:
        from airflow.providers.databricks.hooks.databricks_sql import DatabricksSqlHook

        from include.common.pipeline import DATABRICKS_CONN_ID
        from include.site.export import build_files, dbt_vars, run_queries, write_files

        data = run_queries(DatabricksSqlHook(databricks_conn_id=DATABRICKS_CONN_ID))
        files = build_files(data, dbt_vars())
        written = write_files(files, SITE_DIR / "public" / "data")
        as_of = files["meta.json"]["as_of"]
        print(f"wrote {len(written)} files to {SITE_DIR / 'public' / 'data'}, data as of {as_of}, "
              f"{len(data['findings'])} findings")
        return {"as_of": as_of, "files": len(written)}

    @task
    def deploy_site(exported: dict) -> dict:
        from airflow.exceptions import AirflowSkipException

        from include.site.firebase_hosting import deploy

        site_id = os.environ.get("FIREBASE_SITE_ID")
        creds = os.environ.get("FIREBASE_CREDENTIALS", "/opt/airflow/secrets/firebase-service-account.json")
        dist = SITE_DIR / "dist"
        if not site_id or not Path(creds).is_file():
            raise AirflowSkipException("Firebase not configured: set FIREBASE_SITE_ID and put the "
                                       f"service-account key at {creds}")
        if not (dist / "index.html").is_file():
            raise AirflowSkipException(f"{dist} has no build: run `npm run build` in site/ first")

        # The build in dist/ has the data from the last time you built; overwrite it with today's.
        shutil.rmtree(dist / "data", ignore_errors=True)
        shutil.copytree(SITE_DIR / "public" / "data", dist / "data")

        result = deploy(dist, site_id, creds, message=f"data as of {exported['as_of']}")
        print(f"deployed {result['files']} files ({result['uploaded']} uploaded) to {result['url']}")
        return result

    deploy_site(export_site_data())


publish_site()
