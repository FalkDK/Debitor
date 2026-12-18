"""Published XML cashflows only: no coupon, outstanding, or model assumptions."""
import pandas as pd

SCHEDULE_COLUMNS=['company','isin','published_date','terminsdato','principal_xml','interest_xml','total_xml','principal_pct','interest_pct','total_pct','principal_remaining_pct']


def principal_timing(cashflows, isins, as_of=None):
    """Rank return of remaining principal from a common date (ACT/365.25).

    Interest is deliberately excluded. Missing or invalid XML is reported, never
    interpreted as instant repayment. Historical datasets use their publication date.
    """
    schedules={}
    excluded={}
    for isin in dict.fromkeys(isins):
        try:
            schedule=cashflow_schedule(cashflows,isin)
            if schedule.empty:
                excluded[isin]='Missing XML schedule'
            else:
                schedules[isin]=schedule
        except ValueError as exc:
            excluded[isin]=str(exc)
    columns=['isin','wal_years','wal_months','cashflow_as_of','cashflow_published','principal_end_date','principal_before_final_pct']
    if not schedules:
        result=pd.DataFrame(columns=columns)
        result.attrs['excluded_cashflows']=excluded
        return result
    date=pd.Timestamp(as_of).normalize() if as_of is not None else max(pd.Timestamp(s.published_date.iloc[0]) for s in schedules.values())
    records=[]
    for isin,schedule in schedules.items():
        dates=pd.to_datetime(schedule.terminsdato)
        future=schedule[(dates>date) & (schedule.principal_xml>0)].copy()
        if future.empty:
            excluded[isin]='No principal payments after the comparison date'
            continue
        total=future.principal_xml.sum()
        times=(pd.to_datetime(future.terminsdato)-date).dt.days/365.25
        wal=float((times*future.principal_xml).sum()/total)
        records.append(dict(isin=isin,wal_years=wal,wal_months=wal*12,
            cashflow_as_of=date.date().isoformat(),cashflow_published=schedule.published_date.iloc[0],
            principal_end_date=future.terminsdato.iloc[-1],
            principal_before_final_pct=100*(total-future.principal_xml.iloc[-1])/total))
    result=pd.DataFrame(records,columns=columns)
    result.attrs['excluded_cashflows']=excluded
    return result


def crossing_principal_profiles(cashflows,isins,as_of):
    """Identify pairs whose cumulative remaining-principal curves change order."""
    profiles={}
    for isin in dict.fromkeys(isins):
        schedule=cashflow_schedule(cashflows,isin)
        if schedule.empty:
            continue
        rows=schedule[pd.to_datetime(schedule.terminsdato)>pd.Timestamp(as_of)]
        total=rows.principal_xml.sum()
        if total>0:
            profiles[isin]=rows.set_index('terminsdato').principal_xml/total
    pairs=[]
    keys=list(profiles)
    for index,first in enumerate(keys):
        for second in keys[index+1:]:
            dates=profiles[first].index.union(profiles[second].index).sort_values()
            difference=(profiles[first].reindex(dates,fill_value=0).cumsum()-
                        profiles[second].reindex(dates,fill_value=0).cumsum())
            if (difference>1e-9).any() and (difference<-1e-9).any():
                pairs.append((first,second))
    return pairs


def cashflow_schedule(cashflows, isin):
    if cashflows.empty or 'isin' not in cashflows:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    rows=cashflows[cashflows['isin']==isin].copy()
    if rows.empty:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    rows['published_date']=pd.to_datetime(rows.published_date)
    latest=rows.published_date.max()
    rows=rows[rows.published_date==latest]
    rows['terminsdato']=pd.to_datetime(rows.terminsdato)
    if rows.terminsdato.isna().any():
        raise ValueError('Cashflow XML has a missing payment date.')
    for column in ['afdrag_belob','rente_belob']:
        rows[column]=pd.to_numeric(rows[column],errors='coerce')
    if rows.afdrag_belob.isna().any() or (rows.afdrag_belob<0).any() or rows.afdrag_belob.isin([float('inf'),float('-inf')]).any():
        raise ValueError('Cashflow XML has missing, negative or non-finite principal amounts.')
    rows.loc[rows.rente_belob.isin([float('inf'),float('-inf')]),'rente_belob']=float('nan')
    principal=rows.afdrag_belob.sum()
    if principal<=0:
        raise ValueError('Cashflow XML has no positive scheduled principal to normalise.')
    result=rows.groupby('terminsdato',as_index=False)[['afdrag_belob','rente_belob']].sum(min_count=1).sort_values('terminsdato')
    unknown_interest=set(rows.loc[rows.rente_belob.isna(),'terminsdato'])
    result.loc[result.terminsdato.isin(unknown_interest),'rente_belob']=float('nan')
    result=result.rename(columns={'afdrag_belob':'principal_xml','rente_belob':'interest_xml'})
    result['total_xml']=result.principal_xml+result.interest_xml
    for kind in ['principal','interest','total']:
        result[f'{kind}_pct']=100*result[f'{kind}_xml']/principal
    result['principal_remaining_pct']=(100-result.principal_pct.cumsum()).clip(lower=0)
    result['isin']=isin
    result['company']=rows.company.iloc[0]
    result['published_date']=latest.date().isoformat()
    result['terminsdato']=result.terminsdato.dt.strftime('%Y-%m-%d')
    return result[SCHEDULE_COLUMNS].reset_index(drop=True)


def compare_cashflows(cashflows, isins, measure='principal', period='payment'):
    if measure not in ['principal','interest','total'] or period not in ['payment','annual']:
        raise ValueError('Unknown cashflow measure or period.')
    schedules=[]
    for isin in dict.fromkeys(isins):
        schedule=cashflow_schedule(cashflows,isin)
        if not schedule.empty:
            schedules.append(schedule)
    columns=['isin','issuer','published_date','payment','value_pct']
    if not schedules:
        return pd.DataFrame(columns=columns)
    from debitor.ui.screener_views import ISSUER_SHORT
    frame=pd.concat(schedules,ignore_index=True)
    frame['payment']=frame.terminsdato.str[:4] if period=='annual' else frame.terminsdato
    column=f'{measure}_pct'
    periods=sorted(frame.payment.unique())
    records=[]
    for isin in dict.fromkeys(isins):
        rows=frame[frame['isin']==isin]
        if rows.empty:
            continue  # Unknown schedule is never a zero series.
        grouped=rows.groupby('payment')[column].sum(min_count=1)
        missing=set(rows.loc[rows[column].isna(),'payment'])
        for payment in periods:
            value=float('nan') if payment in missing else grouped.get(payment,0.0)
            records.append(dict(isin=isin,issuer=ISSUER_SHORT.get(rows.company.iloc[0],rows.company.iloc[0]),
                                published_date=rows.published_date.iloc[0],payment=payment,value_pct=value))
    return pd.DataFrame(records,columns=columns)
