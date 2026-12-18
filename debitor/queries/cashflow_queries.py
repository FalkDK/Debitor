"""Local, explicit principal-timing questions; no generated calculations."""
import argparse
import re


def is_timing_question(text):
    text=text.lower()
    return bool(re.search(r'\bwal\b|weighted average life',text) or
        (re.search(r'cash\s*flow|principal|repayment',text) and
         re.search(r'\bbest\b|earli(?:er|est)|fast(?:er|est)|shortest',text)))


def run_timing_question(text,debtors,defaults,previous=None):
    lower=text.lower()
    if re.search(r'\b(interest|yield|spread|prepayment|business|private|historical|forecast)\b',lower):
        raise ValueError('Best cashflow ranks whole-bond scheduled principal by shortest WAL; interest, spread risk and extraordinary prepayments are separate metrics.')
    follow=bool(re.search(r'\b(those|their|them|these)\b',lower))
    if follow and not previous:
        raise ValueError('Select some bonds first, or specify coupon/maturity, e.g. best cashflow 5-56 RD or Nykredit.')
    request=argparse.Namespace(**vars(defaults))
    request.coupon=None
    request.maturity=None
    request.issuer=[]
    request.isin=list(previous['selected_isins']) if follow else []
    request.segment='all'
    request.command='compare'
    request.cashflow_rank=True
    request.maturity_from=request.maturity_to=None
    request.maturity_month=None
    month_match=re.search(r'\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s*[-/]?\s*(20\d{2}|\d{2})\b',lower)
    if month_match:
        months=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']
        request.maturity_month=months.index(month_match.group(1)[:3])+1
        request.maturity=int(month_match.group(2))+(2000 if len(month_match.group(2))==2 else 0)
        lower=lower[:month_match.start()]+lower[month_match.end():]
    pair=re.search(r'\b(\d+(?:[.,]\d+)?)\s*[-/]\s*(\d{2}|20\d{2})\b',lower)
    years=re.search(r'\b(20\d{2})\s*(?:[-–]|to|and)\s*(20\d{2})\b',lower)
    if years:
        request.maturity_from,request.maturity_to=map(int,years.groups())
        if request.maturity_from>request.maturity_to:
            raise ValueError('Maturity range must run from the earlier year to the later year.')
        lower=lower[:years.start()]+lower[years.end():]
        pair=None
    if pair:
        request.coupon=float(pair.group(1).replace(',','.'))
        request.maturity=int(pair.group(2))+(2000 if len(pair.group(2))==2 else 0)
    else:
        coupon=re.search(r'\b(\d+(?:[.,]\d+)?)\s*%',lower)
        year=re.search(r'\b20\d{2}\b',lower)
        request.coupon=float(coupon.group(1).replace(',','.')) if coupon else None
        request.maturity=int(year.group()) if year else request.maturity
    request.issuer=[name for name in ['nykredit','dlr','jyske','nordea'] if re.search(r'\b'+name+r'\b',lower)]
    if re.search(r'\brd\b|realkredit danmark',lower):
        request.issuer.append('Realkredit Danmark')
    request.isin+=re.findall(r'\bDK[A-Z0-9]{10}\b',text.upper())
    codes=re.findall(r'\b\d{6,7}\b',text)
    if codes:
        from debitor.cli import load_reference
        reference=load_reference(defaults)
        universe=set(reference['isin']) | set(debtors['isin'])
        for code in codes:
            matches=sorted(isin for isin in universe if code in isin)
            if len(matches)!=1:
                raise ValueError(f'Code {code} matches {len(matches)} ISINs. Please use a full ISIN.')
            request.isin+=matches
    top=re.search(r'\btop\s*(\d+)\b',lower)
    if top:
        request.limit=int(top.group(1))
    from debitor.queries.query_filters import explicit_filters
    overrides=explicit_filters(text)
    if 'min_outstanding' in overrides:
        request.min_outstanding=overrides['min_outstanding']
    return rank_timing(request,debtors)


def rank_timing(request,debtors):
    from debitor.cli import load_reference,load_cashflows
    from debitor.data.reference_store import with_outstanding_fallback
    from debitor.analysis.bond_analysis import ISSUERS,select_bonds
    import pandas as pd
    from debitor.analysis.cashflow_analysis import principal_timing
    if not 1<=request.limit<=10000:
        raise ValueError('Ranking limit must be between 1 and 10000.')
    request.segment='all'  # Published cashflows have no borrower-segment split.
    candidates=with_outstanding_fallback(load_reference(request),debtors)
    candidates['company']=candidates.issuer.replace(ISSUERS)
    candidates=select_bonds(candidates,candidates,coupon=request.coupon,maturity=request.maturity,
                            issuers=request.issuer,isins=request.isin)
    if not pd.notna(request.min_outstanding) or request.min_outstanding<0 or request.min_outstanding==float('inf'):
        raise ValueError('Minimum outstanding must be a finite non-negative DKK amount.')
    if request.min_outstanding>0:
        candidates=candidates[pd.to_numeric(candidates.outstanding_dkk,errors='coerce')>=request.min_outstanding]
    publications=debtors.groupby('isin').published_date.max()
    candidates=candidates.copy()
    candidates['published_date']=candidates['isin'].map(publications)
    candidates['segment']='all'
    candidates['share_denominator']='all'
    unknown_months=0
    if getattr(request,'maturity_month',None) is not None and not candidates.empty:
        if 'maturity_date' not in candidates and 'last_coupon_date' not in candidates:
            raise ValueError('Month-specific maturity searches need exact issuer maturity dates.')
        dates=pd.to_datetime(candidates.get('maturity_date',pd.Series(index=candidates.index,dtype=object)),errors='coerce')
        if 'last_coupon_date' in candidates:
            coupon_dates=pd.to_datetime(candidates.last_coupon_date,errors='coerce')
            valid=coupon_dates.dt.year.eq(pd.to_numeric(candidates.maturity_year,errors='coerce'))
            dates=dates.fillna(coupon_dates.where(valid))
        unknown_months=int(dates.isna().sum())
        candidates=candidates[dates.dt.month==request.maturity_month]
    if getattr(request,'maturity_from',None) is not None and not candidates.empty:
        candidates=candidates[candidates.maturity_year.between(request.maturity_from,request.maturity_to)]
    timing=principal_timing(load_cashflows(request),candidates['isin'].unique()) if not candidates.empty else None
    if timing is None or timing.empty:
        raise ValueError('No matching bonds with a usable XML principal schedule. Check maturity, outstanding minimum and stored cashflow data.')
    frame=candidates.merge(timing,on='isin',how='inner',validate='many_to_one')
    frame=frame.sort_values(['wal_years','isin','company']).head(request.limit).copy()
    frame.insert(0,'rank',range(1,len(frame)+1))
    frame['wal_gap_months']=(frame.wal_years-frame.wal_years.iloc[0])*12
    frame.attrs['ranking_metric']='wal_years'
    frame.attrs['excluded_cashflows']=timing.attrs['excluded_cashflows']
    description=(f'Shortest WAL first · principal only · common comparison date {frame.cashflow_as_of.iloc[0]} · '
        f'{len(timing.attrs["excluded_cashflows"])} missing/invalid/exhausted XML schedules excluded. '
        'Includes final principal payment; lower WAL means earlier repayment. Dates use ACT/365.25. '
        'This measures repayment timing, not spread risk.')
    if frame.cashflow_published.nunique()>1:
        description+=' Cashflow publication dates differ.'
    if unknown_months:
        description+=f' {unknown_months} bonds excluded because maturity month is unknown.'
    frame.attrs['timing_description']=description
    state=dict(request=vars(request).copy(),selected_isins=frame['isin'].drop_duplicates().tolist())
    return frame,state,description
