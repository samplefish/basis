"""A small Finnhub client for company news.

Free tier: 60 calls/minute, about 1 year of news history, ~250 articles per response.
Tasks run in the 1-slot "finnhub_api" pool and the client holds the slot for
`seconds_per_request` (default 1.2s), so at most ~50/minute. Same pacing idea as the Tiingo client.
On HTTP 429 it raises FinnhubRateLimited and the Airflow retry tries later.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://finnhub.io/api/v1"


class FinnhubError(RuntimeError):
    """An error retrying won't fix (bad key, bad symbol)."""


class FinnhubRateLimited(FinnhubError):
    """Over 60 calls/minute."""


class FinnhubClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        seconds_per_request: float = 1.2,
        max_retries: int = 3,
        timeout: float = 60,
        session: requests.Session | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        api_key = api_key or os.environ.get("FINNHUB_API_KEY")
        if not api_key:
            raise FinnhubError("FINNHUB_API_KEY is not set (add it to .env, then docker compose up -d --force-recreate)")
        self.seconds_per_request = seconds_per_request
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        # Header auth: the key stays out of URLs, logs and the stored _meta.
        self.session.headers.update({"X-Finnhub-Token": api_key})
        self._sleep = sleep
        self._clock = clock

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        url = BASE_URL + path
        started = self._clock()
        try:
            for attempt in range(1, self.max_retries + 1):
                try:
                    resp = self.session.get(url, params=params, timeout=self.timeout)
                except (requests.ConnectionError, requests.Timeout) as e:
                    if attempt == self.max_retries:
                        raise
                    log.warning("Finnhub %s: %s; retry %d/%d", path, e, attempt, self.max_retries)
                    self._sleep(5 * attempt)
                    continue
                if resp.status_code == 429:
                    raise FinnhubRateLimited(f"Finnhub rate limit hit on {path}")
                if resp.status_code >= 500 and attempt < self.max_retries:
                    log.warning("Finnhub %s: HTTP %d; retry %d/%d", path, resp.status_code, attempt, self.max_retries)
                    self._sleep(10 * attempt)
                    continue
                if resp.status_code != 200:
                    raise FinnhubError(f"Finnhub {path} {params}: HTTP {resp.status_code}: {resp.text[:200]}")
                body = resp.json()
                if isinstance(body, dict) and "error" in body:
                    raise FinnhubError(f"Finnhub {path} {params}: {body['error']}")
                return body
            raise FinnhubError(f"Finnhub {path}: gave up after {self.max_retries} attempts")
        finally:
            wait = self.seconds_per_request - (self._clock() - started)
            if wait > 0:
                self._sleep(wait)

    def company_news(self, ticker: str, start: date, end: date) -> tuple[str, dict, list[dict]]:
        """Articles about one company published between start and end (inclusive), newest first."""
        params = {"symbol": ticker, "from": start.isoformat(), "to": end.isoformat()}
        return BASE_URL + "/company-news", params, self._get("/company-news", params)
