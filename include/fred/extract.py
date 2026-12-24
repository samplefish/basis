"""Pull FRED series and write them raw. One function call = one FRED request."""

from __future__ import annotations

from datetime import date

from include.common.databricks_load import RawTable
from include.common.storage import Storage, entity_key, envelope
from include.fred import SERIES_INFO, SOURCE
from include.fred.client import FredClient


def extract_observations(client: FredClient, storage: Storage, table: RawTable, day: date,
                         series_id: str, start: date | None, end: date | None) -> str:
    """Write <table>/date=<day>/series_id=<ID>.json. start=None means the series' full history."""
    url, params, payload = client.observations(series_id, start, end)
    key = entity_key(SOURCE, table.dataset, day, "series_id", series_id)
    storage.write_json(key, envelope(payload, source=SOURCE, url=url, params=params))
    print(f"{series_id}: {len(payload.get('observations', []))} observations "
          f"({start or 'start'} to {end or 'latest'}) -> {storage.describe(key)}")
    return key


def extract_series_info(client: FredClient, storage: Storage, day: date, series_id: str) -> str:
    url, params, payload = client.series(series_id)
    key = entity_key(SOURCE, SERIES_INFO.dataset, day, "series_id", series_id)
    storage.write_json(key, envelope(payload, source=SOURCE, url=url, params=params))
    return key
