"""CK93 announcements by publication and payment date; never sum weekly snapshots."""
import math
import pandas as pd
from debitor.analysis.bond_analysis import ISSUERS


def prepayment_publications(history):
    records=list(history.attrs.get('publications',[]))
    if not history.empty:
        records+=history[['company','published_date']].drop_duplicates().to_dict('records')
    frame=pd.DataFrame(records,columns=['company','published_date']).drop_duplicates()
    if not frame.empty:
        frame['published_date']=pd.to_datetime(frame.published_date).dt.strftime('%Y-%m-%d')
    return frame.drop_duplicates().sort_values(['company','published_date'])


def payment_dates(history,isins):
    if history.empty:
        return []
    selected=history[history['isin'].isin(isins)]
    if selected.empty:
        selected=history
    else:
        # New payment dates must appear even when the selected bond is not listed.
        selected=history[history.company.isin(selected.company.unique())]
    return sorted(pd.to_datetime(selected.termin_dato).dt.strftime('%Y-%m-%d').unique())


def prepayment_view(history,reference,isins,publication_limit=12):
    """Current reference outstanding is used for every history percentage.

    Missing entries stay unknown, even when another ISIN appears in that CK93.
    The latest issuer publication is authoritative, not a bond's last appearance.
    """
    columns=['company','isin','published_date','payment','amount','amount_m','currency','prepayment_pct',
             'delta_m','latest','status','early_redemption','outstanding_dkk','outstanding_as_of','outstanding_source']
    if reference['isin'].duplicated().any():
        raise ValueError('Duplicate reference ISINs would multiply prepayments.')
    pubs=prepayment_publications(history)
    dates=payment_dates(history,isins)
    if pubs.empty or not dates:
        return pd.DataFrame(columns=columns)
    rows=history.copy()
    if not rows.empty:
        rows['published_date']=pd.to_datetime(rows.published_date).dt.strftime('%Y-%m-%d')
        rows['termin_dato']=pd.to_datetime(rows.termin_dato).dt.strftime('%Y-%m-%d')
        rows['indfrielses_beloeb']=pd.to_numeric(rows.indfrielses_beloeb,errors='coerce')
        if rows.indfrielses_beloeb.isna().any() or (~rows.indfrielses_beloeb.map(math.isfinite)).any() or (rows.indfrielses_beloeb<0).any():
            raise ValueError('CK93 has missing, negative or non-finite redemption amounts.')
        amounts=rows.groupby(['company','isin','published_date','termin_dato']).indfrielses_beloeb.sum()
    else:
        amounts=pd.Series(dtype=float)
    refs=reference.set_index('isin')
    records=[]
    for isin in dict.fromkeys(isins):
        if isin not in refs.index:
            continue
        ref=refs.loc[isin]
        company=ISSUERS.get(ref.get('issuer'),ref.get('issuer'))
        all_publications=pubs[pubs.company==company].published_date.tolist()
        if not all_publications:
            continue
        outstanding=pd.to_numeric(ref.get('outstanding_dkk'),errors='coerce')
        currency=ref.get('currency')
        currency=currency if isinstance(currency,str) else 'Unknown'
        maturity=ref.get('maturity_effective_date',ref.get('maturity_date'))
        maturity=pd.to_datetime(maturity,errors='coerce')
        for payment in dates:
            # Past payment dates retain their last relevant weekly history instead
            # of being overwritten by "not listed" entries after the payment date.
            publications=[publication for publication in all_publications if publication<=payment][-publication_limit:]
            previous=float('nan')
            for publication in publications:
                amount=float(amounts.get((company,isin,publication,payment),float('nan')))
                percent=100*amount/outstanding if currency=='DKK' and pd.notna(outstanding) and math.isfinite(outstanding) and outstanding>0 else float('nan')
                early=pd.notna(amount) and amount>0 and pd.notna(maturity) and pd.Timestamp(payment)<maturity
                if pd.isna(amount):
                    status='Not listed'
                elif amount==0:
                    status='Reported zero'
                elif pd.isna(maturity):
                    status='Positive amount · maturity unknown'
                elif not early:
                    status='At/after maturity'
                else:
                    status='Early redemption announced'
                    callable_value=ref.get('callable')
                    if pd.notna(callable_value) and str(callable_value).lower() in ['false','0','no']:
                        status='Review: non-callable, before maturity'
                records.append(dict(company=company,isin=isin,published_date=publication,payment=payment,
                    amount=amount,amount_m=amount/1e6,currency=currency,prepayment_pct=percent,
                    delta_m=(amount-previous)/1e6,latest=publication==all_publications[-1],status=status,
                    early_redemption=bool(early),outstanding_dkk=outstanding,
                    outstanding_as_of=ref.get('outstanding_as_of'),outstanding_source=ref.get('outstanding_source')))
                previous=amount
    return pd.DataFrame(records,columns=columns)


def latest_prepayments(view,include_past=False):
    if view.empty:
        return view.copy()
    result=view[view.latest].copy()
    if not include_past:
        result=result[result.payment>result.published_date]
    return result.sort_values(['payment','isin'])


def rank_prepayments(history,reference,isins,payment=None,weekly=False,limit=20):
    """Rank one payment date; weekly means consecutive calendar weeks (latest file each).

    Both weeks use the same current outstanding denominator. Missing is not zero.
    """
    if not 1<=limit<=10000:
        raise ValueError('Ranking limit must be between 1 and 10000.')
    publications=prepayment_publications(history)
    if publications.empty:
        raise ValueError('No stored CK93 publications. Fetch Nasdaq to load prepayment history.')
    if payment is None:
        latest=publications.published_date.max()
        upcoming=[date for date in payment_dates(history,isins) if date>latest]
        if not upcoming:
            raise ValueError('No upcoming CK93 payment dates found. Specify a payment date.')
        payment=upcoming[0]
    payment=pd.Timestamp(payment).date().isoformat()
    # For a past target, use the final publication before/on the payment date.
    relevant=history[pd.to_datetime(history.published_date)<=pd.Timestamp(payment)].copy()
    relevant.attrs['publications']=publications[publications.published_date<=payment].to_dict('records')
    view=prepayment_view(relevant,reference,isins)
    view=view[view.payment==payment]
    records=[]
    for isin in dict.fromkeys(isins):
        rows=view[view['isin']==isin].sort_values('published_date')
        if rows.empty:
            continue
        current=rows.iloc[-1]
        if pd.isna(current.prepayment_pct) or current.prepayment_pct<=0:
            continue
        record=current.to_dict()
        record.update(previous_published=None,previous_pct=float('nan'),jump_pp=float('nan'))
        if weekly:
            current_day=pd.Timestamp(current.published_date)
            monday=current_day-pd.Timedelta(days=current_day.weekday())
            previous=rows[(rows.published_date>=(monday-pd.Timedelta(days=7)).date().isoformat()) &
                          (rows.published_date<monday.date().isoformat())]
            if previous.empty or pd.isna(previous.prepayment_pct.iloc[-1]):
                continue
            before=previous.iloc[-1]
            jump=current.prepayment_pct-before.prepayment_pct
            if jump<=0:
                continue
            record.update(previous_published=before.published_date,previous_pct=before.prepayment_pct,jump_pp=jump)
        records.append(record)
    columns=list(view.columns)+['previous_published','previous_pct','jump_pp']
    result=pd.DataFrame(records,columns=columns)
    metric='jump_pp' if weekly else 'prepayment_pct'
    result=result.sort_values([metric,'isin'],ascending=[False,True]).head(limit).copy()
    result.insert(0,'rank',range(1,len(result)+1))
    result.attrs.update(payment=payment,ranking_metric=metric)
    return result
