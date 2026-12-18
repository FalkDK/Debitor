"""Independent issuer feeds. Read workbook values; never infer terms from names."""
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess

from openpyxl import load_workbook
import pandas as pd
import requests

DLR_URL = "https://dlr.dk/investor/bond-data/"
RD_URL = "https://rd.dk/-/media/pdf/rd/rd-invest/funding/bond-data/realkreditdanmark_bonddata.xlsx?rev=507327455a9646e4ac4f8d437f49bf5b&hash=4399AE960F47424BFA4580AEBB6D9BCA"
JYSKE_URL = "https://jyskeberegner-api.jyskebank.dk/download/udstedelser.xlsx"


def download_jyske_browser_profile(url):
    """Use Chrome's TLS/HTTP profile for Jyske's public workbook."""
    import sys
    if sys.platform == 'darwin':
        # Some macOS curl_cffi wheels need these symbols loaded explicitly.
        import ctypes
        for framework in ['CoreFoundation', 'Security']:
            ctypes.CDLL(f'/System/Library/Frameworks/{framework}.framework/{framework}',
                        mode=ctypes.RTLD_GLOBAL)
    from curl_cffi import requests as browser_requests
    response = browser_requests.get(url, impersonate='chrome', timeout=40)
    response.raise_for_status()
    if not response.content.startswith(b'PK'):
        raise ValueError('Jyske returned a page instead of an Excel workbook; cached references retained.')
    return response.content


def download(url):
    try:
        response = requests.get(url, timeout=40)
        if response.status_code == 403:
            if url == JYSKE_URL:
                return download_jyske_browser_profile(url)
            raise ValueError("Download denied (HTTP 403 / human verification). Download in your browser and import with --file PATH; cached references are retained.")
        response.raise_for_status()
        return response.content
    except (requests.exceptions.SSLError, requests.exceptions.Timeout):
        # macOS system curl can use a different trusted CA store. Verification
        # remains enabled; never use verify=False or curl --insecure.
        try:
            return subprocess.check_output(["curl", "--fail", "--location", "--silent",
                                            "--show-error", "--max-time", "40", requests.utils.requote_uri(url)])
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 28:
                raise requests.exceptions.Timeout("Issuer download timed out") from exc
            raise


def stamp(frame, url, source_date=None):
    if frame.empty:
        raise ValueError("No bond records found; issuer format may have changed.")
    frame = frame.copy()
    frame["source_url"] = url
    frame["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    if source_date:
        frame["source_as_of"] = source_date
    return frame.drop_duplicates("isin", keep="last")


def parse_dlr(html):
    class Parser(HTMLParser):
        records = None

        def handle_starttag(self, tag, attrs):
            if tag == "dlr-bond-data":
                self.records = json.loads(dict(attrs)["v-bind:bonddata"])

    parser = Parser()
    parser.feed(html)
    if not parser.records:
        raise ValueError("DLR bond catalogue not found.")
    records = []
    for row in parser.records:
        maturity = pd.Timestamp(row["maturity_date"])
        records.append(dict(isin=row["isin"], issuer="DLR Kredit A/S",
                            instrument_name=row["name"], currency=row["currency"],
                            coupon_pct=float(row["coupon_pct"]), maturity_date=maturity.date().isoformat(),
                            maturity_year=maturity.year, fixed_coupon=row["fixed_variable"] == "Fixed",
                            callable=row["bond_characteristics"] == "Callable",
                            repayment_profile=row["ann_type"], outstanding_dkk=float(row["circulating_amount_dkk"]),
                            instrument_url=row.get("url")))
    return stamp(pd.DataFrame(records), DLR_URL)


def read_table(raw, sheet, required):
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        if sheet not in workbook.sheetnames:
            raise ValueError(f"Workbook has no {sheet!r} sheet.")
        rows = list(workbook[sheet].values)
        for index, row in enumerate(rows):
            headers = [str(value or "").split("\n")[0].strip() for value in row]
            if set(required).issubset(headers):
                records = [dict(zip(headers, values)) for values in rows[index + 1:]
                           if values and re.fullmatch(r"[A-Z]{2}[A-Z0-9]{10}", str(values[headers.index(required[0])]).strip())]
                return records, rows[:index]
        raise ValueError("Expected bond columns missing; workbook format may have changed.")
    finally:
        workbook.close()


def parse_rd(raw):
    rows, preamble = read_table(raw, "Bond info", ["ISIN", "Name", "Coupon rate", "Maturity"])
    records = []
    for row in rows:
        maturity = pd.Timestamp(row["Maturity"])
        records.append(dict(isin=row["ISIN"].strip(), issuer="Realkredit Danmark A/S",
                            instrument_name=row["Name"].strip(), currency=row["Currency"],
                            coupon_pct=float(row["Coupon rate"]), maturity_date=maturity.date().isoformat(),
                            maturity_year=maturity.year, fixed_coupon=row["Fixed or floating rate"] == "Fixed",
                            callable=row["Callable"] == "Y", repayment_profile=row["Repayment profile"],
                            outstanding_dkk=float(row["Outstanding amount"]) if row["Currency"] == "DKK" else None))
    publication = next((str(v).removeprefix("Updated ") for row in preamble for v in row if str(v).startswith("Updated ")), None)
    source_date = datetime.strptime(publication, "%d%b%y").date().isoformat() if publication else None
    return stamp(pd.DataFrame(records), RD_URL, source_date)


def parse_jyske(raw):
    rows, preamble = read_table(raw, "Jyske Realkredit", ["ISIN", "Name", "Coupon", "Maturity date"])
    records = []
    for row in rows:
        maturity = pd.Timestamp(row["Maturity date"])
        records.append(dict(isin=row["ISIN"].strip(), issuer="Jyske Realkredit A/S",
                            instrument_name=row["Name"].strip(), currency=row["Currency"],
                            coupon_pct=float(row["Coupon"]), maturity_date=maturity.date().isoformat(),
                            maturity_year=maturity.year, fixed_coupon=row["Coupon type"] == "Fixed",
                            callable=row["Callability"] == "Callable", repayment_profile=row["Amortisation"],
                            interest_only_periods=row["Interest Only Periode"],
                            outstanding_dkk=row["Volume circulating, DKK"]))
    publication = next((str(v).split(": ", 1)[1] for row in preamble for v in row if str(v).startswith("Date of publication: ")), None)
    source_date = datetime.strptime(publication, "%d-%m-%Y").date().isoformat() if publication else None
    return stamp(pd.DataFrame(records), JYSKE_URL, source_date)


def fetch_reference(provider, file=None):
    if provider == "dlr":
        raw = Path(file).read_bytes() if file else download(DLR_URL)
        return parse_dlr(raw.decode("utf-8-sig"))
    url, parse = {"rd": (RD_URL, parse_rd), "jyske": (JYSKE_URL, parse_jyske)}[provider]
    return parse(Path(file).read_bytes() if file else download(url))
