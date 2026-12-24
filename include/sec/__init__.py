"""SEC EDGAR: ticker <-> CIK map (company_tickers.json) and XBRL company facts (fundamentals)."""

from include.common.databricks_load import RawTable

SOURCE = "sec"

# One file per run: SEC's whole ticker -> CIK -> name list (~10k companies, ~1 MB).
COMPANY_TICKERS = RawTable(SOURCE, "company_tickers")
# One file per company: every XBRL fact it has ever filed (~4 MB for a large company).
COMPANYFACTS = RawTable(SOURCE, "companyfacts", entity="cik")

RAW_TABLES = [COMPANY_TICKERS, COMPANYFACTS]


def pad_cik(cik: int | str) -> str:
    """SEC's URLs and our file names use the 10-digit zero-padded CIK: 320193 -> 0000320193."""
    return f"{int(cik):010d}"
