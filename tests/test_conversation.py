import unittest
from unittest.mock import patch

from debitor.queries.conversation import apply_filters, run_question
from debitor.cli import parser
from test_screener import debtor_fixture, reference_fixture


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.defaults = parser().parse_args(['compare'])

    def test_coupon_selection_then_distribution_preserves_isins(self):
        with patch('debitor.cli.load_reference', return_value=reference_fixture()):
            frame, state, _ = run_question('give me 5-56', debtor_fixture(), self.defaults)
            self.assertEqual(state['selected_isins'], ['DK0009540981','DK0009541013'])
            result, state, _ = run_question('show their distributions', debtor_fixture(), self.defaults, state)
            self.assertIn('share_pct', result)
            self.assertEqual(set(result['isin']), set(frame['isin']))
            result, _, _ = run_question('only Nykredit', debtor_fixture(), self.defaults, state)
            self.assertIn('share_pct', result)

    def test_followup_requires_context(self):
        with self.assertRaisesRegex(ValueError, 'Select some bonds first'):
            run_question('show their distributions', debtor_fixture(), self.defaults)

    def test_filter_followup_can_narrow_and_reexpand_original_universe(self):
        reference = reference_fixture()
        reference['outstanding_dkk'] = [2_500_000_000,4_000_000_000]
        with patch('debitor.cli.load_reference', return_value=reference):
            _, state, _ = run_question('give me 5-56', debtor_fixture(), self.defaults)
            result, state, _ = run_question('increase the minimum to 3bn', debtor_fixture(), self.defaults, state)
            self.assertEqual(result['isin'].tolist(), ['DK0009541013'])
            result, state, _ = run_question('lower the minimum to 2bn', debtor_fixture(), self.defaults, state)
            self.assertEqual(len(result), 2)

    def test_changing_maturity_preserves_coupon_and_query_type(self):
        reference = reference_fixture()
        reference['maturity_year'] = [2056,2053]
        with patch('debitor.cli.load_reference', return_value=reference):
            _, state, _ = run_question('give me 5-56', debtor_fixture(), self.defaults)
            result, state, _ = run_question('change maturity to 2053', debtor_fixture(), self.defaults, state)
            self.assertEqual(result['isin'].tolist(), ['DK0009541013'])
            self.assertEqual(state['request']['coupon'], 5)
            self.assertEqual(state['request']['command'], 'compare')

    def test_new_request_resets_previous_selection(self):
        with patch('debitor.cli.load_reference', return_value=reference_fixture()):
            _, state, _ = run_question('give me DK0009540981', debtor_fixture(), self.defaults)
            result, _, _ = run_question('give me 5-56', debtor_fixture(), self.defaults, state)
            self.assertEqual(result['isin'].nunique(), 2)

    def test_short_code_detail_displays_confirmed_business_cash_share(self):
        rows = debtor_fixture().iloc[:2].copy()
        rows['isin'], rows['laan_gruppe'] = 'DK0009399941', ['A','B']
        rows['restgaeld_obl'] = [658612489,94264610]
        rows['restgaeld_obl_kontant'] = [22295116,2576241359]
        reference = reference_fixture().iloc[[0]].copy()
        reference['isin'] = 'DK0009399941'
        with patch('debitor.cli.load_reference', return_value=reference), patch('debitor.queries.conversation.load_reference', return_value=reference):
            frame, _, _ = run_question('explain 9399941', rows, self.defaults)
            self.assertAlmostEqual(frame.business_cash_loan_pct.iloc[0], 76.87029076286721)


if __name__ == '__main__':
    unittest.main()
