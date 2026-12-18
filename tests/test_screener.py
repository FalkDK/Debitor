import asyncio
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd
from sqlalchemy import create_engine, text

from debitor.cli import parser, parse_question, query
from debitor.data.reference_store import attach_reference, load_reference, mapping_summary, save_reference


def debtor_fixture():
    return pd.DataFrame([
        dict(company="Nykredit Realkredit A/S", isin=isin, published_date="2026-09-21",
             laan_gruppe="A", restgaeldinterval=1, restgaeld_obl=bond,
             restgaeld_obl_kontant=cash, antal_obl_laan=bond_count, antal_kontant_laan=cash_count)
        for isin, bond, cash, bond_count, cash_count in [
            ("DK0009540981", 100, 900, 9, 1), ("DK0009541013", 600, 400, 1, 1),
            ("DK0009544462", 0, 0, 0, 0),
        ]
    ])


def reference_fixture():
    return pd.DataFrame([dict(isin=isin, issuer="Nykredit", coupon_pct=5,
                              maturity_year=2056, source_url="https://issuer.example",
                              fixed_coupon=True, outstanding_dkk=3_000_000_000, source_as_of="2026-10-14")
                         for isin in ["DK0009540981", "DK0009541013"]])


class ScreenerTests(unittest.TestCase):
    def test_users_distribution_question(self):
        resolved = parse_question("give me the distribution of 5% bonds maturing in 2056")
        self.assertEqual((resolved['command'], resolved['coupon'], resolved['maturity']), ('distribution', 5, 2056))

    def test_business_cash_share_uses_whole_bond_denominator(self):
        data = debtor_fixture().iloc[:2].copy()
        business = data.copy()
        business['laan_gruppe'] = 'B'
        business['restgaeld_obl'] = [900, 200]
        business['restgaeld_obl_kontant'] = [100, 800]
        data = pd.concat([data, business], ignore_index=True)
        with patch('debitor.cli.load_reference', return_value=reference_fixture()):
            args = parser().parse_args(['ask', 'give me the top 20 ISIN with highest share of cash loans in the business segment'])
            result = query(args, data, False)
            self.assertEqual(result['isin'].tolist(), ['DK0009541013', 'DK0009540981'])
            self.assertEqual(result.cash_loan_pct.tolist(), [40, 5])
            self.assertEqual(result.debt_dkk.tolist(), [1000, 1000])
            self.assertEqual(result.segment.tolist(), ['business', 'business'])
            args = parser().parse_args(['ask', 'top 20 highest share of cash loans', '--segment', 'business'])
            self.assertEqual(query(args, data, False).cash_loan_pct.tolist(), [40, 5])
            args.share_denominator = 'segment'
            self.assertEqual(query(args, data, False).cash_loan_pct.tolist(), [80, 10])

    def test_jyske_9399941_business_cash_share_regression(self):
        rows = debtor_fixture().iloc[:2].copy()
        rows['isin'] = 'DK0009399941'
        rows['laan_gruppe'] = ['A', 'B']
        rows['restgaeld_obl'] = [658612489, 94264610]
        rows['restgaeld_obl_kontant'] = [22295116, 2576241359]
        reference = reference_fixture().iloc[[0]].copy()
        reference['isin'] = 'DK0009399941'
        with patch('debitor.cli.load_reference', return_value=reference):
            args = parser().parse_args(['ask', 'top 20 highest share of business cash loans'])
            result = query(args, rows, False)
            self.assertAlmostEqual(result.cash_loan_pct.iloc[0], 76.87029076286721)

    def test_cash_balance_ranking_differs_from_count_and_excludes_zero_balance(self):
        with patch('debitor.cli.load_reference', return_value=reference_fixture()):
            args = parser().parse_args(['ask', 'hey give me the top 20 isin with highest share of cash loans'])
            result = query(args, debtor_fixture(), False)
            self.assertEqual(result['isin'].tolist(), ['DK0009540981', 'DK0009541013'])
            self.assertEqual(result.cash_loan_pct.tolist(), [90, 40])
            args.question = 'give me the top 20 ISINs by highest share of cash loans by number of loans'
            result = query(args, debtor_fixture(), False)
            self.assertEqual(result['isin'].tolist(), ['DK0009541013', 'DK0009540981'])

    def test_outstanding_threshold_uses_whole_isin_and_includes_exactly_2000m(self):
        reference = reference_fixture()
        reference['outstanding_dkk'] = [2_000_000_000, 1_999_999_999]
        business = debtor_fixture().iloc[:2].copy()
        business['laan_gruppe'] = 'B'
        with patch('debitor.cli.load_reference', return_value=reference):
            args = parser().parse_args(['ask', 'top 20 highest share of cash loans in the business segment'])
            result = query(args, business, False)
            self.assertEqual(result['isin'].tolist(), ['DK0009540981'])
            self.assertEqual(result.debt_dkk.iloc[0], 1000)
            reference['outstanding_dkk'] = [None, 3_000_000_000]
            result = query(args, business, False)
            self.assertEqual(result['isin'].tolist(), ['DK0009541013'])

    def test_unmapped_isin_is_retained_and_cannot_multiply_balances(self):
        linked = attach_reference(debtor_fixture(), reference_fixture())
        self.assertEqual(len(linked), 3)
        self.assertEqual(linked.reference_mapped.tolist(), [True, True, False])
        summary, missing = mapping_summary(debtor_fixture(), reference_fixture())
        self.assertEqual(summary.mapped.iloc[0], 2)
        self.assertEqual(missing['isin'].tolist(), ['DK0009544462'])
        with self.assertRaises(ValueError):
            attach_reference(debtor_fixture(), pd.concat([reference_fixture(), reference_fixture()]))

    def test_sql_upsert_preserves_provenance_and_unrelated_tables(self):
        engine = create_engine('sqlite://')
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE bond_master (marker INTEGER)'))
            connection.execute(text('INSERT INTO bond_master VALUES (123)'))
        save_reference(reference_fixture(), engine)
        changed = reference_fixture().iloc[[0]].copy()
        changed['coupon_pct'] = 4
        save_reference(changed, engine)
        result = load_reference(engine).set_index('isin')
        self.assertEqual(len(result), 2)
        self.assertEqual(result.loc['DK0009540981', 'coupon_pct'], 4)
        self.assertEqual(result.loc['DK0009541013', 'coupon_pct'], 5)
        self.assertEqual(result.loc['DK0009540981', 'source_as_of'], '2026-10-14')
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT marker FROM bond_master')).scalar(), 123)

    def test_sql_failed_import_rolls_back_all_rows(self):
        engine = create_engine('sqlite://')
        save_reference(reference_fixture(), engine)
        invalid = reference_fixture().copy()
        invalid['coupon_pct'] = [3, 'not-a-number']
        with self.assertRaises(Exception):
            save_reference(invalid, engine)
        self.assertEqual(load_reference(engine).coupon_pct.tolist(), [5, 5])

    def test_tui_questions_and_nasdaq_refresh_reload(self):
        from debitor.ui.debitor_tui import create_app
        from textual.widgets import Input
        args = parser().parse_args(['tui'])
        refreshed = debtor_fixture()
        refreshed['published_date'] = '2026-10-14'
        calls = []

        def fetch(progress):
            calls.append(True)
            progress('Nasdaq fixture publication stored')
            return pd.DataFrame([dict(status='stored')])

        async def check():
            app = create_app(args, debtor_fixture())
            app.question = 'top 20 ISINs with highest share of cash loans'
            async with app.run_test(size=(180, 50)) as pilot:
                self.assertEqual(app.frame['isin'].tolist(), ['DK0009540981', 'DK0009541013'])
                app.query_one('#question', Input).value = 'give me the distribution of 5% bonds maturing in 2056'
                await pilot.press('enter')
                await pilot.pause()
                self.assertIn('share_pct', app.frame)
                app.query_one('#min-outstanding', Input).value = '3000'
                await app.apply_current_filters()
                self.assertEqual(app.context['request']['min_outstanding'], 3_000_000_000)
                app.action_toggle_data()
                await pilot.pause()
                await pilot.click('#refresh')
                for _ in range(40):
                    await pilot.pause(0.05)
                    if calls and not app.busy:
                        break
                self.assertEqual(len(calls), 1)
                self.assertEqual(set(app.frame.published_date), {'2026-10-14'})
                self.assertIn('ALL SUCCESSFUL', str(app.query_one('#status').render()))
                self.assertEqual(app.context['request']['min_outstanding'], 3_000_000_000)

        with patch('debitor.cli.load_reference', return_value=reference_fixture()), \
             patch('debitor.cli.load_debtors', return_value=refreshed), \
             patch('debitor.data.data_loader_sql.fetch_and_process_xml', side_effect=fetch):
            asyncio.run(check())


if __name__ == '__main__':
    unittest.main()
