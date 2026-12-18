"""Compact terminal tables; raw frames remain available for CSV export."""
from debitor.analysis.bond_analysis import ISSUERS
import pandas as pd


def terminal_table(frame, *, debtors=None):
    metric = frame.attrs.get('ranking_metric', 'cash_loan_pct')
    if 'isin' not in frame:
        columns = list(frame.columns)
    elif 'restgaeldinterval' in frame:
        columns = ['company','isin','restgaeldinterval','share_pct','debt_dkk']
    elif 'rank' in frame:
        columns = ['rank','company','isin',metric,'outstanding_dkk','published_date']
    else:
        columns = ['company','isin','coupon_pct','maturity_year','cash_loan_pct','business_cash_loan_pct','outstanding_dkk']
    if debtors is not None and 'isin' in frame and 'restgaeldinterval' not in frame and metric!='wal_years':
        from debitor.analysis.bond_analysis import comparison
        attrs = frame.attrs.copy()
        keys = ['company', 'isin', 'published_date']
        whole = comparison(debtors)[keys + ['private_pct', 'commercial_pct']].rename(
            columns={'private_pct': 'whole_private_pct', 'commercial_pct': 'whole_business_pct'})
        frame = frame.merge(whole, on=keys, how='left', validate='many_to_one', sort=False)
        frame.attrs = attrs
        columns = ['rank','company','isin','coupon_pct','maturity_year',metric,
                   'whole_private_pct','whole_business_pct','outstanding_dkk','published_date']
    if metric=='wal_years':
        columns=['rank','company','isin','coupon_pct','maturity_year','wal_years','wal_gap_months',
                 'principal_before_final_pct','cashflow_as_of','cashflow_published','outstanding_dkk']
    if 'ck93_status' in frame:
        columns=['company','isin','coupon_pct','maturity_year','ck93_amount_m','ck93_pct','ck93_status','ck93_published','outstanding_dkk']
    if frame.attrs.get('prepayment_ranking'):
        columns=['rank','company','isin','payment','ck93_amount_m','ck93_pct','ck93_previous_pct',
                 'ck93_jump_pp','ck93_published','ck93_previous_published','ck93_status','outstanding_dkk']
        if frame.attrs['prepayment_ranking']!='weekly':
            columns=[column for column in columns if column not in ['ck93_previous_pct','ck93_jump_pp','ck93_previous_published']]
        if debtors is None:
            columns=['rank','company','isin','ck93_previous_pct','ck93_pct','ck93_jump_pp'] if frame.attrs['prepayment_ranking']=='weekly' else ['rank','company','isin','ck93_amount_m','ck93_pct','ck93_status']
    result = frame[[name for name in dict.fromkeys(columns) if name in frame]].copy()
    if frame.attrs.get('prepayment_ranking'):
        for column in ['ck93_pct','ck93_previous_pct','ck93_jump_pp']:
            if column in result:
                result[column]=result[column].map(lambda value:f'{value:.4f}' if pd.notna(value) else value)
    if 'outstanding_source' in frame and frame.outstanding_source.fillna('').str.contains('estimate').any():
        result['Outstanding basis'] = frame.outstanding_source.replace({'XML A+B balance (estimate)':'XML A+B est.','Issuer reported':'Issuer'})
        if frame.attrs.get('prepayment_ranking') and debtors is None:
            result['Basis']=result.pop('Outstanding basis').replace({'XML A+B est.':'XML est.'})
    if frame.attrs.get('prepayment_ranking') and debtors is None:
        if 'ck93_status' in result:
            result['ck93_status']=result.ck93_status.replace({'Early redemption announced':'Early','At/after maturity':'Maturity','Review: non-callable, before maturity':'Review'})
        result=result.rename(columns={'ck93_amount_m':'DKKm','ck93_previous_pct':'Prev %','ck93_pct':'Now %','ck93_jump_pp':'Jump pp','ck93_status':'Signal'})
    if 'company' in result:
        result['company'] = result.company.replace({value:key for key,value in ISSUERS.items()})
    for column in ['outstanding_dkk','debt_dkk','average_loan_dkk']:
        if column in result:
            result[column] /= 1e6
    if 'maturity_year' in result:
        result['maturity_year'] = result.maturity_year.astype('Int64').astype('string')
        if 'maturity_effective_date' in frame:
            result['maturity_year']=frame['maturity_effective_date'].where(frame['maturity_effective_date'].notna(),result['maturity_year'])
    if 'restgaeldinterval' in result:
        result['restgaeldinterval'] = result.restgaeldinterval.replace({1:'0–200k',2:'200–500k',3:'500k–1m',4:'1–3m',5:'3–10m',6:'10–50m',7:'>50m'})
    return result.rename(columns={'rank':'#','company':'Issuer','isin':'ISIN','coupon_pct':'Coupon %','maturity_year':'Maturity',
        'cash_loan_pct':'Cash share %','business_cash_loan_pct':'Business cash %','outstanding_dkk':'Outstanding DKKm',
        'published_date':'Published','debt_dkk':'Balance DKKm','average_loan_dkk':'Avg DKKm','private_pct':'Private %',
        'cash_loan_count_pct':'Cash count %','commercial_pct':'Business %','restgaeldinterval':'Loan size','share_pct':'Share %',
        'whole_private_pct':'Private %','whole_business_pct':'Business %','wal_years':'WAL years',
        'wal_gap_months':'Gap months','principal_before_final_pct':'Before final %',
        'cashflow_as_of':'WAL as of','cashflow_published':'Cashflow published',
        'ck93_amount_m':'CK93 DKKm','ck93_pct':'CK93 %','ck93_status':'CK93 signal','ck93_published':'CK93 published',
        'payment':'Payment','ck93_previous_pct':'Previous %','ck93_jump_pp':'Jump pp','ck93_previous_published':'Previous published'})
