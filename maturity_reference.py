"""Explicit maturity coverage; issuer final coupon dates stay labelled as proxies."""
import pandas as pd
from pathlib import Path


def maturity_metadata(frame):
    result=frame.copy()
    path=Path(__file__).parent/'Data'/'verified_maturities.csv'
    if path.exists() and 'isin' in result:
        verified=pd.read_csv(path,dtype={'isin':str}).set_index('isin')
        for column in ['maturity_date','maturity_source_url']:
            if column not in result:
                result[column]=None
            result[column]=result[column].combine_first(result['isin'].map(verified[column]))
    blank=pd.Series(index=result.index,dtype=object)
    date=pd.to_datetime(result.get('maturity_date',blank),errors='coerce')
    year=pd.to_numeric(result.get('maturity_year',blank),errors='coerce')
    coupon=pd.to_datetime(result.get('last_coupon_date',blank),errors='coerce')
    year=year.fillna(date.dt.year)
    consistent=coupon.dt.year.eq(year)
    effective=date.fillna(coupon.where(consistent))
    result['maturity_year']=year
    result['maturity_effective_date']=effective.dt.strftime('%Y-%m-%d')
    result['maturity_basis']='Unknown'
    result.loc[year.notna(),'maturity_basis']='Year only'
    result.loc[date.isna() & effective.notna(),'maturity_basis']='Issuer final coupon date'
    result.loc[date.notna(),'maturity_basis']='Issuer maturity date'
    result['maturity_year_conflict']=date.notna() & year.notna() & date.dt.year.ne(year)
    return result


def maturity_coverage(frame):
    data=maturity_metadata(frame)
    data['issuer']=data.get('issuer',pd.Series('Unknown',index=data.index)).fillna('Unknown')
    for label,column in [('Issuer maturity date','exact_dates'),('Issuer final coupon date','final_coupon_dates'),('Year only','year_only'),('Unknown','unknown')]:
        data[column]=data.maturity_basis.eq(label).astype(int)
    return data.groupby('issuer',as_index=False).agg(bonds=('isin','size'),exact_dates=('exact_dates','sum'),
        final_coupon_dates=('final_coupon_dates','sum'),year_only=('year_only','sum'),unknown=('unknown','sum'),
        year_conflicts=('maturity_year_conflict','sum'))
