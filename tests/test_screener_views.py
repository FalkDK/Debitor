import unittest
import pandas as pd
from debitor.ui.screener_views import loan_breakdown, loan_size_breakdown, average_loan_sizes, result_table


class PresentationTests(unittest.TestCase):
    def test_business_share_excludes_group_c_and_uses_all_borrowers(self):
        rows = pd.DataFrame([
            dict(isin='DK0009399941', laan_gruppe='A', restgaeld_obl=658612489, restgaeld_obl_kontant=22295116),
            dict(isin='DK0009399941', laan_gruppe='B', restgaeld_obl=94264610, restgaeld_obl_kontant=2576241359),
            dict(isin='DK0009399941', laan_gruppe='C', restgaeld_obl=9999999999, restgaeld_obl_kontant=9999999999),
        ])
        categories, metrics = loan_breakdown(rows, 'DK0009399941')
        self.assertAlmostEqual(metrics['business_cash_pct'], 76.87029076286721)
        self.assertAlmostEqual(categories.share_pct.sum(), 100)

    def test_separate_loan_distributions_use_distinct_denominators(self):
        rows = pd.DataFrame([
            dict(isin='DK0009409922',laan_gruppe='A',restgaeldinterval=1,restgaeld_obl=60,restgaeld_obl_kontant=10),
            dict(isin='DK0009409922',laan_gruppe='B',restgaeldinterval=2,restgaeld_obl=20,restgaeld_obl_kontant=10),
            dict(isin='DK0009409922',laan_gruppe='C',restgaeldinterval=1,restgaeld_obl=999,restgaeld_obl_kontant=999),
        ])
        _, metrics = loan_breakdown(rows,'DK0009409922')
        self.assertEqual([metrics[k] for k in ['private','business','total']], [70,30,100])
        self.assertEqual([metrics[k] for k in ['private_pct','business_pct','cash_pct','bond_pct']], [70,30,20,80])
        result = loan_size_breakdown(rows,'DK0009409922').set_index('restgaeldinterval')
        self.assertEqual(result.loc[1,['bond_pct','cash_pct','total_pct']].tolist(),[75,50,70])
        self.assertEqual(result.loc[2,['bond_pct','cash_pct','total_pct']].tolist(),[25,50,30])
        self.assertEqual(result.loc[1,['private_total_pct','business_total_pct']].tolist(),[70,0])
        self.assertEqual(result.loc[2,['private_total_pct','business_total_pct']].tolist(),[0,30])
        for kind in ['bond','cash','total']:
            pd.testing.assert_series_equal(result[f'private_{kind}_pct'] + result[f'business_{kind}_pct'],result[f'{kind}_pct'],check_names=False)
        self.assertEqual(result[['bond_pct','cash_pct','total_pct']].sum().tolist(),[100,100,100])
        self.assertEqual(result[['bond_dkk','cash_dkk','total_dkk']].sum().tolist(),[80,20,100])
        rows['restgaeld_obl_kontant'] = 0
        result = loan_size_breakdown(rows,'DK0009409922')
        self.assertTrue(result.cash_pct.isna().all())
        self.assertAlmostEqual(result.total_pct.sum(),100)

    def test_average_loan_size_is_weighted_by_counts_and_excludes_group_c(self):
        rows = pd.DataFrame([
            dict(isin='test',laan_gruppe='A',restgaeldinterval=1,restgaeld_obl=60,restgaeld_obl_kontant=10,antal_obl_laan=2,antal_kontant_laan=1),
            dict(isin='test',laan_gruppe='B',restgaeldinterval=1,restgaeld_obl=20,restgaeld_obl_kontant=10,antal_obl_laan=1,antal_kontant_laan=2),
            dict(isin='test',laan_gruppe='C',restgaeldinterval=1,restgaeld_obl=999,restgaeld_obl_kontant=999,antal_obl_laan=1,antal_kontant_laan=1),
        ])
        result = average_loan_sizes(rows,'test').set_index('restgaeldinterval')
        self.assertEqual(result.loc[1,'private_bond_avg_dkk'],30)
        self.assertEqual(result.loc[1,'business_bond_avg_dkk'],20)
        self.assertAlmostEqual(result.loc[1,'all_bond_avg_dkk'],80/3)
        self.assertAlmostEqual(result.loc[1,'all_total_avg_dkk'],100/6)
        self.assertTrue(pd.isna(result.loc[2,'all_total_avg_dkk']))
        rows.loc[1,'antal_kontant_laan'] = float('nan')
        result = average_loan_sizes(rows,'test').set_index('restgaeldinterval')
        self.assertTrue(pd.isna(result.loc[1,'all_cash_avg_dkk']))
        self.assertTrue(pd.isna(result.loc[1,'all_total_avg_dkk']))
        self.assertEqual(result.loc[1,'private_cash_avg_dkk'],10)

    def test_display_units_do_not_change_export_data(self):
        frame = pd.DataFrame([dict(company='Nykredit', isin='test', outstanding_dkk=2500000000)])
        shown = result_table(frame, {})
        self.assertEqual(shown['Outstanding (DKK m)'][0], 2500)
        self.assertEqual(frame.outstanding_dkk[0], 2500000000)

    def test_distribution_has_one_row_per_bond(self):
        frame = pd.DataFrame([
            dict(company='Jyske', isin='test', published_date='2026-09-21', restgaeldinterval=1, share_pct=25),
            dict(company='Jyske', isin='test', published_date='2026-09-21', restgaeldinterval=2, share_pct=75),
        ])
        shown = result_table(frame, {})
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown['0–200k (%)'][0], 25)
        self.assertEqual(shown['200–500k (%)'][0], 75)
