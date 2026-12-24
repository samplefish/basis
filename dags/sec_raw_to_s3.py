"""SEC EDGAR -> S3 raw JSON -> Databricks volume -> workspace.raw.sec_company_tickers / sec_companyfacts.

Weekly (Saturdays 12:00 UTC), each run writes a full snapshot into the partition of its run day:

    s3://$S3_BUCKET/raw/sec/company_tickers/date=YYYY-MM-DD/company_tickers.json
    s3://$S3_BUCKET/raw/sec/companyfacts/date=YYYY-MM-DD/cik=0000320193.json

Why weekly, and why no history DAG:
- companyfacts returns a company's *entire* XBRL history in one file (~4 MB), so a single run is
  already a full backfill.
- Companies file 10-Qs/10-Ks a few times a year, and every fact carries its `filed` date, so a
  weekly snapshot loses nothing for point-in-time analysis. A daily pull would store ~110 MB/day
  of mostly identical files. Need a fresh snapshot now (e.g. right after an earnings filing)?
  Trigger the DAG by hand.

Tickers without SEC fundamentals (most ETFs) are skipped and listed in the manifest, not errors.
Re-running a day is safe: same keys get overwritten, finalize deletes files this run didn't write,
and each raw table's rows for the day are replaced.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from airflow.sdk import Param, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from include.assets import SEC_RAW_TABLES
from include.sec import COMPANY_TICKERS, COMPANYFACTS, RAW_TABLES, SOURCE


def _day(dag_run) -> date:
    # A snapshot "as of" the day it was taken. run_after is always set, also on manual runs.
    return dag_run.run_after.date()


@dag(
    dag_id="sec_raw_to_s3",
    schedule=CronTriggerTimetable("0 12 * * 6", timezone="UTC"),  # Saturdays 12:00 UTC
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
    params={
        "storage": Param("s3", enum=["s3", "local"], description="local = write to data/raw instead of S3"),
        "tickers": Param(None, type=["null", "array"],
                         description="Override the watchlist, e.g. [\"AAPL\"]. Empty = include/universe.py"),
    },
    tags=["sec", "raw", "s3", "databricks"],
)
def sec_raw_to_s3():

    # In the sec_api pool too: it's an SEC request like the others.
    @task(pool="sec_api")
    def company_tickers(dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.sec.client import SecClient
        from include.sec.extract import extract_company_tickers
        from include.universe import WATCHLIST

        return extract_company_tickers(SecClient(), make_storage(params["storage"]), _day(dag_run),
                                       params["tickers"] or WATCHLIST)

    @task
    def companies_of(resolved: dict) -> list[dict]:
        return resolved["companies"]

    # One task per company. The 4-slot sec_api pool + the client's 1s pacing keep us at
    # ~4 requests/second at most, well under SEC's 10 (see include/sec/client.py).
    @task(pool="sec_api", retries=3, retry_delay=timedelta(minutes=10))
    def extract(company: dict, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.sec.client import SecClient
        from include.sec.extract import extract_companyfacts

        key = extract_companyfacts(SecClient(), make_storage(params["storage"]), _day(dag_run),
                                   company["cik"], company["tickers"])
        # Always return a dict, never bare None: a task returning None pushes no XCom, and the
        # collected list in finalize would silently be shorter than the company list.
        return {**company, "key": key}

    # Finalizes both datasets' partitions. none_failed: see tiingo_raw_to_s3.
    @task(trigger_rule="none_failed")
    def finalize(written, resolved: dict, dag_run=None, params=None) -> dict:
        from include.common.pipeline import make_storage
        from include.common.storage import finalize_partition

        day = _day(dag_run)
        storage = make_storage(params["storage"])
        results = list(written or [])
        fact_keys = [r["key"] for r in results if r["key"]]
        base = {"day": day.isoformat(), "airflow_run_id": dag_run.run_id,
                "finalized_at": datetime.now(timezone.utc).isoformat()}

        finalize_partition(storage, SOURCE, COMPANY_TICKERS.dataset, day, [resolved["key"]], base)
        no_facts = [{"cik": r["cik"], "tickers": r["tickers"]} for r in results if not r["key"]]
        stale = finalize_partition(storage, SOURCE, COMPANYFACTS.dataset, day, fact_keys, {
            **base,
            "companies": resolved["companies"],
            "not_in_sec_ticker_list": resolved["unmapped"],
            "no_xbrl_facts": no_facts,
        })
        print(f"{day}: {len(fact_keys)} companyfacts files; no facts for {no_facts}; "
              f"not in SEC list: {resolved['unmapped']}; {len(stale)} stale deleted")
        return {"day": day.isoformat()}

    @task
    def copy_to_volume(finalized: dict, params=None) -> dict:
        from include.common.pipeline import copy_partition_to_volume

        day = date.fromisoformat(finalized["day"])
        return {t.name: copy_partition_to_volume(params["storage"], t, day) for t in RAW_TABLES}

    @task(outlets=[SEC_RAW_TABLES], pool="databricks_raw")
    def copy_into_raw_tables(synced: dict) -> dict:
        from include.common.pipeline import load_raw_table

        return {t.name: load_raw_table(t, synced[t.name]) for t in RAW_TABLES}

    resolved = company_tickers()
    written = extract.expand(company=companies_of(resolved))
    copy_into_raw_tables(copy_to_volume(finalize(written, resolved)))


sec_raw_to_s3()
