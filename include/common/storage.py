"""Where raw files go: local disk (dev) or S3. Both use the same keys, so data/raw mirrors the bucket.

Key layout, the same for every source:

    <source>/<dataset>/date=YYYY-MM-DD/_manifest.json
    <source>/<dataset>/date=YYYY-MM-DD/<entity>=<value>.json

For example:

    tiingo/daily_prices/date=2026-12-17/ticker=AAPL.json
    sec/companyfacts/date=2026-12-19/cik=0000320193.json
    sec/company_tickers/date=2026-12-19/company_tickers.json
    finnhub/company_news/date=2026-12-17/ticker=AAPL.json
    fred/observations/date=2026-12-17/series_id=DGS10.json

Why it looks like this:
- "name=value" is the Hive partition convention. Databricks (and Athena, Spark, ...) can read the
  value back out of the path, and you can load one day without scanning the whole bucket.
- `date` is the day the Airflow run covers (its data interval start, UTC), not the run time.
  Keys contain no run timestamp, so re-running a day overwrites the same objects instead of
  creating duplicates. That's what makes re-runs safe. Turn on S3 versioning to keep history.
- One file per entity (ticker, CIK, series) keeps files small and lets one failed entity
  be retried without re-pulling the rest.

Every file is an envelope (see `envelope`): {"_meta": {...}, "payload": <API response as-is>}.
The response is never reshaped here; dbt staging models do that. `_meta.extracted_at` is what
dbt's latest_extract macro orders by.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Protocol


def partition_prefix(source: str, dataset: str, day: date) -> str:
    return f"{source}/{dataset}/date={day.isoformat()}/"


def entity_key(source: str, dataset: str, day: date, entity: str, value: str) -> str:
    """Key of one entity's file, e.g. tiingo/daily_prices/date=2026-12-17/ticker=AAPL.json."""
    if "/" in value or not value:
        raise ValueError(f"Bad {entity} value for a file name: {value!r}")
    return f"{partition_prefix(source, dataset, day)}{entity}={value}.json"


def file_key(source: str, dataset: str, day: date, name: str) -> str:
    """Key of a dataset's only file, for single-file datasets, e.g. sec/company_tickers/date=.../company_tickers.json."""
    return f"{partition_prefix(source, dataset, day)}{name}.json"


def manifest_key(source: str, dataset: str, day: date) -> str:
    return f"{partition_prefix(source, dataset, day)}_manifest.json"


def envelope(payload: Any, *, source: str, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Wrap an API response with where and when it came from. Never put secrets in params."""
    return {
        "_meta": {
            "source": source,
            "url": url,
            "params": params or {},
            "extracted_at": datetime.now(timezone.utc).isoformat(),
        },
        "payload": payload,
    }


class Storage(Protocol):
    def write_json(self, key: str, obj: Any) -> None: ...
    def read_bytes(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def list_keys(self, prefix: str) -> list[str]: ...
    def delete_keys(self, keys: list[str]) -> None: ...
    def describe(self, key: str) -> str: ...


def _dumps(obj: Any) -> bytes:
    # Compact (no indent): pretty-printing doubled the size of SEC companyfacts files (3.9 -> 7.8 MB
    # for AAPL), and every byte is stored twice (S3 + volume). To read one, open it in an editor
    # and format it, or: python -m json.tool <file>
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root)

    def write_json(self, key: str, obj: Any) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file, then rename. The rename is atomic, so a crash mid-write
        # never leaves a half-written JSON file behind.
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(_dumps(obj))
        os.replace(tmp, path)

    def read_bytes(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def exists(self, key: str) -> bool:
        return (self.root / key).is_file()

    def list_keys(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())

    def delete_keys(self, keys: list[str]) -> None:
        for key in keys:
            path = self.root / key
            path.unlink(missing_ok=True)
            # Remove folders left empty, so the local tree mirrors S3 (which has no real folders).
            parent = path.parent
            while parent != self.root and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent

    def describe(self, key: str) -> str:
        return str(self.root / key)


class S3Storage:
    """S3 via a boto3 client. The DAG builds the client from an Airflow connection, so this
    module doesn't depend on Airflow and can be tested on its own."""

    def __init__(self, client: Any, bucket: str, prefix: str = "raw"):
        self.client = client
        self.bucket = bucket
        self.prefix = prefix.strip("/") + "/" if prefix else ""

    def _full(self, key: str) -> str:
        return self.prefix + key

    def write_json(self, key: str, obj: Any) -> None:
        # A single PUT replaces the whole object, so readers never see a partial file.
        self.client.put_object(Bucket=self.bucket, Key=self._full(key), Body=_dumps(obj),
                               ContentType="application/json")

    def read_bytes(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._full(key))["Body"].read()

    def exists(self, key: str) -> bool:
        resp = self.client.list_objects_v2(Bucket=self.bucket, Prefix=self._full(key), MaxKeys=1)
        return any(o["Key"] == self._full(key) for o in resp.get("Contents", []))

    def list_keys(self, prefix: str) -> list[str]:
        keys = []
        # list_objects_v2 returns at most 1000 keys per call; the paginator follows the pages.
        for page in self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=self._full(prefix)):
            keys += [o["Key"][len(self.prefix):] for o in page.get("Contents", [])]
        return sorted(keys)

    def delete_keys(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 1000):  # delete_objects takes at most 1000 keys per call
            batch = [{"Key": self._full(k)} for k in keys[i:i + 1000]]
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": batch, "Quiet": True})

    def describe(self, key: str) -> str:
        return f"s3://{self.bucket}/{self._full(key)}"


def finalize_partition(storage: Storage, source: str, dataset: str, day: date,
                       written: list[str], manifest: dict[str, Any], *, delete_stale: bool = True) -> list[str]:
    """Write the partition's manifest, then delete anything in the partition this run didn't write.

    This makes the partition match what the source says *now*, e.g. a ticker dropped from the
    watchlist disappears from a re-run day. Call it only after every extract succeeded, or it
    would delete files that a failed extract simply didn't re-write. Returns the deleted keys.

    delete_stale=False is for additive partitions, where several runs on the same day each add
    a few entities (e.g. the Tiingo history DAG run once for the watchlist, then again for one
    new ticker). Nothing is deleted, and the manifest lists every file in the partition.
    """
    mkey = manifest_key(source, dataset, day)
    present = [k for k in storage.list_keys(partition_prefix(source, dataset, day)) if k != mkey]
    if delete_stale:
        stale = [k for k in present if k not in set(written)]
        files = sorted(written)
    else:
        stale, files = [], sorted(set(present) | set(written))
    storage.write_json(mkey, {**manifest, "files": files, "written_this_run": sorted(written),
                              "deleted_stale": stale})
    storage.delete_keys(stale)
    return stale
