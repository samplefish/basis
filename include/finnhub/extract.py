"""Pull one ticker's news from Finnhub and write one raw file. One call = one API request."""

from __future__ import annotations

from datetime import date

from include.common.storage import Storage, entity_key, envelope
from include.finnhub import COMPANY_NEWS, NEWS_RESPONSE_CAP, SOURCE
from include.finnhub.client import FinnhubClient


def extract_company_news(client: FinnhubClient, storage: Storage, day: date, ticker: str,
                         start: date, end: date) -> dict:
    """Write finnhub/company_news/date=<day>/ticker=<TICKER>.json. Returns {"ticker", "key",
    "articles", "maybe_truncated"} (a dict, never None: see CLAUDE.md on mapped-task results)."""
    url, params, articles = client.company_news(ticker, start, end)
    key = entity_key(SOURCE, COMPANY_NEWS.dataset, day, "ticker", ticker.upper())
    storage.write_json(key, envelope(articles, source=SOURCE, url=url, params=params))
    truncated = len(articles) >= NEWS_RESPONSE_CAP
    print(f"{ticker}: {len(articles)} articles ({start} to {end}) -> {storage.describe(key)}"
          + ("  WARNING: probably hit Finnhub's ~250-article cap, older articles missing" if truncated else ""))
    return {"ticker": ticker.upper(), "key": key, "articles": len(articles), "maybe_truncated": truncated}
