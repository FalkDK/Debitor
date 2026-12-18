import unittest
from unittest.mock import patch
import pandas as pd

from debitor.data.reference_store import with_outstanding_fallback
from debitor.cli import parser, query


class NordeaFallbackTests(unittest.TestCase):
    def fixture(self):
        rows = pd.DataFrame([
            dict(company='Nordea Kredit Realkreditaktieselskab',isin='DK0002055839',published_date='2026-09-21',laan_gruppe=group,
                 restgaeldinterval=1,restgaeld_obl=bond,restgaeld_obl_kontant=cash,antal_obl_laan=1,antal_kontant_laan=1)
            for group,bond,cash in [('A',1_800_000_000,0),('B',0,200_000_000),('C',99_000_000_000,0)]
        ])
        ref = pd.DataFrame([dict(isin='DK0002055839',issuer='Nordea',coupon_pct=5,maturity_year=2053,outstanding_dkk=None,source_as_of='2026-06-26')])
        return rows, ref

    def test_fallback_uses_all_a_b_for_segment_filters_and_is_labelled(self):
        rows,ref=self.fixture()
        with patch('debitor.cli.load_reference',return_value=ref):
            args=parser().parse_args(['rank','--segment','business'])
            frame=query(args,rows,False)
        self.assertEqual(frame.outstanding_dkk.iloc[0],2_000_000_000)
        self.assertAlmostEqual(frame.cash_loan_pct.iloc[0],10)
        self.assertEqual(frame.outstanding_source.iloc[0],'XML A+B balance (estimate)')
        self.assertEqual(frame.outstanding_as_of.iloc[0],'2026-09-21')
        self.assertTrue(pd.isna(frame.outstanding_reported_dkk.iloc[0]))
        self.assertTrue(pd.isna(ref.outstanding_dkk.iloc[0]))

    def test_reported_amount_wins_and_other_issuers_use_fallback(self):
        rows,ref=self.fixture()
        ref['outstanding_dkk']=3_000_000_000
        result=with_outstanding_fallback(ref,rows)
        self.assertEqual(result.outstanding_dkk.iloc[0],3_000_000_000)
        self.assertEqual(result.outstanding_source.iloc[0],'Issuer reported')
        self.assertEqual(result.outstanding_as_of.iloc[0],'2026-06-26')
        ref['outstanding_dkk']=None
        rows['company']='Nykredit Realkredit A/S'
        self.assertEqual(with_outstanding_fallback(ref,rows).outstanding_dkk.iloc[0],2_000_000_000)

    def test_latest_snapshot_only_and_zero_or_missing_balance_not_invented(self):
        rows,ref=self.fixture()
        old=rows.copy();old['published_date']='2024-08-19';old['restgaeld_obl']=9_000_000_000
        result=with_outstanding_fallback(ref,pd.concat([old,rows],ignore_index=True))
        self.assertEqual(result.outstanding_dkk.iloc[0],2_000_000_000)
        rows['restgaeld_obl']=0;rows['restgaeld_obl_kontant']=0
        self.assertTrue(pd.isna(with_outstanding_fallback(ref,rows).outstanding_dkk.iloc[0]))
        rows.loc[0,'restgaeld_obl']=float('nan');rows.loc[1,'restgaeld_obl']=2_000_000_000
        self.assertTrue(pd.isna(with_outstanding_fallback(ref,rows).outstanding_dkk.iloc[0]))
