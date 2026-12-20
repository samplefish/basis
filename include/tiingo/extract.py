"""Pull one ticker's prices from Tiingo and write one raw file. One call = one API request."""

from __future__ import annotations

from datetime import date

from include.common.databricks_load import RawTable
from include.common.storage import Storage, entity_key, envelope
from include.tiingo import SOURCE
from include.tiingo.client import TiingoClient


def extract_prices(client: TiingoClient, storage: Storage, table: RawTable, day: date,
                   ticker: str, start: date, end: date | None = None) -> str:
    """Write <table>/date=<day>/ticker=<TICKER>.json with Tiingo's rows as-is. Returns the key.

    `day` only names the partition (the day this run covers); `start`/`end` choose the rows.
    An empty list is still written: "asked, and there were no rows" is worth recording.
    """
    url, params, rows = client.daily_prices(ticker, start, end)
    key = entity_key(SOURCE, table.dataset, day, "ticker", ticker.upper())
    storage.write_json(key, envelope(rows, source=SOURCE, url=url, params={"ticker": ticker.upper(), **params}))
    print(f"{ticker}: {len(rows)} rows ({start} to {end or 'latest'}) -> {storage.describe(key)}")
    return key
