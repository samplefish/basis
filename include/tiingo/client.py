"""A small Tiingo REST client for end-of-day prices.

Free tier limits: 50 requests/hour, 1,000/day, 2 GB/month. The hourly cap is the one that bites.

How we stay under it: pacing, not a token bucket. Each Airflow task is its own process, so an
in-memory rate limiter would forget everything between tasks. Instead:
  1. Every Tiingo task runs in the 1-slot "tiingo_api" Airflow pool, so only one Tiingo
     request is ever in flight, across all DAGs and runs.
  2. The client then holds that slot until `seconds_per_request` has passed since the request
     started (default 90s = at most 40/hour and 960/day, under both caps with headroom for
     ad hoc calls).
Together: a global ceiling on the request rate, however many runs or backfills are queued.

If Tiingo still says we're over the limit (HTTP 429, e.g. after manual testing), the client
raises TiingoRateLimited instead of sleeping for up to an hour inside a task; the Airflow task
fails and its retry (with a long retry_delay) tries again later, freeing the pool meanwhile.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://api.tiingo.com"


class TiingoError(RuntimeError):
    """The API returned an error retrying won't fix (bad ticker, bad token, ...)."""


class TiingoRateLimited(TiingoError):
    """Over the hourly/daily request allocation. Retry much later, not in a tight loop."""


class TiingoClient:
    def __init__(
        self,
        token: str | None = None,
        *,
        seconds_per_request: float | None = None,
        max_retries: int = 3,
        timeout: float = 60,
        session: requests.Session | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        token = token or os.environ.get("TIINGO_API_TOKEN")
        if not token:
            raise TiingoError("TIINGO_API_TOKEN is not set (add it to .env, then docker compose up -d --force-recreate)")
        if seconds_per_request is None:
            seconds_per_request = float(os.environ.get("TIINGO_SECONDS_PER_REQUEST", 90))
        self.seconds_per_request = seconds_per_request
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        # Header auth, so the token never shows up in URLs, logs or the stored _meta.url.
        self.session.headers.update({"Authorization": f"Token {token}", "Content-Type": "application/json"})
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
                    log.warning("Tiingo %s: %s; retry %d/%d", path, e, attempt, self.max_retries)
                    self._sleep(10 * attempt)
                    continue

                if resp.status_code == 429:
                    raise TiingoRateLimited(f"Tiingo rate limit hit on {path}: {resp.text[:200]}")
                if resp.status_code >= 500 and attempt < self.max_retries:
                    log.warning("Tiingo %s: HTTP %d; retry %d/%d", path, resp.status_code, attempt, self.max_retries)
                    self._sleep(10 * attempt)
                    continue
                if resp.status_code != 200:
                    # 404 = unknown ticker, 401/403 = bad token. Not worth retrying.
                    raise TiingoError(f"Tiingo {path}: HTTP {resp.status_code}: {resp.text[:200]}")

                body = resp.json()
                # Some errors come back as 200 + {"detail": "..."} instead of the expected list.
                if isinstance(body, dict) and "detail" in body:
                    detail = str(body["detail"])
                    if "allocation" in detail.lower() or "limit" in detail.lower():
                        raise TiingoRateLimited(f"Tiingo {path}: {detail}")
                    raise TiingoError(f"Tiingo {path}: {detail}")
                return body
            raise TiingoError(f"Tiingo {path}: gave up after {self.max_retries} attempts")
        finally:
            # Pacing (see module docstring): runs on success and failure alike, because a failed
            # request may still count against the allocation.
            wait = self.seconds_per_request - (self._clock() - started)
            if wait > 0:
                log.info("Pacing: holding the tiingo_api slot %.0fs before the next request", wait)
                self._sleep(wait)

    def daily_prices(self, ticker: str, start: date, end: date | None = None) -> tuple[str, dict, list[dict]]:
        """End-of-day rows for one ticker, oldest first. Returns (url, params, rows) so the caller
        can record exactly what was asked for. A range with no trading days returns []."""
        path = f"/tiingo/daily/{ticker.lower()}/prices"
        params = {"startDate": start.isoformat(), "format": "json", "resampleFreq": "daily"}
        if end:
            params["endDate"] = end.isoformat()
        return BASE_URL + path, params, self._get(path, params)
