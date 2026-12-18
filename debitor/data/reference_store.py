"""Debitor-owned reference table, mapped to Nasdaq records by exact ISIN."""
import json

import pandas as pd
from sqlalchemy import Column, Date, Float, Integer, JSON, MetaData, String, Table, Text, inspect, select

metadata = MetaData()
bond_reference = Table(
    "debitor_bond_reference", metadata,
    Column("isin", String(12), primary_key=True),
    Column("issuer", String(255)),
    Column("instrument_name", Text),
    Column("coupon_pct", Float),
    Column("maturity_year", Integer),
    Column("maturity_date", Date),
    Column("source_url", Text),
    Column("payload", JSON, nullable=False),
)


def save_reference(frame, engine):
    """Transactional upsert; retain other ISINs and all source metadata."""
    if frame.empty or not {"isin", "coupon_pct"}.issubset(frame):
        raise ValueError("Reference import needs ISIN and coupon columns and at least one row.")
    frame = frame.copy()
    frame['isin'] = frame['isin'].str.strip().str.upper()
    if frame['isin'].isna().any() or frame['isin'].duplicated().any():
        raise ValueError("Reference ISINs must be present and unique.")
    if not frame['isin'].str.fullmatch(r"[A-Z]{2}[A-Z0-9]{10}").all():
        raise ValueError("Invalid ISIN in reference data.")
    records = []
    for payload in json.loads(frame.to_json(orient="records", date_format="iso")):
        date = pd.to_datetime(payload.get("maturity_date"), errors="coerce")
        year = payload.get("maturity_year")
        if year is None and not pd.isna(date):
            year = date.year
        records.append(dict(isin=payload["isin"], issuer=payload.get("issuer"),
                            instrument_name=payload.get("instrument_name"), coupon_pct=payload.get("coupon_pct"),
                            maturity_year=int(year) if year is not None else None,
                            maturity_date=date.date() if not pd.isna(date) else None,
                            source_url=payload.get("source_url"), payload=payload))
    with engine.begin() as connection:
        metadata.create_all(connection)
        if engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif engine.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise ValueError("Reference storage supports PostgreSQL and SQLite.")
        statement = insert(bond_reference)
        connection.execute(statement.on_conflict_do_update(
            index_elements=[bond_reference.c.isin],
            set_={col.name: statement.excluded[col.name] for col in bond_reference.columns if col.name != "isin"},
        ), records)
    return len(records)


def load_reference(engine):
    with engine.connect() as connection:
        if not inspect(connection).has_table(bond_reference.name):
            raise ValueError("SQL bond references are missing. Run sync-reference to import the issuer reference CSV.")
        rows = connection.execute(select(bond_reference)).mappings().all()
    records = []
    for row in rows:
        record = dict(row["payload"])
        record.update({key: value for key, value in row.items() if key != "payload"})
        records.append(record)
    return pd.DataFrame(records, columns=list(dict.fromkeys(
        [col.name for col in bond_reference.columns if col.name != "payload"] +
        [key for record in records for key in record]
    )))


def with_outstanding_fallback(reference, debtors):
    """Query-time XML A+B proxy for missing amounts; never overwrite issuer storage."""
    from debitor.providers.nykredit_reference import with_cached_coupon_dates
    from debitor.data.maturity_reference import maturity_metadata
    result = maturity_metadata(with_cached_coupon_dates(reference))
    result['reference_metadata_available'] = True
    missing = debtors.loc[~debtors['isin'].isin(result['isin']),['isin','company']].drop_duplicates('isin').rename(columns={'company':'issuer'})
    if not missing.empty:
        missing['reference_metadata_available'] = False
        result = pd.concat([result,missing],ignore_index=True)
    amounts = pd.to_numeric(result.get('outstanding_dkk',pd.Series(index=result.index,dtype=float)),errors='coerce')
    result['outstanding_reported_dkk'] = amounts
    result['outstanding_dkk'] = amounts
    result['outstanding_source'] = amounts.map(lambda amount: 'Issuer reported' if pd.notna(amount) else None)
    result['outstanding_as_of'] = result.get('source_as_of',pd.Series(index=result.index,dtype=object))
    rows = debtors[debtors.laan_gruppe.isin(['A','B'])].copy()
    if rows.empty:
        return maturity_metadata(result)
    for column in ['restgaeld_obl','restgaeld_obl_kontant']:
        rows[column] = pd.to_numeric(rows[column],errors='coerce')
    rows['balance'] = rows.restgaeld_obl + rows.restgaeld_obl_kontant
    rows['missing'] = rows.balance.isna()
    totals = rows.groupby(['isin','published_date'],as_index=False).agg(balance=('balance','sum'),missing=('missing','any'))
    totals['published_date'] = pd.to_datetime(totals.published_date)
    latest = totals.sort_values('published_date').drop_duplicates('isin',keep='last').set_index('isin')
    usable = latest[~latest.missing & (latest.balance>0)]
    fallback = result.outstanding_dkk.isna() & result['isin'].isin(usable.index)
    result.loc[fallback,'outstanding_dkk'] = result.loc[fallback,'isin'].map(usable.balance)
    result.loc[fallback,'outstanding_source'] = 'XML A+B balance (estimate)'
    result.loc[fallback,'outstanding_as_of'] = result.loc[fallback,'isin'].map(usable.published_date.dt.strftime('%Y-%m-%d'))
    return maturity_metadata(result)


def attach_reference(frame, reference):
    """A left join retains unmatched debtors and never multiplies debtor rows."""
    if reference['isin'].duplicated().any():
        raise ValueError("Duplicate reference ISINs would multiply debtor balances.")
    fields = [name for name in ["isin", "reference_metadata_available", "instrument_name", "coupon_pct", "maturity_date", "maturity_year",
                               "maturity_source_url", "maturity_as_of", "catalogue_maturity_date", "catalogue_maturity_year", "terms_source_url",
                               "maturity_effective_date", "maturity_basis", "last_coupon_date", "last_coupon_source_url", "maturity_year_conflict",
                               "fixed_coupon", "callable", "currency", "outstanding_dkk", "outstanding_reported_dkk", "outstanding_source", "outstanding_as_of", "source_as_of", "coupon_as_of", "source_url"] if name in reference]
    result = frame.merge(reference[fields], on="isin", how="left", validate="many_to_one", indicator="_reference")
    result["reference_mapped"] = result.pop("_reference") == "both"
    if "reference_metadata_available" in result:
        result["reference_mapped"] &= result.pop("reference_metadata_available").fillna(False).astype(bool)
    return result


def mapping_summary(debtors, reference):
    rows = attach_reference(debtors[["company", "isin", "published_date"]].drop_duplicates(), reference)
    rows["known_coupon"] = rows['coupon_pct'].notna()
    years = pd.to_numeric(rows.get("maturity_year", pd.Series(index=rows.index, dtype=float)), errors="coerce")
    dates = pd.to_datetime(rows.get("maturity_date", pd.Series(index=rows.index, dtype=object)), errors="coerce")
    rows["known_maturity"] = years.notna() | dates.notna()
    summary = rows.groupby(["company", "published_date"], as_index=False).agg(
        bonds=("isin", "size"), mapped=("reference_mapped", "sum"),
        known_coupon=("known_coupon", "sum"), known_maturity=("known_maturity", "sum"),
    )
    return summary, rows[~rows.reference_mapped]
