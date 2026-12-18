"""Read Nykredit's public embedded bond-data catalogue, without scraping names."""
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from urllib.parse import urljoin

import pandas as pd
import requests
from pathlib import Path
from debitor.paths import DATA_DIR

SOURCE_URL = "https://www.nykredit.com/en-gb/investor-relations/bond-issuance/bond-data/"


class CouponYearMismatch(ValueError):
    """The issuer's last coupon cannot serve as a maturity proxy."""


def parse_last_coupon_date(content,isin):
    """Read the issuer's explicit final coupon date; do not infer it from names."""
    from io import BytesIO
    info=pd.read_excel(BytesIO(content),sheet_name='Basic information',header=None)
    fields={str(row[0]).strip():row[1] for row in info.itertuples(index=False,name=None) if len(row)>1}
    if str(fields.get('ID code / ISIN','')).strip()!=isin:
        raise ValueError('Nykredit workbook ISIN does not match the requested bond.')
    date=pd.to_datetime(fields.get('Last coupon date (dd-mm-yyyy)'),dayfirst=True,errors='coerce')
    if pd.isna(date):
        raise ValueError('Nykredit workbook has no consistent final coupon date.')
    if date.year != int(fields['Maturity year']):
        raise CouponYearMismatch('Final coupon date is inconsistent with the maturity year.')
    return date.date().isoformat()


def with_cached_coupon_dates(frame):
    path=DATA_DIR/'nykredit_coupon_dates.csv'
    if not path.exists() or 'issuer' not in frame or frame.empty:
        return frame
    dates=pd.read_csv(path,dtype={'isin':str}).drop_duplicates('isin',keep='last').set_index('isin')
    result=frame.copy()
    mask=result.issuer.fillna('').str.contains('Nykredit',case=False)
    for column in ['last_coupon_date','last_coupon_source_url']:
        if column not in result:
            result[column]=None
        cached=result.loc[mask,'isin'].map(dates[column])
        cached_year=pd.to_datetime(result.loc[mask,'isin'].map(dates['last_coupon_date']),errors='coerce').dt.year
        year=pd.to_numeric(result.loc[mask,'maturity_year'],errors='coerce') if 'maturity_year' in result else pd.Series(index=cached.index,dtype=float)
        cached=cached.where(year.isna() | cached_year.eq(year))
        result.loc[mask,column]=result.loc[mask,column].combine_first(cached)
    return result


def refresh_coupon_dates(frame,progress=None,cache_path=None):
    """Fill every catalogue bond, preserve good cached dates on individual errors."""
    from concurrent.futures import ThreadPoolExecutor
    import os
    import tempfile
    path=Path(cache_path) if cache_path else DATA_DIR/'nykredit_coupon_dates.csv'
    cached=pd.read_csv(path,dtype={'isin':str}) if path.exists() else pd.DataFrame(columns=['isin','last_coupon_date','last_coupon_source_url'])
    cached_dates=pd.to_datetime(cached.last_coupon_date,errors='coerce')
    catalogue_year=cached['isin'].map(frame.set_index('isin').maturity_year)
    valid=set(cached.loc[cached_dates.notna() & cached_dates.dt.year.eq(pd.to_numeric(catalogue_year,errors='coerce')),'isin'])
    pending=frame[~frame['isin'].isin(valid)]
    def fetch(row):
        try:
            response=requests.get(row['download_url'],timeout=30)
            response.raise_for_status()
            date=parse_last_coupon_date(response.content,row['isin'])
            return dict(isin=row['isin'],last_coupon_date=date,last_coupon_source_url=row['download_url']),None
        except Exception as exc:
            return None,dict(isin=row['isin'],error=type(exc).__name__)
    records=[]
    errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for index,(record,error) in enumerate(pool.map(fetch,pending.to_dict('records')),1):
            if record:
                records.append(record)
            if error:
                errors.append(error)
            if progress and (index%20==0 or index==len(pending)):
                progress(f'Nykredit maturity dates: {index}/{len(pending)} checked; {len(errors)} unresolved')
    merged=pd.concat([cached,pd.DataFrame(records)],ignore_index=True).drop_duplicates('isin',keep='last')
    path.parent.mkdir(parents=True,exist_ok=True)
    handle,temporary=tempfile.mkstemp(prefix='.nykredit-dates-',suffix='.csv',dir=path.parent)
    os.close(handle)
    try:
        merged.to_csv(temporary,index=False)
        os.replace(temporary,path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    result=frame.copy()
    indexed=merged.set_index('isin')
    for column in ['last_coupon_date','last_coupon_source_url']:
        result[column]=result['isin'].map(indexed[column])
    from debitor.data.maturity_reference import maturity_metadata
    result=maturity_metadata(result)
    unresolved=set(result.loc[result.maturity_effective_date.isna(),'isin'])
    result.attrs['maturity_errors']=[error for error in errors if error['isin'] in unresolved]
    return result


def parse_catalogue(html):
    class CatalogueParser(HTMLParser):
        records = None

        def handle_starttag(self, tag, attrs):
            if tag == "bond-data-block":
                self.records = json.loads(dict(attrs)["attrs"])["BondDataFiles"]

    parser = CatalogueParser()
    parser.feed(html)
    if not parser.records:
        raise ValueError("Nykredit bond catalogue not found; page format may have changed.")
    timestamp = datetime.now(timezone.utc).isoformat()
    return pd.DataFrame([
        dict(isin=row["Isin"], issuer="Nykredit Realkredit A/S",
             instrument_name=row["ShortName"].strip(), coupon_pct=row["CouponRate"],
             maturity_year=row["MaturityYear"], currency=row["CurrencyDenomination"],
             fixed_coupon=row["FixedCoupon"], callable=row["CallableBond"],
             open_bond=row["OpenBond"], outstanding_dkk=row["CirculatingVolume"] if row["CurrencyDenomination"] == "DKK" else None,
             download_url=urljoin(SOURCE_URL, row["FileUri"]), source_url=SOURCE_URL,
             retrieved_at=timestamp)
        for row in parser.records
    ])


def fetch_reference(progress=None):
    response = requests.get(SOURCE_URL, timeout=30)
    response.raise_for_status()
    return refresh_coupon_dates(parse_catalogue(response.text),progress=progress)
