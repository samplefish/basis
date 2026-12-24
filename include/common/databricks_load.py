"""Raw JSON -> Databricks, one (source, dataset, date) partition at a time.

Step 1, sync_partition: copy the partition's files from the raw store (S3) into a Unity Catalog volume:

    /Volumes/workspace/raw/landing/<source>/<dataset>/date=YYYY-MM-DD/...   (same keys as S3)

Step 2, load_statements: SQL that loads those files into a raw Delta table with COPY INTO.
Each table gets one row per file, with the whole JSON envelope in a VARIANT column.

Why the copy goes through Airflow instead of Databricks reading S3 directly: reading S3 from
Databricks needs an IAM role plus a Unity Catalog "storage credential" and "external location".
Pushing the files over the Databricks Files API needs only the workspace token, works the same
on Databricks Free Edition, and keeps all AWS access on the Airflow side.

Both steps are safe to re-run; see the comments on each.
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from datetime import date

from include.common.storage import Storage, partition_prefix

# COPY INTO accepts at most 1000 names in its FILES list.
_MAX_FILES_PER_COPY = 1000


@dataclass(frozen=True)
class RawTable:
    """One raw table per (source, dataset). Example:

        RawTable("tiingo", "daily_prices", entity="ticker")  ->  table tiingo_daily_prices,
        loaded from tiingo/daily_prices/date=.../ticker=*.json, with a `ticker` column.

    `entity` is the "<name>=" part of the file names; its value becomes a STRING column of
    that name. None for single-file datasets (e.g. SEC company_tickers.json).
    """
    source: str
    dataset: str
    entity: str | None = None

    @property
    def name(self) -> str:
        return f"{self.source}_{self.dataset}"

    def prefix(self, day: date) -> str:
        return partition_prefix(self.source, self.dataset, day)


@dataclass(frozen=True)
class Target:
    """Where things go in Unity Catalog's three-level namespace: catalog.schema.object."""
    catalog: str
    schema: str
    volume: str

    @property
    def volume_path(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema}/{self.volume}"

    def table(self, name: str) -> str:
        return f"`{self.catalog}`.`{self.schema}`.`{name}`"


def target_from_env() -> Target:
    return Target(
        catalog=os.environ.get("DATABRICKS_CATALOG") or "workspace",
        schema=os.environ.get("DATABRICKS_SCHEMA") or "raw",
        volume=os.environ.get("DATABRICKS_VOLUME") or "landing",
    )


def workspace_client(conn_id: str):
    """A Databricks SDK client signed in with the same Airflow connection the SQL hook uses.

    The Airflow provider covers SQL but not the Files API, so file uploads go through the SDK.
    Building the client from the connection keeps one source of credentials. The sign-in
    choice copies the provider's rule: no login means the password is a personal access
    token; a login means login/password are a service principal's OAuth client ID/secret.
    """
    from airflow.providers.databricks.hooks.databricks import DatabricksHook
    from databricks.sdk import WorkspaceClient

    hook = DatabricksHook(databricks_conn_id=conn_id)
    conn = hook.databricks_conn
    host = f"https://{hook.host}"  # hook.host has the https:// stripped off
    if not conn.login:
        return WorkspaceClient(host=host, token=conn.password, auth_type="pat")
    return WorkspaceClient(host=host, client_id=conn.login, client_secret=conn.password,
                           auth_type="oauth-m2m")


# ---------------------------------------------------------------- step 1: S3 -> volume

def ensure_volume(w, target: Target) -> None:
    """Create the schema and volume if missing (a managed volume: Databricks owns the storage)."""
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.catalog import VolumeType

    try:
        w.schemas.get(f"{target.catalog}.{target.schema}")
    except NotFound:
        w.schemas.create(name=target.schema, catalog_name=target.catalog)
    try:
        w.volumes.read(f"{target.catalog}.{target.schema}.{target.volume}")
    except NotFound:
        w.volumes.create(catalog_name=target.catalog, schema_name=target.schema,
                         name=target.volume, volume_type=VolumeType.MANAGED)


def _walk(w, path: str) -> tuple[list[str], list[str]]:
    """All file paths and folder paths under a volume folder. Missing folder -> nothing."""
    from databricks.sdk.errors import NotFound

    files, dirs = [], []
    try:
        entries = list(w.files.list_directory_contents(path))
    except NotFound:
        return files, dirs
    for e in entries:
        p = e.path.rstrip("/")
        if e.is_directory:
            dirs.append(p)
            sub_files, sub_dirs = _walk(w, p)
            files += sub_files
            dirs += sub_dirs
        else:
            files.append(p)
    return files, dirs


def sync_partition(storage: Storage, w, target: Target, prefix: str) -> tuple[list[str], list[str]]:
    """Make the volume's copy of one partition (a prefix from RawTable.prefix) identical to the raw store's.

    Re-run safety works like finalize_partition on the S3 side:
      1. Same key in, same path out, uploaded with overwrite=True: re-running replaces files
         instead of adding copies.
      2. Then files in the volume's partition that the source no longer has are deleted.
    Uploads happen before deletes, so a failure partway never leaves the volume with less
    than it had. Returns (keys copied, keys deleted).
    """
    ensure_volume(w, target)
    # finalize_partition already made the S3 partition exactly this run's files plus the
    # manifest, so listing it gives "this run's files".
    keys = storage.list_keys(prefix)
    for key in keys:
        w.files.upload(f"{target.volume_path}/{key}", io.BytesIO(storage.read_bytes(key)), overwrite=True)

    root = target.volume_path + "/"
    existing, dirs = _walk(w, root + prefix.rstrip("/"))
    stale = sorted({p[len(root):] for p in existing} - set(keys))
    for key in stale:
        w.files.delete(root + key)
    if stale:
        # Volumes have real folders (unlike S3), so remove the ones the deletes left empty.
        # Deepest first, so a parent is checked after its children are gone.
        for d in sorted(dirs, key=lambda p: p.count("/"), reverse=True):
            if not any(True for _ in w.files.list_directory_contents(d)):
                w.files.delete_directory(d)
    return keys, stale


# ---------------------------------------------------------------- step 2: volume -> Delta

def _sql_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def create_table_sql(target: Target, table: RawTable) -> str:
    entity_col = (f"\n  `{table.entity}` STRING COMMENT 'From the file name ({table.entity}=<value>.json)',"
                  if table.entity else "")
    return f"""CREATE TABLE IF NOT EXISTS {target.table(table.name)} (
  data               VARIANT   COMMENT 'The whole JSON envelope: _meta (source, url, extracted_at) + payload',
  partition_date     DATE      COMMENT 'The day the Airflow run covered (date= folder)',{entity_col}
  source_file        STRING    COMMENT 'Full volume path of the file',
  source_modified_at TIMESTAMP COMMENT 'When the file was last written to the volume',
  loaded_at          TIMESTAMP COMMENT 'When COPY INTO loaded this row'
) COMMENT 'Raw {table.source} {table.dataset} JSON, one row per file. Loaded by Airflow.'"""


def load_statements(target: Target, table: RawTable, day: date, keys: list[str]) -> list[str]:
    """SQL that makes the raw table's rows for `day` match the partition's files in the volume.

    Why not lean on COPY INTO's own "skip files I've already loaded" tracking: it tracks
    files by path, so a re-pulled file written to the same path (keys are deterministic)
    would be skipped, and the corrected data would never load. Instead:
      DELETE the day's rows, then COPY INTO with force=true from the exact file list.
    Running that twice gives the same rows as running it once, which is what "idempotent" means.

    The two statements aren't one transaction, so if COPY INTO fails, that day is missing
    from the table until the task's automatic retry (or the next run) reloads it.

    _manifest.json is copied to the volume but never loaded: Spark treats files whose names
    start with "_" or "." as hidden, and it's filtered out of the file list below anyway.
    """
    prefix = table.prefix(day)
    source_dir = f"{target.volume_path}/{prefix}".rstrip("/")
    day_sql = f"DATE {_sql_str(day.isoformat())}"
    # FILES paths are relative to the FROM folder.
    files = sorted(k[len(prefix):] for k in keys
                   if k.startswith(prefix) and k.endswith(".json") and not k.rsplit("/", 1)[-1].startswith("_"))

    stmts = [create_table_sql(target, table),
             f"DELETE FROM {target.table(table.name)} WHERE partition_date = {day_sql}"]
    entity_select = (f"\n    regexp_extract(_metadata.file_path, '{table.entity}=([^/]+)\\\\.json$', 1) AS `{table.entity}`,"
                     if table.entity else "")
    # No files today (e.g. a market holiday with nothing to pull): skip COPY INTO, which errors
    # with PATH_NOT_FOUND when nothing matches. The DELETE above still empties the day.
    for i in range(0, len(files), _MAX_FILES_PER_COPY):
        file_list = ", ".join(_sql_str(f) for f in files[i:i + _MAX_FILES_PER_COPY])
        stmts.append(f"""COPY INTO {target.table(table.name)} FROM (
  SELECT
    data,
    {day_sql} AS partition_date,{entity_select}
    _metadata.file_path AS source_file,
    _metadata.file_modification_time AS source_modified_at,
    current_timestamp() AS loaded_at
  FROM {_sql_str(source_dir)}
)
FILEFORMAT = JSON
FILES = ({file_list})
-- multiLine: each file is one JSON document (possibly spanning lines), not one object per line.
-- singleVariantColumn: put the whole document in the `data` VARIANT column instead of
-- inferring a column per field, so a new field from the API can never break the load.
FORMAT_OPTIONS ('multiLine' = 'true', 'singleVariantColumn' = 'data')
-- force: reload even if COPY INTO thinks it has seen these paths (see docstring).
COPY_OPTIONS ('force' = 'true')""")
    return stmts
