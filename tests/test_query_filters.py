import asyncio
import unittest
from unittest.mock import patch
import pandas as pd
from debitor.queries.query_filters import explicit_filters
from debitor.cli import parser,parse_question
from debitor.ui.debitor_tui import create_app
from debitor.queries.conversation import run_question
from test_prepayments import reference,history
from test_screener import debtor_fixture
from textual.widgets import Input,Select


QUESTION='Show prepayments for 5-56 bonds with no min total outstanding > 0 across all segments.'


class QuestionFilterTests(unittest.TestCase):
    def test_explicit_filters_override_stale_model_filter_values(self):
        from debitor.queries.codex_queries import run_codex_question
        from test_codex_queries import plan
        args=parser().parse_args(['ask','--llm'])
        with patch('debitor.queries.codex_queries.translate',return_value=plan(segment='business',min_outstanding=5e9)),patch('debitor.cli.load_reference',return_value=reference()):
            frame,state,_=run_codex_question('give me 5-56 across all segments, no minimum outstanding',debtor_fixture(),args)
        self.assertEqual(len(frame),2)
        self.assertEqual(state['request']['segment'],'all')
        self.assertEqual(state['request']['min_outstanding'],0)

    def test_explicit_minimum_and_segment_wording(self):
        cases=[
            (QUESTION,dict(segment='all',min_outstanding=0)),
            ('give me 5-56 business and private, no minimum outstanding',dict(segment='all',min_outstanding=0)),
            ('5-56 business only outstanding >= 2000m',dict(segment='business',min_outstanding=2e9)),
            ('5-56 private only, minimum total outstanding 3bn',dict(segment='private',min_outstanding=3e9)),
            ('5-56 across all segments with outstanding > 0',dict(segment='all',min_outstanding=0)),
            ('5-56 no outstanding minimum',dict(min_outstanding=0))]
        for text,expected in cases:
            with self.subTest(text=text):self.assertEqual(explicit_filters(text),expected)
        with self.assertRaisesRegex(ValueError,'unit'):
            explicit_filters('5-56 outstanding > 2000')

    def test_normal_questions_override_old_business_and_minimum_filters(self):
        args=parser().parse_args(['ask','--segment','business','--min-outstanding','5e9'])
        with patch('debitor.cli.load_reference',return_value=reference()):
            frame,state,_=run_question('give me 5-56 across all segments with no minimum outstanding',debtor_fixture(),args)
        self.assertEqual(len(frame),2)
        self.assertEqual(state['request']['segment'],'all')
        self.assertEqual(state['request']['min_outstanding'],0)
        self.assertEqual(parse_question('top20 cash-loan share all segments')['limit'],20)
        from debitor.queries.conversation import parse_filter_change
        self.assertEqual(parse_filter_change('set minimum outstanding 0 across all segments'),dict(segment='all',min_outstanding=0))

    def test_typed_ck93_question_updates_controls_and_includes_small_bond(self):
        ref=reference()
        small=ref.iloc[[0]].copy();small['isin']='DK0009544462';small['outstanding_dkk']=100e6
        ref=pd.concat([ref,small],ignore_index=True)
        async def check():
            app=create_app(parser().parse_args(['tui','--llm']),debtor_fixture());app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                self.assertNotIn('DK0009544462',app.display_isins)
                app.query_one('#segment',Select).value='business'
                app.query_one('#min-outstanding',Input).value='5000'
                question=app.query_one('#question',Input);question.value=QUESTION;question.focus()
                await pilot.press('enter')
                await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'success')
                self.assertEqual(app.query_one('#segment',Select).value,'all')
                self.assertEqual(float(app.query_one('#min-outstanding',Input).value),0)
                self.assertEqual(app.context['request']['segment'],'all')
                self.assertEqual(app.context['request']['min_outstanding'],0)
                self.assertEqual(set(app.display_isins),set(ref['isin']))
                self.assertIn('ck93_status',app.frame)
        with patch('debitor.cli.load_reference',return_value=ref),patch('debitor.cli.load_prepayments',return_value=history()),patch('debitor.queries.codex_queries.translate') as llm:
            asyncio.run(check())
            llm.assert_not_called()
