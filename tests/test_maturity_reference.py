import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch,Mock
import pandas as pd

from debitor.data.maturity_reference import maturity_metadata,maturity_coverage
from debitor.providers.nykredit_reference import refresh_coupon_dates


class MaturityTests(unittest.TestCase):
    def test_verified_date_wins_and_year_only_remains_explicit(self):
        frame=pd.DataFrame([
            dict(isin='exact',issuer='Issuer',maturity_date='2030-01-01',maturity_year=2030,last_coupon_date='2030-07-01'),
            dict(isin='coupon',issuer='Issuer',maturity_year=2029,last_coupon_date='2029-07-01'),
            dict(isin='mismatch',issuer='Issuer',maturity_year=2030,last_coupon_date='2029-07-01'),
            dict(isin='unknown',issuer='Issuer')])
        result=maturity_metadata(frame)
        self.assertEqual(result.maturity_effective_date.iloc[:2].tolist(),['2030-01-01','2029-07-01'])
        self.assertEqual(result.maturity_basis.tolist(),['Issuer maturity date','Issuer final coupon date','Year only','Unknown'])
        self.assertTrue(pd.isna(result.maturity_effective_date.iloc[2]))
        coverage=maturity_coverage(frame).iloc[0]
        self.assertEqual([coverage.exact_dates,coverage.final_coupon_dates,coverage.year_only,coverage.unknown],[1,1,1,1])

    def test_reference_year_conflict_is_flagged(self):
        frame=pd.DataFrame([dict(isin='bond',issuer='Issuer',maturity_date='2030-01-01',maturity_year=2029)])
        self.assertTrue(maturity_metadata(frame).maturity_year_conflict.iloc[0])

    def test_nykredit_refresh_caches_all_new_dates_and_keeps_success_on_failure(self):
        frame=pd.DataFrame([dict(isin=isin,maturity_year=2030,download_url='https://issuer/'+isin) for isin in ['cached','good','bad']])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'dates.csv'
            pd.DataFrame([dict(isin='cached',last_coupon_date='2030-01-01',last_coupon_source_url='https://issuer/cached')]).to_csv(path,index=False)
            def parse(content,isin):
                if isin=='bad':
                    raise ValueError('Missing date')
                return '2030-07-01'
            with patch('debitor.providers.nykredit_reference.requests.get',return_value=Mock(content=b'xls')),patch('debitor.providers.nykredit_reference.parse_last_coupon_date',side_effect=parse):
                result=refresh_coupon_dates(frame,cache_path=path)
            self.assertEqual(result.last_coupon_date.iloc[:2].tolist(),['2030-01-01','2030-07-01'])
            self.assertTrue(pd.isna(result.last_coupon_date.iloc[2]))
            self.assertEqual(result.attrs['maturity_errors'],[dict(isin='bad',error='ValueError')])
            self.assertEqual(set(pd.read_csv(path)['isin']),{'cached','good'})
