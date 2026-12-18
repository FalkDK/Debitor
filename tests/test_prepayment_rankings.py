import asyncio
import unittest
from unittest.mock import patch
import pandas as pd
from debitor.analysis.prepayment_analysis import rank_prepayments
from debitor.queries.prepayment_queries import run_prepayment_question,parse_payment_date
from debitor.cli import parser
from debitor.ui.debitor_tui import create_app
from test_screener import debtor_fixture
from textual.widgets import Input,Select


ISINS=['DK0009540981','DK0009541013','DK0009544462']


def refs():
    return pd.DataFrame([dict(isin=isin,issuer='Nykredit Realkredit A/S',coupon_pct=5,maturity_year=2056,
        maturity_date='2056-10-01',currency='DKK',callable=True,outstanding_dkk=amount,
        source_as_of='2026-10-23') for isin,amount in zip(ISINS,[3e9,1e9,2e9])])


def snapshots():
    return pd.DataFrame([dict(company='Nykredit Realkredit A/S',isin=isin,published_date=publication,
        termin_dato=payment,indfrielses_beloeb=amount)
        for publication,values in [('2026-10-12',[30e6,10e6,0]),('2026-10-19',[90e6,50e6,80e6])]
        for isin,amount in zip(ISINS,values)
        for payment in ['2027-01-01','2027-04-01']])


class PrepaymentRankingTests(unittest.TestCase):
    def test_level_ranking_and_weekly_percentage_point_changes(self):
        frame=rank_prepayments(snapshots(),refs(),ISINS,payment='2027-01-01')
        self.assertEqual(frame['isin'].tolist(),[ISINS[1],ISINS[2],ISINS[0]])
        self.assertEqual(frame.prepayment_pct.tolist(),[5,4,3])
        self.assertEqual(frame.amount_m.tolist(),[50,80,90])
        weekly=rank_prepayments(snapshots(),refs(),ISINS,payment='2027-01-01',weekly=True,limit=2)
        self.assertEqual(weekly['isin'].tolist(),[ISINS[1],ISINS[2]])
        self.assertEqual(weekly.jump_pp.tolist(),[4,4])
        self.assertEqual(weekly.previous_pct.tolist(),[1,0])

    def test_weekly_uses_previous_calendar_week_not_same_week_correction(self):
        extra=snapshots()[snapshots().published_date=='2026-10-19'].copy()
        extra['published_date']='2026-10-21'
        extra['indfrielses_beloeb']*=2
        frame=rank_prepayments(pd.concat([snapshots(),extra]),refs(),ISINS,'2027-01-01',weekly=True)
        self.assertEqual(set(frame.published_date),{'2026-10-21'})
        self.assertEqual(set(frame.previous_published),{'2026-10-12'})
        self.assertEqual(frame[frame['isin']==ISINS[1]].jump_pp.iloc[0],9)

    def test_missing_previous_entry_or_week_is_not_zero(self):
        frame=snapshots()
        frame=frame[~((frame['isin']==ISINS[1]) & (frame.published_date=='2026-10-12'))]
        ranked=rank_prepayments(frame,refs(),ISINS,'2027-01-01',weekly=True)
        self.assertNotIn(ISINS[1],ranked['isin'].tolist())
        frame.loc[frame.published_date=='2026-10-19','published_date']='2026-11-02'
        self.assertTrue(rank_prepayments(frame,refs(),ISINS,'2027-01-01',weekly=True).empty)

    def test_dates_do_not_become_coupon_or_maturity_filters_and_no_debtors_needed(self):
        defaults=parser().parse_args(['ask','--min-outstanding','0'])
        with patch('debitor.cli.load_reference',return_value=refs()),patch('debitor.cli.load_prepayments',return_value=snapshots()):
            frame,state,_=run_prepayment_question('show top20 bonds with highest % prepayment for 01/01/27',debtor_fixture().iloc[:1],defaults)
            self.assertEqual(frame['isin'].tolist(),[ISINS[1],ISINS[2],ISINS[0]])
            self.assertIsNone(state['request']['coupon'])
            self.assertIsNone(state['request']['maturity'])
            self.assertEqual(state['request']['prepayment_payment'],'2027-01-01')
            dated,state,_=run_prepayment_question('show prepayments for 5-56 bonds for 01/04/27',debtor_fixture(),defaults)
            self.assertEqual(state['request']['maturity'],2056)
            self.assertEqual(state['request']['prepayment_payment'],'2027-04-01')
            self.assertEqual(dated.ck93_amount_m.tolist(),[90,50,80])
            frame,state,_=run_prepayment_question('show bonds with biggest weeklly percentages jump in prepayment rate',debtor_fixture(),defaults)
            self.assertEqual(state['request']['prepayment_rank'],'weekly')
            self.assertEqual(frame.ck93_jump_pp.tolist(),[4,4,2])
            from debitor.queries.conversation import apply_filters
            filtered,_,_=apply_filters({'min_outstanding':2.5e9},debtor_fixture(),defaults,state)
            self.assertEqual(filtered['isin'].tolist(),[ISINS[0]])

    def test_payment_date_formats_and_invalid_dates(self):
        for text in ['01/01/27','1 January 2027','2027-01-01']:
            self.assertEqual(parse_payment_date('prepayments for '+text)[0],'2027-01-01')
        with self.assertRaises(ValueError):parse_payment_date('prepayments for 31/02/27')

    def test_tui_ranking_sets_requested_date_and_runs_without_llm(self):
        async def check():
            app=create_app(parser().parse_args(['tui','--llm','--min-outstanding','0']),debtor_fixture());app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                question=app.query_one('#question',Input)
                question.value='top 20 bonds highest prepayment % for 01/04/27'
                question.focus();await pilot.press('enter')
                await app.workers.wait_for_complete()
                await pilot.pause()
                await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'success')
                self.assertEqual(app.frame['isin'].tolist(),[ISINS[1],ISINS[2],ISINS[0]])
                self.assertEqual(app.query_one('#comparison-prepayment-payment',Select).value,'2027-04-01')
        with patch('debitor.cli.load_reference',return_value=refs()),patch('debitor.cli.load_prepayments',return_value=snapshots()),patch('debitor.queries.codex_queries.translate') as model:
            asyncio.run(check())
            model.assert_not_called()
