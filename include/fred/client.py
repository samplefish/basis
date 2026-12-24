"""A small FRED API client.

The awkward part: FRED only accepts the API key as a query parameter (no header option), so it
ends up in the request URL, and requests puts URLs into its exception messages. Everything this
client raises or logs goes through _redact(), and callers get back the URL *without* parameters
plus the parameters *without* the key, ready to store in _meta.

Rate limit: about 120 requests/minute. Tasks run in the 1-slot "fred_api" pool and the client
holds the slot for `seconds_per_request` (default 0.6s), so at most ~100/minute. Same pacing
idea as the Tiingo client.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://api.stlouisfed.org/fred"


class FredError(RuntimeError):
    """The API returned an error (bad series id, bad key, ...)."""


class FredClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        seconds_per_request: float = 0.6,
        max_retries: int = 3,
        timeout: float = 60,
        session: requests.Session | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self._key = api_key or os.environ.get("FRED_API_KEY")
        if not self._key:
            raise FredError("FRED_API_KEY is not set (add it to .env, then docker compose up -d --force-recreate)")
        self.seconds_per_request = seconds_per_request
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock

    def _redact(self, text: str) -> str:
        return text.replace(self._key, "***")

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        url = BASE_URL + path
        started = self._clock()
        try:
            for attempt in range(1, self.max_retries + 1):
                try:
                    resp = self.session.get(url, params={**params, "api_key": self._key, "file_type": "json"},
                                            timeout=self.timeout)
                except (requests.ConnectionError, requests.Timeout) as e:
                    if attempt == self.max_retries:
                        # "from None": don't chain the original exception, its message has the key in it.
                        raise FredError(self._redact(f"FRED {path}: {e}")) from None
                    log.warning(self._redact(f"FRED {path}: {e}; retry {attempt}/{self.max_retries}"))
                    self._sleep(5 * attempt)
                    continue

                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    log.warning("FRED %s: HTTP %d; retry %d/%d", path, resp.status_code, attempt, self.max_retries)
                    self._sleep(20 * attempt)
                    continue
                if resp.status_code != 200:
                    # FRED explains errors in the body, e.g. {"error_message": "Bad Request. The series does not exist."}
                    raise FredError(self._redact(f"FRED {path} {params}: HTTP {resp.status_code}: {resp.text[:300]}"))
                return resp.json()
            raise FredError(f"FRED {path}: gave up after {self.max_retries} attempts")
        finally:
            wait = self.seconds_per_request - (self._clock() - started)
            if wait > 0:
                self._sleep(wait)

    def observations(self, series_id: str, start: date | None = None, end: date | None = None) -> tuple[str, dict, Any]:
        """Observations of one series (latest vintage). Returns (url, params-without-key, response)."""
        params: dict[str, Any] = {"series_id": series_id}
        if start:
            params["observation_start"] = start.isoformat()
        if end:
            params["observation_end"] = end.isoformat()
        return BASE_URL + "/series/observations", params, self._get("/series/observations", params)

    def series(self, series_id: str) -> tuple[str, dict, Any]:
        """Metadata: title, units, frequency, seasonal adjustment, last_updated."""
        params = {"series_id": series_id}
        return BASE_URL + "/series", params, self._get("/series", params)
