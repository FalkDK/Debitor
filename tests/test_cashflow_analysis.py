import asyncio
import unittest
from unittest.mock import patch
import pandas as pd
from debitor.analysis.cashflow_analysis import cashflow_schedule,compare_cashflows
from debitor.cli import parser
from debitor.ui.debitor_tui import create_app
from textual.widgets import Collapsible,Select,Input
from test_screener import debtor_fixture,reference_fixture

DATES=['2027-01-01','2027-04-01','2027-07-01','2027-10-01','2028-01-01','2028-04-01','2028-07-01','2028-10-01']
PRINCIPAL=[22842936,23004059,23166352,23329752,23494289,39612213,40307813,6998989562]
INTEREST=[50758940,50597783,50435489,50272050,50107460,49941707,49662243,49377872]
EXPECTED=[0.317495,0.319734,0.321990,0.324261,0.326548,0.550571,0.560239,97.279162]

def cashflow_fixture(isin='DK0009548109'):
    return pd.DataFrame([dict(company='Nykredit Realkredit A/S',isin=isin,published_date='2026-10-12',terminsdato=date,afdrag_belob=principal,rente_belob=interest) for date,principal,interest in zip(DATES,PRINCIPAL,INTEREST)])

class CashflowTests(unittest.TestCase):
    def test_954810_xml_principal_percentages_match_user_example(self):
        frame=cashflow_fixture();original=frame.copy(deep=True)
        schedule=cashflow_schedule(frame,'DK0009548109')
        self.assertEqual(schedule.terminsdato.tolist(),DATES)
        self.assertEqual(schedule.principal_pct.round(6).tolist(),EXPECTED)
        self.assertAlmostEqual(schedule.principal_pct.sum(),100)
        self.assertAlmostEqual(schedule.total_pct.sum(),100+sum(INTEREST)/sum(PRINCIPAL)*100)
        self.assertAlmostEqual(schedule.principal_remaining_pct.iloc[-1],0)
        self.assertEqual(schedule.principal_xml.sum(),7194746976)
        pd.testing.assert_frame_equal(frame,original)

    def test_latest_publication_only_and_missing_interest_is_not_zero(self):
        current=cashflow_fixture();old=current.copy();old['published_date']='2024-01-01';old['afdrag_belob']=1
        current.loc[0,'rente_belob']=float('nan')
        result=cashflow_schedule(pd.concat([old,current]),'DK0009548109')
        self.assertEqual(result.principal_pct.round(6).tolist(),EXPECTED)
        self.assertTrue(pd.isna(result.interest_pct.iloc[0]))
        self.assertTrue(pd.isna(result.total_pct.iloc[0]))
        self.assertTrue(cashflow_schedule(current,'missing').empty)

    def test_comparison_aligns_payment_dates_and_keeps_missing_schedules_missing(self):
        first=cashflow_fixture();second=cashflow_fixture('DK0009540981').iloc[[0,-1]].copy()
        second['afdrag_belob']=[50,50]
        result=compare_cashflows(pd.concat([first,second]),['DK0009548109','DK0009540981','missing'])
        self.assertEqual(result.groupby('isin').value_pct.sum().round(6).tolist(),[100,100])
        self.assertNotIn('missing',result['isin'].tolist())
        self.assertEqual(result[(result['isin']=='DK0009540981') & (result.payment=='2027-04-01')].value_pct.iloc[0],0)
        annual=compare_cashflows(first,['DK0009548109'],period='annual')
        self.assertEqual(annual.payment.tolist(),['2027','2028'])
        self.assertAlmostEqual(annual.value_pct.sum(),100)

    def test_remaining_chart_uses_principal_and_preserves_source_table(self):
        from debitor.ui.tui_comparison import remaining_principal_chart
        frame=pd.DataFrame([
            dict(isin='first',payment='2027-01-01',value_pct=20.0),
            dict(isin='first',payment='2027-04-01',value_pct=30.0),
            dict(isin='first',payment='2028-01-01',value_pct=50.0)])
        original=frame.copy(deep=True)
        chart=remaining_principal_chart(frame,['first'],['2027-04-01','2028-01-01'],70)
        lines=chart.plain.splitlines()
        # Hidden earlier payments still reduce the initial visible balance to 80%.
        self.assertIn('│',next(line for line in lines if line.startswith(' 80%'))[7:])
        self.assertIn('1',next(line for line in lines if line.startswith(' 50%'))[7:])
        self.assertIn('1',next(line for line in lines if line.startswith('  0%'))[7:])
        self.assertIn('2028-01-01',chart.plain)
        pd.testing.assert_frame_equal(frame,original)

    def test_cashflow_chart_uses_one_timeline_even_in_narrow_panel(self):
        from debitor.ui.tui_comparison import vertical_distribution_chart
        cash=pd.concat([cashflow_fixture('DK0009540981'),cashflow_fixture('DK0009541013')])
        frame=compare_cashflows(cash,['DK0009540981','DK0009541013'])
        chart=vertical_distribution_chart(frame,['DK0009540981','DK0009541013'],width=30,value_column='value_pct',category_column='payment',category_labels={date:date for date in frame.payment.unique()},wrap=False)
        self.assertEqual(chart.plain.count('0% └'),1)
        self.assertIn('2027-01-01',chart.plain)
        self.assertIn('2028-10-01',chart.plain)
        self.assertGreater(max(map(len,chart.plain.splitlines())),30)

    def test_tui_cashflow_is_lazy_and_explicit_query_uses_no_llm(self):
        data=debtor_fixture().iloc[[0]].copy();data['isin']='DK0009548109'
        ref=reference_fixture().iloc[[0]].copy();ref['isin']='DK0009548109'
        async def check():
            args=parser().parse_args(['tui','--llm'])
            app=create_app(args,data);app.question='explain 954810'
            with patch('debitor.cli.load_cashflows',return_value=cashflow_fixture()) as loader,patch('debitor.queries.codex_queries.translate') as translator:
                async with app.run_test(size=(180,60)) as pilot:
                    loader.assert_not_called();translator.assert_not_called()
                    app.query_one('#question',Input).value='cashflow 954810'
                    await pilot.press('enter')
                    for _ in range(40):
                        await pilot.pause(0.02)
                        if app.cashflows is not None and not app.busy:
                            break
                    translator.assert_not_called()
                    loader.assert_called_once()
                    self.assertFalse(app.query_one('#inspector-cashflow',Collapsible).collapsed)
                    self.assertEqual(app.query_one('#inspector-cashflow').parent.id,'detail-scroll')
                    self.assertEqual(app.query_one('#detail-scroll').children[-1].id,'inspector-cashflow')
                    self.assertEqual(cashflow_schedule(app.cashflows,app.inspected_isin).principal_pct.round(6).tolist(),EXPECTED)
        with patch('debitor.cli.load_reference',return_value=ref),patch('debitor.queries.conversation.load_reference',return_value=ref):
            asyncio.run(check())

    def test_tui_comparison_cashflow_ignores_borrower_filters(self):
        async def check():
            app=create_app(parser().parse_args(['tui']),debtor_fixture());app.question='give me 5-56'
            with patch('debitor.cli.load_cashflows',return_value=pd.concat([cashflow_fixture('DK0009540981'),cashflow_fixture('DK0009541013')])):
                async with app.run_test(size=(180,60)) as pilot:
                    app.query_one('#results').focus();await pilot.press('ctrl+a','c')
                    app.query_one('#comparison-segment',Select).value='business'
                    app.query_one('#comparison-view',Select).value='cashflow'
                    for _ in range(40):
                        await pilot.pause(0.02)
                        if 'value_pct' in app.comparison_frame:
                            break
                    self.assertEqual(app.query_one('#comparison-segment').styles.display,'none')
                    self.assertEqual(app.comparison_frame.groupby('isin').value_pct.sum().round(6).tolist(),[100,100])
                    original=app.comparison_frame.copy(deep=True)
                    app.query_one('#comparison-cashflow-visual',Select).value='payments'
                    await pilot.pause()
                    pd.testing.assert_frame_equal(app.comparison_frame,original)
                    app.query_one('#comparison-cashflow-visual',Select).value='remaining'
                    app.query_one('#comparison-cashflow-measure',Select).value='interest'
                    await pilot.pause()
                    expected=compare_cashflows(app.cashflows,list(original['isin'].unique()),'interest','payment')
                    pd.testing.assert_frame_equal(app.comparison_frame,expected)
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())
