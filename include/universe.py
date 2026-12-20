"""The watchlist: which tickers every source pulls (Tiingo prices, Finnhub news, SEC fundamentals).

One list on purpose, so prices, news and fundamentals always cover the same companies.

Size it for Tiingo's free tier (50 requests/hour, 1,000/day): the daily price DAG makes one
request per ticker, paced at TIINGO_SECONDS_PER_REQUEST (90s = 40/hour), so 40 tickers take
about an hour. Adding a ticker? Also run tiingo_history_to_s3 for just that ticker
(trigger it with params {"tickers": ["NEW"]}) so it gets its back history.

Use Tiingo's spelling for share classes: BRK-B, not BRK.B.
"""

WATCHLIST: list[str] = [
    # Broad market + rates/credit/commodity proxies (ETFs work on Tiingo too)
    "SPY", "QQQ", "IWM", "TLT", "HYG", "GLD",
    # Tech / communication
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "AVGO",
    # Financials
    "JPM", "BAC", "GS", "BRK-B", "V",
    # Health care
    "UNH", "JNJ", "LLY", "PFE",
    # Consumer
    "WMT", "COST", "PG", "KO", "MCD", "HD",
    # Industrials / energy / materials / utilities
    "CAT", "GE", "XOM", "CVX", "LIN", "NEE",
]
