"""The steps every raw DAG shares, after its extracts: S3 partition -> volume -> raw Delta table.

DAG files wrap these in @task so each source's DAG stays short. Airflow imports live inside the
functions so the dag-processor (which re-parses dags/ every 30s) doesn't pay for them.
"""

from __future__ import annotations

import os
from datetime import date

from include.common.databricks_load import RawTable, create_table_sql, load_statements, sync_partition, target_from_env

# Defined in docker-compose.yml as AIRFLOW_CONN_DATABRICKS_DEFAULT, built from the DATABRICKS_* values in .env.
DATABRICKS_CONN_ID = "databricks_default"


def make_storage(kind: str):
    """'s3' (normal) or 'local' (data/raw, for test runs that shouldn't touch the bucket)."""
    if kind == "local":
        from pathlib import Path
        from include.common.storage import LocalStorage
        return LocalStorage(Path(os.environ["LOCAL_RAW_DIR"]))

    from airflow.providers.amazon.aws.hooks.s3 import S3Hook
    from include.common.storage import S3Storage
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        raise ValueError("S3_BUCKET is not set in .env (or run with storage=local)")
    # The hook reads the "aws_default" Airflow connection (defined in docker-compose.yml).
    return S3Storage(S3Hook(aws_conn_id="aws_default").get_conn(), bucket, prefix="raw")


def copy_partition_to_volume(storage_kind: str, table: RawTable, day: date) -> dict:
    """Mirror one partition into the Databricks volume. Returns {"day", "keys"} for the load step (an XCom)."""
    from include.common.databricks_load import workspace_client

    target = target_from_env()
    keys, stale = sync_partition(make_storage(storage_kind), workspace_client(DATABRICKS_CONN_ID),
                                 target, table.prefix(day))
    print(f"{table.name} {day}: copied {len(keys)} files to {target.volume_path}, deleted {len(stale)} stale: {stale}")
    return {"day": day.isoformat(), "keys": keys}


def load_raw_table(table: RawTable, synced: dict, create_also: list[RawTable] = ()) -> dict:
    """Replace the day's rows in the raw table with the files now in the volume.

    create_also: sibling tables to CREATE IF NOT EXISTS, so dbt models that union a source's
    tables work before every DAG of that source has run once.
    """
    from airflow.providers.common.sql.hooks.handlers import fetch_all_handler
    from airflow.providers.databricks.hooks.databricks_sql import DatabricksSqlHook

    target = target_from_env()
    stmts = [create_table_sql(target, t) for t in create_also if t != table]
    stmts += load_statements(target, table, date.fromisoformat(synced["day"]), synced["keys"])
    # A hook inside @task rather than DatabricksSqlOperator: the SQL depends on the previous
    # task's output (the file list), which is plain Python here and awkward in a template.
    hook = DatabricksSqlHook(databricks_conn_id=DATABRICKS_CONN_ID)
    results = hook.run(stmts, handler=fetch_all_handler, return_last=False)

    loaded = sum(rows[0].num_inserted_rows for sql, rows in zip(stmts, results) if sql.startswith("COPY INTO"))
    print(f"{table.name} {synced['day']}: loaded {loaded} rows from {len(synced['keys'])} files")
    return {"rows_loaded": loaded}
