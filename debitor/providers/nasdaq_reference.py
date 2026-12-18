"""Import bond terms from Nasdaq Copenhagen admission announcements."""
from datetime import datetime, timezone
from html.parser import HTMLParser
import re
from urllib.parse import urlparse

import pandas as pd
import requests

# Starter coverage, not an exhaustive securities directory. Sources include
# multiple amortisation/interest-only variants; keep every ISIN separately.
STARTER_IDS = [
    "beb3b606c8fb8239881ab665378f98f67",  # Nykredit
    "bb7575cd2b3130ef5ef298102994a7049",  # Nykredit OA30
    "bbac52ef597e569e6e44702adbb6508df",  # RD
    "b77e65a7d92b02313ebdaf16465cf9863",  # RD flexible
    "b3e6131537dc0b72a7f7abe12997a038a",  # Nordea
    "b0acc14767d25af37eacb076fd76e894b",  # Jyske
    "b235213d1d59845c911a29ed9ba2f3334",  # DLR
]


class TableParser(HTMLParser):
    """Extract plain table cells without optional HTML parser dependencies."""
    def __init__(self):
        super().__init__()
        self.tables, self.table, self.row, self.cell = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def parse_announcement(html, source_url):
    rows = []
    parser = TableParser()
    parser.feed(html)
    for raw_table in parser.tables:
        if not raw_table:
            continue
        table = pd.DataFrame(raw_table)
        labels = table.iloc[:, 0].astype(str).str.lower()

        def field(pattern):
            matches = table[labels.str.contains(pattern, regex=True)]
            return matches.iloc[0] if len(matches) else None

        isins = field(r"^isin$")
        coupons = field(r"nominal interest rate|årlig nominel rente")
        maturities = field(r"maturity date|udløbsdato")
        issuers = field(r"udsteder|issuer")
        tickers = field(r"instrument name")
        if any(value is None for value in [isins, coupons, maturities, issuers]):
            continue
        for column in range(1, len(table.columns)):
            isin = str(isins.iloc[column]).strip()
            if not re.fullmatch(r"DK[A-Z0-9]{10}", isin):
                continue
            coupon = float(str(coupons.iloc[column]).replace("%", "").replace(",", ".").strip())
            maturity = pd.to_datetime(str(maturities.iloc[column]), dayfirst=True, errors="raise").date().isoformat()
            rows.append(dict(isin=isin, issuer=str(issuers.iloc[column]),
                             instrument_name=str(tickers.iloc[column]) if tickers is not None else "",
                             coupon_pct=coupon, maturity_date=maturity, source_url=source_url,
                             retrieved_at=datetime.now(timezone.utc).isoformat()))
    if not rows:
        raise ValueError(f"No supported bond admission table at {source_url}")
    return pd.DataFrame(rows)


def fetch_reference(urls=None):
    urls = urls or [f"https://view.news.eu.nasdaq.com/view?id={identifier}&lang=en" for identifier in STARTER_IDS]
    frames = []
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "view.news.eu.nasdaq.com":
            raise ValueError("Use an HTTPS Nasdaq announcement URL on view.news.eu.nasdaq.com.")
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        frames.append(parse_announcement(response.text, url))
    result = pd.concat(frames, ignore_index=True)
    return result.drop_duplicates("isin", keep="last").sort_values(["issuer", "isin"])
