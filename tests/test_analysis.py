import tempfile
from pathlib import Path
import unittest

import pandas as pd

from debitor.analysis.bond_analysis import comparison, distribution, load_local_debtors, select_bonds
from debitor.cli import parse_question
from debitor.providers.nasdaq_reference import parse_announcement
from debitor.providers.nykredit_reference import parse_catalogue
import json
from html import escape


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.data = pd.DataFrame([
            dict(company="Issuer", isin="DK0009540981", published_date="2024-08-19",
                 laan_gruppe=group, restgaeldinterval=bucket, restgaeld_obl=debt,
                 restgaeld_obl_kontant=0, antal_obl_laan=count, antal_kontant_laan=0)
            for group, bucket, debt, count in [("A", 1, 100, 2), ("B", 2, 300, 1), ("C", 1, 999, 99)]
        ])

    def test_weighted_average_and_excluded_group(self):
        result = comparison(self.data).iloc[0]
        self.assertEqual(result.debt_dkk, 400)
        self.assertAlmostEqual(result.average_loan_dkk, 400 / 3)
        self.assertEqual(result.private_pct, 25)
        self.assertEqual(result.commercial_pct, 75)

    def test_distribution_sums_to_one_hundred(self):
        result = distribution(self.data)
        self.assertEqual(result.share_pct.tolist(), [25, 75])
        self.assertEqual(result.share_pct.sum(), 100)

    def test_zero_debt_is_missing_share(self):
        self.data["restgaeld_obl"] = 0
        self.assertTrue(pd.isna(comparison(self.data).iloc[0].private_pct))

    def test_coupon_is_reference_coupon_not_loan_rate(self):
        reference = pd.DataFrame([dict(isin="DK0009540981", coupon_pct=5, maturity_date="2056-10-01")])
        self.assertEqual(len(select_bonds(self.data, reference, coupon=5, maturity=2056)), 3)
        self.assertTrue(select_bonds(self.data, reference, coupon=4, maturity=2056).empty)
        self.assertEqual(len(select_bonds(self.data, isins=["DK0009540981"])), 3)

    def test_question_shorthand(self):
        query = parse_question("compare 5-56 bonds across issuers")
        self.assertEqual((query["coupon"], query["maturity"]), (5, 2056))
        self.assertEqual(parse_question("distribution 3,5% 2056 Nykredit")["coupon"], 3.5)
        with self.assertRaises(ValueError):
            parse_question("highest share for 5-56")

    def test_latest_debtor_skips_newer_cashflow(self):
        xml = '<debitormasser><debitormasse><isin>DK0009540981</isin><laan_gruppe>A</laan_gruppe><restgaeldinterval>1</restgaeldinterval><D><restgaeld_obl>100</restgaeld_obl></D></debitormasse></debitormasser>'
        with tempfile.TemporaryDirectory() as directory:
            for date in ["2024-07-01", "2024-08-01"]:
                Path(directory, date + "_Nykredit.xml").write_text(xml)
            Path(directory, "2024-09-01_Nykredit.xml").write_text('<ydelsesraekker/>')
            result = load_local_debtors(directory)
            self.assertEqual(len(result), 1)
            self.assertEqual(result.published_date.iloc[0], "2024-08-01")

    def test_nasdaq_column_alignment_and_decimal_comma(self):
        html = '''<table>
        <tr><td>Udsteder / issuer</td><td>Example</td><td>Example</td></tr>
        <tr><td>ISIN</td><td>DK0009540981</td><td>DK0009541013</td></tr>
        <tr><td>Årlig nominel rente / Nominal interest rate</td><td>5</td><td>3,5</td></tr>
        <tr><td>Udløbsdato / Maturity date</td><td>01-10-2056</td><td>01-10-2053</td></tr>
        </table>'''
        result = parse_announcement(html, "https://example.test")
        self.assertEqual(result.coupon_pct.tolist(), [5, 3.5])
        self.assertEqual(result.maturity_date.tolist(), ["2056-10-01", "2053-10-01"])
        self.assertEqual(result.source_url.iloc[0], "https://example.test")

    def test_nykredit_year_only_terms(self):
        raw = {"BondDataFiles": [dict(Isin="DK0009540981", ShortName="5NYK01EA56  ",
               CouponRate=5, MaturityYear=2056, CurrencyDenomination="DKK",
               FixedCoupon=True, CallableBond=True, OpenBond=False,
               CirculatingVolume=1000, FileUri="/sample.xls")]}
        result = parse_catalogue('<bond-data-block attrs="' + escape(json.dumps(raw)) + '"></bond-data-block>')
        self.assertNotIn("maturity_date", result.columns)
        self.assertEqual(result.instrument_name.iloc[0], "5NYK01EA56")
        self.assertEqual(len(select_bonds(self.data, result, coupon=5, maturity=2056)), 3)


if __name__ == "__main__":
    unittest.main()
