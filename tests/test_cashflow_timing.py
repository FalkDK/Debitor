import asyncio
import unittest
from unittest.mock import patch

import pandas as pd
from debitor.analysis.cashflow_analysis import principal_timing,crossing_principal_profiles
from debitor.queries.cashflow_queries import run_timing_question
from debitor.queries.conversation import apply_filters
from debitor.cli import parser
from debitor.ui.debitor_tui import create_app
from test_screener import debtor_fixture,reference_fixture
from textual.widgets import Input


def schedules():
    return pd.DataFrame([
        dict(company='Nykredit Realkredit A/S',isin=isin,published_date='2026-01-01',
             terminsdato=date,afdrag_belob=principal,rente_belob=999999)
        for isin,amounts in [('DK0009540981',[10,10,80]),('DK0009541013',[40,10,50])]
        for date,principal in zip(['2027-01-01','2028-01-01','2056-01-01'],amounts)])


class TimingTests(unittest.TestCase):
    def test_month_filter_accepts_documented_last_coupon_date_but_not_wrong_year(self):
        ref=reference_fixture().copy()
        ref['maturity_year']=2029
        ref['maturity_date']=None
        ref['last_coupon_date']=['2029-07-01','2028-07-01']
        with patch('debitor.cli.load_reference',return_value=ref),patch('debitor.cli.load_cashflows',return_value=schedules()):
            frame,_,description=run_timing_question('best cashflow jul29',debtor_fixture(),parser().parse_args(['ask']))
            self.assertEqual(frame['isin'].tolist(),['DK0009540981'])
            self.assertIn('1 bonds excluded because maturity month is unknown',description)

    def test_nykredit_workbook_date_checks_isin_and_year(self):
        from debitor.providers.nykredit_reference import parse_last_coupon_date
        info=pd.DataFrame([['ID code / ISIN','DK0009554693'],['Maturity year',2029],['Last coupon date (dd-mm-yyyy)','01-07-2029']])
        with patch('debitor.providers.nykredit_reference.pd.read_excel',return_value=info):
            self.assertEqual(parse_last_coupon_date(b'xls','DK0009554693'),'2029-07-01')
            with self.assertRaisesRegex(ValueError,'ISIN'):
                parse_last_coupon_date(b'xls','DK0009552804')
            info.iloc[1,1]=2030
            with self.assertRaisesRegex(ValueError,'consistent'):
                parse_last_coupon_date(b'xls','DK0009554693')

    def test_cashflow_ranking_does_not_require_debtor_distribution(self):
        ref=reference_fixture().copy()
        ref['maturity_year']=2030
        ref['maturity_date']='2030-01-01'
        debtors=debtor_fixture().iloc[2:].copy()
        cash=schedules()
        cash=cash[cash['isin']=='DK0009541013']
        with patch('debitor.cli.load_reference',return_value=ref),patch('debitor.cli.load_cashflows',return_value=cash):
            frame,_,description=run_timing_question('best cashflow jan30',debtors,parser().parse_args(['ask']))
            self.assertEqual(frame['isin'].tolist(),['DK0009541013'])
            self.assertIn('1 missing/invalid/exhausted',description)

    def test_jan30_uses_exact_maturity_month_and_filter_keeps_it(self):
        ref=reference_fixture().copy()
        ref['maturity_year']=2030
        ref['maturity_date']=['2030-01-01','2030-10-01']
        args=parser().parse_args(['ask'])
        with patch('debitor.cli.load_reference',return_value=ref),patch('debitor.cli.load_cashflows',return_value=schedules()):
            frame,state,_=run_timing_question('which jan30 bonds has the best cash flow',debtor_fixture(),args)
            self.assertEqual(frame['isin'].tolist(),['DK0009540981'])
            self.assertEqual(state['request']['maturity_month'],1)
            frame,_,_=apply_filters({'maturity':2030,'limit':5},debtor_fixture(),args,state)
            self.assertEqual(frame['isin'].tolist(),['DK0009540981'])

    def test_earlier_principal_wins_independent_of_interest_and_publication(self):
        cash=schedules()
        cash.loc[cash['isin']=='DK0009540981','published_date']='2025-12-01'
        result=principal_timing(cash,['DK0009540981','DK0009541013','missing'])
        self.assertEqual(result.cashflow_as_of.unique().tolist(),['2026-01-01'])
        self.assertLess(result.wal_years.iloc[1],result.wal_years.iloc[0])
        years=(pd.to_datetime(['2027-01-01','2028-01-01','2056-01-01'])-pd.Timestamp('2026-01-01')).days/365.25
        self.assertAlmostEqual(result.wal_years.iloc[0],sum(years*pd.Series([.1,.1,.8])))
        self.assertEqual(result.principal_before_final_pct.tolist(),[20,50])
        self.assertIn('missing',result.attrs['excluded_cashflows'])
        cash['rente_belob']=float('nan')
        pd.testing.assert_frame_equal(result,principal_timing(cash,['DK0009540981','DK0009541013','missing']))

    def test_invalid_and_exhausted_schedules_excluded_not_best(self):
        cash=schedules()
        cash.loc[cash['isin']=='DK0009540981','afdrag_belob']=-1
        result=principal_timing(cash,['DK0009540981','DK0009541013'],as_of='2057-01-01')
        self.assertTrue(result.empty)
        self.assertEqual(len(result.attrs['excluded_cashflows']),2)

    def test_crossing_profiles_flag_tradeoff(self):
        cash=schedules()
        cash.loc[cash['isin']=='DK0009540981','afdrag_belob']=[10,80,10]
        self.assertEqual(crossing_principal_profiles(cash,['DK0009540981','DK0009541013'],'2026-01-01'),[('DK0009540981','DK0009541013')])

    def test_question_ranking_filters_limit_and_maturity_range(self):
        args=parser().parse_args(['ask'])
        with patch('debitor.cli.load_reference',return_value=reference_fixture()),patch('debitor.cli.load_cashflows',return_value=schedules()):
            frame,state,description=run_timing_question('which 5-56 RD or Nykredit has the best cash flow',debtor_fixture(),args)
            self.assertEqual(frame['isin'].tolist(),['DK0009541013','DK0009540981'])
            self.assertEqual(frame.attrs['ranking_metric'],'wal_years')
            self.assertGreater(frame.wal_gap_months.iloc[1],0)
            self.assertEqual(state['request']['issuer'],['nykredit','Realkredit Danmark'])
            self.assertIn('principal only',description)
            ranked,_,_=run_timing_question('top1 earliest repayments maturing between 2055-2057',debtor_fixture(),args)
            self.assertEqual(ranked['isin'].tolist(),['DK0009541013'])
            filtered,_,_=apply_filters({'limit':1},debtor_fixture(),args,state)
            self.assertEqual(filtered['isin'].tolist(),['DK0009541013'])
            with self.assertRaisesRegex(ValueError,'No matching bonds'):
                apply_filters({'min_outstanding':4e9},debtor_fixture(),args,state)
            detail,_,_=run_timing_question('best cashflow 954098',debtor_fixture(),args)
            self.assertEqual(detail['isin'].tolist(),['DK0009540981'])

    def test_tui_best_cashflow_routes_locally_even_in_llm_mode(self):
        async def check():
            app=create_app(parser().parse_args(['tui','--llm']),debtor_fixture())
            app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                question=app.query_one('#question',Input)
                question.value='best cashflow 5-56 RD or Nykredit'
                question.focus()
                await pilot.press('enter')
                await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'success')
                self.assertEqual(app.frame['isin'].tolist(),['DK0009541013','DK0009540981'])
        with patch('debitor.cli.load_reference',return_value=reference_fixture()),patch('debitor.cli.load_cashflows',return_value=schedules()),patch('debitor.queries.codex_queries.translate') as translate:
            asyncio.run(check())
            translate.assert_not_called()
