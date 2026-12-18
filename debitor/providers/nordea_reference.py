"""Nordea's published EMT catalogue plus explicit fixed-callable bond terms."""
from datetime import datetime
from html.parser import HTMLParser
from io import BytesIO
import json
import re
from urllib.parse import urljoin

import pandas as pd
from pypdf import PdfReader

from debitor.providers.issuer_reference import download, read_table, stamp

INVESTOR_URL = "https://www.nordea.dk/privat/produkter/boliglaan/investor-information.html"
TERMS_URL = "https://www.nordea.com/en/investors/debt-and-rating/nordea-kredit-realkreditaktieselskab"


def discover_sources(investor_html, terms_html):
    class Parser(HTMLParser):
        emt_links = []
        documents = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "a":
                href = values.get("href", "")
                if "emt" in href.lower() and href.lower().endswith(".xlsx"):
                    self.emt_links.append(urljoin(INVESTOR_URL, href))
            if tag == "vue-documents-list":
                self.documents.extend(json.loads(values["first-results"])["results"])

    parser = Parser()
    parser.feed(investor_html)
    parser.feed(terms_html)
    emt_links = sorted(set(parser.emt_links))
    terms = [r for r in parser.documents if "fixed rate callables" in r["name_2"].lower()
             and not r["name_2"].lower().startswith("historic")]
    if not emt_links or len(terms) != 1:
        raise ValueError("Could not identify Nordea's EMT catalogue and current fixed-callable terms.")
    # The published document URL can remain live after the storage URI expires.
    return emt_links[-1], (terms[0].get("url") or terms[0]["uri"]).replace("\\/", "/")


def parse_emt(raw, source_url):
    identifier = "00010_Financial_Instrument_Identifying_Data"
    rows, _ = read_table(raw, "EMT v4", [identifier, "00065_Maturity_Date"])
    records = []
    for row in rows:
        maturity = pd.Timestamp(row["00065_Maturity_Date"])
        records.append(dict(isin=row[identifier].strip(), issuer="Nordea Kredit Realkreditaktieselskab",
                            instrument_name=row["00030_Financial_Instrument_Name"],
                            currency=row["00040_Financial_Instrument_Currency"],
                            maturity_date=maturity.date().isoformat(), maturity_year=maturity.year,
                            source_as_of=pd.Timestamp(row["00050_General_Reference_Date"]).date().isoformat()))
    return stamp(pd.DataFrame(records), source_url)


def parse_fixed_text(text, source_url):
    records = []
    for line in text.splitlines():
        match = re.match(r"^\s*(?:SDRO|RO)\s+(DK\d{10})\s+(\d+(?:[,.]\d+)?)\s*%\s+(.*)$", line)
        if not match:
            continue
        dates = re.findall(r"\b\d{2}-\d{2}-\d{4}\b", match.group(3))
        if len(dates) < 3:
            raise ValueError("Nordea fixed-terms row has insufficient dates.")
        maturity = datetime.strptime(dates[-1], "%d-%m-%Y").date()
        records.append(dict(isin=match.group(1), issuer="Nordea Kredit Realkreditaktieselskab",
                            coupon_pct=float(match.group(2).replace(",", ".")),
                            maturity_date=maturity.isoformat(), maturity_year=maturity.year,
                            fixed_coupon=True, callable=True, terms_source_url=source_url))
    published = re.search(r"Published on\s+(\d{1,2} [A-Za-z]+ \d{4})", text)
    date = datetime.strptime(published.group(1), "%d %B %Y").date().isoformat() if published else None
    frame = stamp(pd.DataFrame(records), source_url, date)
    frame["coupon_as_of"] = date
    return frame


def parse_fixed_pdf(raw, source_url):
    reader = PdfReader(BytesIO(raw))
    text = "\n".join(page.extract_text(extraction_mode="layout") for page in reader.pages)
    return parse_fixed_text(text, source_url)


def combine(catalogue, terms):
    # Contractual maturity comes from the final terms. Retain the EMT value
    # separately: it can contain the issuance closing date (e.g. August 2026).
    catalogue = catalogue.copy()
    for field in ['maturity_date','maturity_year']:
        if field in catalogue:
            raw = 'catalogue_' + field
            if raw not in catalogue:
                catalogue[raw] = catalogue[field]
            else:
                catalogue[raw] = catalogue[raw].where(catalogue[raw].notna(),catalogue[field])
    result = catalogue.set_index("isin").combine_first(terms.set_index("isin")).reset_index()
    indexed = terms.set_index('isin')
    for field in ['maturity_date','maturity_year']:
        verified = result['isin'].map(indexed[field])
        result[field] = verified.where(verified.notna(),result[field])
    verified = result['isin'].isin(indexed.index)
    result.loc[verified,'maturity_source_url'] = result.loc[verified,'isin'].map(indexed.terms_source_url)
    result.loc[verified,'maturity_as_of'] = result.loc[verified,'isin'].map(indexed.source_as_of)
    result["catalogue_source_url"] = result["isin"].map(catalogue.set_index("isin").source_url)
    return result


def fetch_reference():
    emt_url, terms_url = discover_sources(download(INVESTOR_URL).decode("utf-8"),
                                         download(TERMS_URL).decode("utf-8"))
    return combine(parse_emt(download(emt_url), emt_url), parse_fixed_pdf(download(terms_url), terms_url))
