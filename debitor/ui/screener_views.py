"""Presentation helpers for terminal bond comparisons."""
import math
import pandas as pd

from debitor.analysis.bond_analysis import ISSUERS

ISSUER_SHORT = {value:key for key,value in ISSUERS.items()}
BUCKETS = {1:'0–200k',2:'200–500k',3:'500k–1m',4:'1–3m',5:'3–10m',6:'10–50m',7:'>50m'}


def result_table(frame, request):
    """Convert display units on a copy; keep exports/calculations in DKK."""
    if 'share_pct' in frame:
        result = frame.pivot_table(index=['company','isin','published_date'], columns='restgaeldinterval', values='share_pct', aggfunc='sum', fill_value=0).reset_index()
        result.columns.name = None
        result = result.rename(columns={key:f'{label} (%)' for key,label in BUCKETS.items()})
        if 'instrument_name' in frame:
            result = result.merge(frame[['isin','instrument_name']].drop_duplicates('isin'), on='isin', how='left', validate='many_to_one')
    else:
        priority = ['rank','company','isin','instrument_name','coupon_pct','maturity_year',
                    'outstanding_dkk','outstanding_source','outstanding_as_of','business_cash_loan_pct','cash_loan_pct','published_date']
        result = frame[[col for col in priority if col in frame]].copy()
    if 'outstanding_dkk' in result:
        result['outstanding_dkk'] = result.outstanding_dkk / 1_000_000
    result['company'] = result.company.replace(ISSUER_SHORT)
    if 'published_date' in result:
        result['published_date'] = pd.to_datetime(result.published_date).dt.date
    scope = 'all loans' if request.get('share_denominator','all') == 'all' else 'segment loans'
    numerator = {'business':'Business cash', 'private':'Private cash', 'all':'Cash loans'}[request.get('segment','all')]
    result = result.rename(columns={'rank':'Rank','company':'Issuer','isin':'ISIN','instrument_name':'Bond',
                                   'coupon_pct':'Coupon (%)','maturity_year':'Maturity','outstanding_dkk':'Outstanding (DKK m)',
                                   'outstanding_source':'Outstanding basis','outstanding_as_of':'Outstanding date',
                                   'cash_loan_pct':f'{numerator} / {scope} (%)',
                                   'business_cash_loan_pct':'Business cash / all loans (%)','published_date':'Published'})
    return result.reset_index(drop=True)


def loan_breakdown(debtors, isin):
    rows = debtors[(debtors['isin']==isin) & debtors.laan_gruppe.isin(['A','B'])]
    records = []
    for group, label in [('A','Private'),('B','Business')]:
        subset = rows[rows.laan_gruppe == group]
        for column, kind in [('restgaeld_obl','Bond loans'),('restgaeld_obl_kontant','Cash loans')]:
            amount = pd.to_numeric(subset[column], errors='coerce').sum()
            records.append(dict(segment=label, loan_type=kind, balance_dkk=float(amount)))
    categories = pd.DataFrame(records)
    total = categories.balance_dkk.sum()
    business_cash = categories.loc[(categories.segment=='Business') & (categories.loan_type=='Cash loans'),'balance_dkk'].sum()
    business = categories.loc[categories.segment=='Business','balance_dkk'].sum()
    categories['balance_m'] = categories.balance_dkk / 1e6
    categories['share_pct'] = categories.balance_dkk / total * 100 if total else float('nan')
    cash = categories.loc[categories.loan_type=='Cash loans','balance_dkk'].sum()
    bond = total - cash
    return categories, dict(total=total, private=total-business, business=business, cash=cash, bond=bond,
                            private_pct=100*(total-business)/total if total else float('nan'),
                            cash_pct=100*cash/total if total else float('nan'),
                            bond_pct=100*bond/total if total else float('nan'), business_cash=business_cash,
                            business_cash_pct=100*business_cash/total if total else float('nan'),
                            business_pct=100*business/total if total else float('nan'))


def loan_size_breakdown(debtors, isin):
    """Each type's buckets use its own A+B balance; total uses all A+B loans."""
    rows = debtors[(debtors['isin']==isin) & debtors.laan_gruppe.isin(['A','B'])].copy()
    for column in ['restgaeld_obl','restgaeld_obl_kontant']:
        rows[column] = pd.to_numeric(rows[column], errors='coerce').fillna(0)
    result = rows.groupby('restgaeldinterval')[['restgaeld_obl','restgaeld_obl_kontant']].sum()
    result = result.reindex(sorted(set(BUCKETS) | set(result.index)), fill_value=0)
    result = result.rename(columns={'restgaeld_obl':'bond_dkk','restgaeld_obl_kontant':'cash_dkk'})
    result['total_dkk'] = result.bond_dkk + result.cash_dkk
    for group, segment in [('A','private'),('B','business')]:
        grouped = rows[rows.laan_gruppe==group].groupby('restgaeldinterval')[['restgaeld_obl','restgaeld_obl_kontant']].sum().reindex(result.index,fill_value=0)
        result[f'{segment}_bond_dkk'] = grouped.restgaeld_obl
        result[f'{segment}_cash_dkk'] = grouped.restgaeld_obl_kontant
        result[f'{segment}_total_dkk'] = grouped.restgaeld_obl + grouped.restgaeld_obl_kontant
    for kind in ['bond','cash','total']:
        total = result[f'{kind}_dkk'].sum()
        result[f'{kind}_pct'] = result[f'{kind}_dkk'] / total * 100 if total else float('nan')
        for segment in ['private','business']:
            result[f'{segment}_{kind}_pct'] = result[f'{segment}_{kind}_dkk'] / total * 100 if total else float('nan')
    return result.reset_index()


def average_loan_sizes(debtors, isin):
    """Weighted balance per loan, by interval/type and borrower segment, in DKK."""
    rows = debtors[(debtors['isin']==isin) & debtors.laan_gruppe.isin(['A','B'])].copy()
    for column in ['restgaeld_obl','restgaeld_obl_kontant','antal_obl_laan','antal_kontant_laan']:
        rows[column] = pd.to_numeric(rows[column], errors='coerce')
    intervals = sorted(set(BUCKETS) | set(rows.restgaeldinterval))
    output = pd.DataFrame(index=pd.Index(intervals,name='restgaeldinterval'))
    for segment, groups in [('private',['A']),('business',['B']),('all',['A','B'])]:
        subset = rows[rows.laan_gruppe.isin(groups)].copy()
        subset['total_balance'] = subset.restgaeld_obl + subset.restgaeld_obl_kontant
        subset['total_count'] = subset.antal_obl_laan + subset.antal_kontant_laan
        for kind, balance, count in [('bond','restgaeld_obl','antal_obl_laan'),
                                     ('cash','restgaeld_obl_kontant','antal_kontant_laan'),
                                     ('total','total_balance','total_count')]:
            # Missing counts cannot be treated as zero when other rows have known counts.
            subset['missing_count'] = subset[count].isna() | subset[balance].isna()
            sums = subset.groupby('restgaeldinterval')[[balance,count,'missing_count']].sum(min_count=1).reindex(intervals)
            denominator = sums[count].where((sums[count]>0) & (sums.missing_count==0))
            output[f'{segment}_{kind}_avg_dkk'] = sums[balance] / denominator
            output[f'{segment}_{kind}_count'] = sums[count]
    return output.reset_index()


def percent(value):
    return '—' if pd.isna(value) or not math.isfinite(value) else f'{value:.2f}%'
