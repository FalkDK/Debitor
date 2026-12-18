import argparse
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from debitor.queries.codex_queries import validate_plan, run_codex_question, translate
from debitor.cli import parser
from test_screener import debtor_fixture, reference_fixture


def plan(**changes):
    value = dict(action='query',message='5% 2056 bonds',command='compare',selection='universe',
                 coupon=5,maturity=2056,issuer=[],isin=[],segment='all',share_denominator='all',
                 min_outstanding=2000000000,limit=20,rank_by='cash-loan-share',ascending=False)
    value.update(changes)
    return value


class CodexQueryTests(unittest.TestCase):
    def setUp(self):
        self.args = parser().parse_args(['ask','give me 5-56','--llm','--source','xml'])

    def test_invalid_generated_values_are_rejected(self):
        for change in [dict(min_outstanding=float('nan')),dict(min_outstanding=-1),dict(limit=True),
                       dict(coupon=101),dict(isin=['DROP TABLE debtors']),dict(issuer=['unknown']),
                       dict(command='execute_sql'),dict(ascending='false')]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                validate_plan(plan(**change))
        with self.assertRaises(ValueError):
            validate_plan(dict(plan(), sql='select 1'))

    def test_query_executes_real_engine_and_followup_keeps_selected_bonds(self):
        with patch('debitor.queries.codex_queries.translate',return_value=plan()),patch('debitor.cli.load_reference',return_value=reference_fixture()):
            frame,state,_ = run_codex_question('some wording',debtor_fixture(),self.args)
            self.assertEqual(len(frame),2)
        with patch('debitor.queries.codex_queries.translate',return_value=plan(command='distribution',selection='previous')),patch('debitor.cli.load_reference',return_value=reference_fixture()):
            frame,_,_ = run_codex_question('show their distributions',debtor_fixture(),self.args,state)
            self.assertIn('share_pct',frame)
            self.assertEqual(set(frame['isin']),set(state['selected_isins']))

    def test_clarification_does_not_execute_query(self):
        with patch('debitor.queries.codex_queries.translate',return_value=plan(action='clarify',message='Which dates?')),patch('debitor.cli.query') as query:
            with self.assertRaisesRegex(ValueError,'Which dates'):
                run_codex_question('compare last year',debtor_fixture(),self.args)
            query.assert_not_called()

    def test_codex_subprocess_is_structured_and_does_not_inherit_database_secret(self):
        def fake(command,**kwargs):
            self.assertIn('read-only',command)
            self.assertIn('--ignore-user-config',command)
            self.assertIn('--output-schema',command)
            self.assertNotIn('DATABASE_URL',kwargs['env'])
            self.assertNotIn('postgres://secret',kwargs['input'])
            self.assertEqual(command[command.index('--model')+1],'gpt-6-luna')
            Path(command[command.index('--output-last-message')+1]).write_text(json.dumps(plan()))
            return argparse.Namespace(returncode=0)
        with patch('debitor.queries.codex_queries.shutil.which',return_value='/bin/codex'),patch('debitor.queries.codex_queries.subprocess.run',side_effect=fake),patch.dict('os.environ',{'DATABASE_URL':'postgres://secret'}):
            self.assertEqual(translate('give me 5-56',self.args)['coupon'],5)

    def test_llm_tui_startup_uses_parser_until_user_submits(self):
        import asyncio
        from textual.widgets import Input
        from debitor.ui.debitor_tui import create_app
        async def check():
            app=create_app(self.args,debtor_fixture())
            app.question='give me 5-56'
            with patch('debitor.queries.codex_queries.translate',return_value=plan()) as translator:
                async with app.run_test(size=(160,50)) as pilot:
                    translator.assert_not_called()
                    self.assertEqual(len(app.frame),2)
                    self.assertEqual(app.query_one('#question',Input).value,'give me 5-56')
                    await pilot.press('enter')
                    for _ in range(20):
                        await pilot.pause(0.02)
                        if translator.called and not app.busy:
                            break
                    translator.assert_called_once()
                    self.assertEqual(len(app.frame),2)
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())

    def test_tui_row_navigation_updates_bond_inspector(self):
        import asyncio
        from textual.widgets import Static, DataTable
        from debitor.ui.debitor_tui import create_app
        async def check():
            app=create_app(self.args,debtor_fixture())
            app.question='give me 5-56'
            # Keep this UI test offline; adapter behaviour is tested above.
            with patch('debitor.queries.codex_queries.translate',return_value=plan()):
                async with app.run_test(size=(160,50)) as pilot:
                    for _ in range(20):
                        await pilot.pause(0.02)
                        if not app.frame.empty:
                            break
                    self.assertIn('DK0009540981',str(app.query_one('#bond-title',Static).render()))
                    app.query_one('#results',DataTable).focus()
                    await pilot.press('down')
                    await pilot.pause()
                    self.assertIn('DK0009541013',str(app.query_one('#bond-title',Static).render()))
                    await pilot.press('ctrl+k')
                    self.assertEqual(app.focused.id,'question')
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())
