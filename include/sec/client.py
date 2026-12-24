"""A small SEC EDGAR client.

SEC's fair-access rules: at most 10 requests/second per IP, and every request must carry a
User-Agent naming you and a contact email (SEC_USER_AGENT in .env). Break either rule and SEC
answers 403 ("Request Rate Threshold Exceeded" / undeclared automated tool) and can block the IP
for a while, so we stay far below the limit rather than near it:
  - every SEC task runs in the 4-slot "sec_api" Airflow pool (created in docker-compose.yml);
  - the client holds each request's slot for at least `seconds_per_request` (default 1s).
So at most ~4 requests/second across all DAGs. Same pacing idea as the Tiingo client (see its
docstring for why an in-memory rate limiter wouldn't work across Airflow tasks).

No API key: SEC data is public.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


class SecError(RuntimeError):
    """An error retrying won't fix soon (blocked, bad request)."""


class SecClient:
    def __init__(
        self,
        user_agent: str | None = None,
        *,
        seconds_per_request: float = 1.0,
        max_retries: int = 3,
        timeout: float = 120,
        session: requests.Session | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        user_agent = user_agent or os.environ.get("SEC_USER_AGENT")
        if not user_agent or "@" not in user_agent:
            raise SecError('SEC_USER_AGENT must be set in .env as "Your Name your.email@example.com"')
        self.seconds_per_request = seconds_per_request
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        # gzip: companyfacts files are ~4 MB of JSON; compressed they're a fraction of that.
        # (requests decompresses automatically.)
        self.session.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self._sleep = sleep
        self._clock = clock

    def get_json(self, url: str, *, missing_ok: bool = False) -> Any | None:
        """GET a JSON document. With missing_ok, a 404 returns None instead of raising
        (companyfacts 404s for companies that don't file XBRL, e.g. most ETFs)."""
        started = self._clock()
        try:
            for attempt in range(1, self.max_retries + 1):
                try:
                    resp = self.session.get(url, timeout=self.timeout)
                except (requests.ConnectionError, requests.Timeout) as e:
                    if attempt == self.max_retries:
                        raise
                    log.warning("SEC %s: %s; retry %d/%d", url, e, attempt, self.max_retries)
                    self._sleep(5 * attempt)
                    continue

                if resp.status_code == 404 and missing_ok:
                    return None
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    log.warning("SEC %s: HTTP %d; retry %d/%d", url, resp.status_code, attempt, self.max_retries)
                    self._sleep(10 * attempt)
                    continue
                if resp.status_code == 403:
                    # Usually a missing/odd User-Agent or too many requests. Retrying right away
                    # makes a block longer, so fail and let the Airflow retry come back later.
                    raise SecError(f"SEC refused {url} (403). Check SEC_USER_AGENT and request rate. "
                                   f"Body: {resp.text[:200]}")
                if resp.status_code != 200:
                    raise SecError(f"SEC {url}: HTTP {resp.status_code}: {resp.text[:200]}")
                return resp.json()
            raise SecError(f"SEC {url}: gave up after {self.max_retries} attempts")
        finally:
            wait = self.seconds_per_request - (self._clock() - started)
            if wait > 0:
                self._sleep(wait)

    def company_tickers(self) -> tuple[str, dict]:
        return TICKERS_URL, self.get_json(TICKERS_URL)

    def companyfacts(self, padded_cik: str) -> tuple[str, dict | None]:
        url = COMPANYFACTS_URL.format(cik=padded_cik)
        return url, self.get_json(url, missing_ok=True)
