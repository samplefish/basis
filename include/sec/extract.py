"""Pull SEC files and write them raw. One function call = one SEC request."""

from __future__ import annotations

from datetime import date

from include.common.storage import Storage, entity_key, envelope, file_key
from include.sec import COMPANY_TICKERS, COMPANYFACTS, SOURCE, pad_cik
from include.sec.client import SecClient


def extract_company_tickers(client: SecClient, storage: Storage, day: date, watchlist: list[str]) -> dict:
    """Write SEC's whole ticker list, and resolve the watchlist to CIKs.

    Returns {"key", "companies": [{"cik", "tickers"}], "unmapped": [tickers]}: small, so it can
    go through XCom to the mapped companyfacts extracts.
    - One company can have several watchlist tickers (GOOGL/GOOG, BRK-A/BRK-B); it's pulled once.
    - Tickers SEC doesn't list (many ETFs: QQQ, IWM, TLT, HYG) are reported, not an error.
    """
    url, payload = client.company_tickers()
    key = file_key(SOURCE, COMPANY_TICKERS.dataset, day, "company_tickers")
    storage.write_json(key, envelope(payload, source=SOURCE, url=url))

    # payload looks like {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
    by_ticker = {row["ticker"].upper(): pad_cik(row["cik_str"]) for row in payload.values()}
    companies: dict[str, list[str]] = {}
    unmapped = []
    for ticker in watchlist:
        cik = by_ticker.get(ticker.upper())
        if cik:
            companies.setdefault(cik, []).append(ticker.upper())
        else:
            unmapped.append(ticker.upper())
    print(f"{len(payload)} SEC tickers -> {storage.describe(key)}; watchlist: {len(companies)} companies, "
          f"not in SEC's list: {unmapped}")
    return {"key": key,
            "companies": [{"cik": c, "tickers": t} for c, t in sorted(companies.items())],
            "unmapped": unmapped}


def extract_companyfacts(client: SecClient, storage: Storage, day: date, cik: str, tickers: list[str]) -> str | None:
    """Write sec/companyfacts/date=<day>/cik=<CIK>.json. Returns the key, or None if SEC has no
    XBRL facts for this company (404, e.g. SPY and GLD trusts): nothing is written."""
    url, payload = client.companyfacts(cik)
    if payload is None:
        print(f"CIK {cik} {tickers}: no XBRL company facts at SEC (404), skipped")
        return None
    key = entity_key(SOURCE, COMPANYFACTS.dataset, day, "cik", cik)
    storage.write_json(key, envelope(payload, source=SOURCE, url=url, params={"cik": cik, "tickers": tickers}))
    print(f"CIK {cik} {tickers} ({payload.get('entityName')}) -> {storage.describe(key)}")
    return key
