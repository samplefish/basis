"""Finnhub company news: client (pacing, retries) and extract functions."""

from include.common.databricks_load import RawTable

SOURCE = "finnhub"

COMPANY_NEWS = RawTable(SOURCE, "company_news", entity="ticker")
RAW_TABLES = [COMPANY_NEWS]

# company-news returns at most ~250 articles per request, newest first, and silently drops the
# rest (tested: a 7-day AAPL request only went back 5 days). A response this long probably hit
# the cap, so it gets flagged in the manifest.
NEWS_RESPONSE_CAP = 245
