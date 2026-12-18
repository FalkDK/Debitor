"""Shared, UI-independent debtor analysis. Coupon values are percentage points."""
from pathlib import Path
import xml.etree.ElementTree as ET

import pandas as pd

ISSUERS = {
    "DLR": "DLR Kredit A/S", "Jyske": "Jyske Realkredit A/S",
    "Nordea": "Nordea Kredit Realkreditaktieselskab",
    "Nykredit": "Nykredit Realkredit A/S", "RD": "Realkredit Danmark A/S",
}
KEYS = ["company", "isin", "published_date"]


def load_local_prepayments(directory='Data'):
    records=[]
    publications=[]
    for path in sorted(Path(directory).rglob('*.xml')):
        date,separator,issuer=path.stem.partition('_')
        if not separator:
            continue
        root=ET.parse(path).getroot()
        if root.tag.split('}')[-1]!='ekstraordindfrielser':
            continue
        company=ISSUERS.get(issuer,issuer)
        publications.append(dict(company=company,published_date=date))
        for item in root.findall('.//{*}ekstraordindfrielse'):
            records.append(dict(company=company,published_date=date,isin=item.findtext('{*}isin'),
                termin_dato=item.findtext('{*}termin_dato'),indfrielses_beloeb=float(item.findtext('{*}indfrielses_beloeb'))))
    frame=pd.DataFrame(records,columns=KEYS+['termin_dato','indfrielses_beloeb']).drop_duplicates()
    frame.attrs['publications']=list({(r['company'],r['published_date']):r for r in publications}.values())
    return frame


def load_local_cashflows(directory="Data"):
    latest = {}
    for path in sorted(Path(directory).rglob("*.xml")):
        date, separator, issuer = path.stem.partition("_")
        if not separator:
            continue
        root = ET.parse(path).getroot()
        records = []
        for series in root.iter():
            if series.tag.split("}")[-1] != "ydelsesraekke":
                continue
            children = {child.tag.split("}")[-1]: child for child in series}
            isin = children.get("isin")
            for term in series.iter():
                if term.tag.split("}")[-1] != "termin":
                    continue
                fields = {child.tag.split("}")[-1]: child.text for child in term}
                records.append(dict(isin=isin.text if isin is not None else None,
                                    company=ISSUERS.get(issuer, issuer), published_date=date,
                                    terminsdato=fields["terminsdato"],
                                    afdrag_belob=float(fields["afdrag_belob"]),
                                    rente_belob=float(fields["rente_belob"])))
        if records and (issuer not in latest or date > latest[issuer][0]):
            latest[issuer] = (date, records)
    return pd.DataFrame([row for _, rows in latest.values() for row in rows],
                        columns=KEYS + ["terminsdato", "afdrag_belob", "rente_belob"])


def load_local_debtors(directory="Data"):
    """Select the latest debtor document per issuer, ignoring cashflow XML."""
    latest = {}
    for path in sorted(Path(directory).glob("*.xml")):
        date, separator, issuer = path.stem.partition("_")
        if not separator:
            continue
        root = ET.parse(path).getroot()
        records = []
        for element in root.iter():
            if element.tag.split("}")[-1] != "debitormasse":
                continue
            values = {child.tag.split("}")[-1]: child.text for child in element}
            record = {
                "isin": values.get("isin"), "laan_gruppe": values.get("laan_gruppe"),
                "restgaeldinterval": int(values.get("restgaeldinterval") or 0),
                "company": ISSUERS.get(issuer, issuer), "published_date": date,
            }
            for child in element:
                if child.tag.split("}")[-1] == "D":
                    for field in child:
                        record[field.tag.split("}")[-1]] = float(field.text or 0)
            records.append(record)
        if records and (issuer not in latest or date > latest[issuer][0]):
            latest[issuer] = (date, records)
    if not latest:
        raise ValueError(f"No debtor XML documents found in {directory}.")
    return pd.DataFrame([row for _, rows in latest.values() for row in rows])


def select_bonds(df, reference=None, coupon=None, maturity=None, issuers=(), isins=(), segment="all"):
    selected = df.copy()
    if segment not in ["all", "private", "business"]:
        raise ValueError("Segment must be all, private or business.")
    if segment != "all":
        selected = selected[selected.laan_gruppe == {"private":"A", "business":"B"}[segment]]
    if issuers:
        mask = pd.Series(False, index=selected.index)
        for issuer in issuers:
            mask |= selected.company.str.contains(issuer, case=False, regex=False)
        selected = selected[mask]
    if isins:
        selected = selected[selected["isin"].isin(isins)]
    if coupon is not None or maturity is not None:
        if reference is None or reference.empty:
            raise ValueError("Coupon/maturity search needs --reference CSV (isin,coupon_pct,maturity_date).")
        ref = reference.copy()
        if coupon is not None:
            ref = ref[(pd.to_numeric(ref.coupon_pct, errors="coerce") - coupon).abs() < 1e-8]
        if maturity is not None:
            years = pd.to_numeric(ref["maturity_year"], errors="coerce") if "maturity_year" in ref else pd.Series(float("nan"), index=ref.index)
            if "maturity_date" in ref:
                years = years.fillna(pd.to_datetime(ref.maturity_date, errors="coerce").dt.year)
            ref = ref[years == maturity]
        selected = selected[selected["isin"].isin(ref["isin"])]
    return selected


def comparison(df):
    """Use A/B borrower groups; exclude the separate C prepayment category."""
    data = df[df.laan_gruppe.isin(["A", "B"])].copy()
    for col in ["restgaeld_obl", "restgaeld_obl_kontant", "antal_obl_laan", "antal_kontant_laan"]:
        data[col] = pd.to_numeric(data[col], errors="coerce").fillna(0)
    data["debt_dkk"] = data.restgaeld_obl + data.restgaeld_obl_kontant
    data["loan_count"] = data.antal_obl_laan + data.antal_kontant_laan
    data["private_debt"] = data.debt_dkk.where(data.laan_gruppe == "A", 0)
    result = data.groupby(KEYS, as_index=False)[["debt_dkk", "loan_count", "private_debt", "restgaeld_obl_kontant", "antal_kontant_laan"]].sum()
    denominator = result.debt_dkk.replace(0, float("nan"))
    result["private_pct"] = 100 * result.pop("private_debt") / denominator
    result["commercial_pct"] = 100 - result.private_pct
    result["average_loan_dkk"] = result.debt_dkk / result.loan_count.replace(0, float("nan"))
    result["cash_loan_balance_dkk"] = result.pop("restgaeld_obl_kontant")
    result["cash_loan_pct"] = 100 * result.cash_loan_balance_dkk / denominator
    result["cash_loan_count"] = result.pop("antal_kontant_laan")
    result["cash_loan_count_pct"] = 100 * result.cash_loan_count / result.loan_count.replace(0, float("nan"))
    return result.sort_values(["company", "isin"])


def distribution(df):
    data = df[df.laan_gruppe.isin(["A", "B"])].copy()
    data["debt_dkk"] = data.restgaeld_obl.fillna(0) + data.restgaeld_obl_kontant.fillna(0)
    result = data.groupby(KEYS + ["restgaeldinterval"], as_index=False).debt_dkk.sum()
    total = result.groupby(KEYS).debt_dkk.transform("sum").replace(0, float("nan"))
    result["share_pct"] = 100 * result.debt_dkk / total
    return result
