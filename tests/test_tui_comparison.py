import asyncio
import unittest
from unittest.mock import patch
import pandas as pd
from textual.widgets import DataTable, Select, Input
from debitor.cli import parser
from debitor.ui.debitor_tui import create_app
from debitor.ui.tui_comparison import comparison_distributions, comparison_averages, vertical_distribution_chart
from test_screener import debtor_fixture,reference_fixture


class TUIComparisonTests(unittest.TestCase):
    def test_chart_marks_missing_bonds_without_losing_order_or_treating_as_zero(self):
        isins=['DK0004632130','DK0006360615','DK0009540981']
        frame=comparison_distributions(debtor_fixture(),isins)
        for width in [30,125]:
            chart=vertical_distribution_chart(frame,isins,width).plain
            self.assertIn('1  DK0004632130 · No data available',chart)
            self.assertIn('2  DK0006360615 · No data available',chart)
            self.assertIn('3  DK0009540981 · Nykredit',chart)
        self.assertEqual(frame['isin'].unique().tolist(),['DK0009540981'])
        empty=comparison_distributions(debtor_fixture(),isins[:2])
        self.assertIn('No data available',vertical_distribution_chart(empty,isins[:2]).plain)

    def test_compare_button_and_marks_handle_partially_and_fully_missing_debtors(self):
        from textual.widgets import Static
        async def check():
            app=create_app(parser().parse_args(['tui']),debtor_fixture())
            app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                present=app.frame.iloc[[0]].copy()
                rd=present.copy();rd['isin']='DK0004632130';rd['company']='Realkredit Danmark A/S'
                dlr=present.copy();dlr['isin']='DK0006360615';dlr['company']='DLR Kredit A/S'
                app.render_frame(pd.concat([rd,dlr,present],ignore_index=True))
                await pilot.click('#mark-all')
                await pilot.click('#compare-marked')
                self.assertTrue(app.comparison_open)
                self.assertEqual(app.comparison_frame['isin'].unique().tolist(),['DK0009540981'])
                from io import StringIO
                from rich.console import Console
                output=StringIO()
                Console(file=output,width=180).print(app.query_one('#comparison-body',Static).content)
                content=output.getvalue()
                self.assertIn('No debtor distribution:',content)
                for view in ['average','distribution']:
                    app.query_one('#comparison-view',Select).value=view
                    await pilot.pause()
                    self.assertFalse(app.comparison_frame.empty)
                table=app.query_one('#results',DataTable)
                table.focus();table.move_cursor(row=2)
                await pilot.press('space')
                self.assertTrue(app.comparison_frame.empty)
                self.assertIn('Missing records are not zero',str(app.query_one('#comparison-body',Static).content))
                await pilot.resize_terminal(100,45)
                await pilot.press('space')
                self.assertFalse(app.comparison_frame.empty)
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())

    def test_question_status_reports_running_success_and_failure(self):
        from textual.widgets import Static
        async def check():
            app=create_app(parser().parse_args(['tui']),debtor_fixture())
            app.question='give me 5-56'
            async with app.run_test(size=(160,55)) as pilot:
                self.assertEqual(app.query_state,'success')
                question=app.query_one('#question',Input)
                original=asyncio.to_thread
                gate=asyncio.Event()
                async def delayed(*args,**kwargs):
                    await gate.wait()
                    return await original(*args,**kwargs)
                with patch('debitor.ui.debitor_tui.asyncio.to_thread',side_effect=delayed):
                    question.focus()
                    await pilot.press('enter')
                    try:
                        self.assertEqual(app.query_state,'loading')
                        self.assertIn('RUNNING',str(app.query_one('#query-status',Static).content))
                    finally:
                        gate.set()
                    await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'success')
                self.assertIn('2 matching ISINs',str(app.query_one('#query-status',Static).content))
                previous=app.frame.copy(deep=True)
                question.value=''
                await pilot.press('enter')
                await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'failed')
                self.assertIn('Type a question',str(app.query_one('#query-status',Static).content))
                pd.testing.assert_frame_equal(app.frame,previous)
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())

    def test_question_double_click_replaces_entire_prompt(self):
        async def check():
            app=create_app(parser().parse_args(['tui']),debtor_fixture())
            app.question='give me 5-56'
            async with app.run_test(size=(160,55)) as pilot:
                question=app.query_one('#question',Input)
                await pilot.click('#question',offset=(5,1),times=2)
                await pilot.press('n','e','w')
                self.assertEqual(question.value,'new')
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())

    def test_selection_shares_use_whole_bond_despite_segment_ranking(self):
        from debitor.ui.terminal_views import terminal_table
        debtors=debtor_fixture().iloc[:1].copy()
        business=debtors.copy()
        business['laan_gruppe']='B'
        business['restgaeld_obl']=900
        business['restgaeld_obl_kontant']=100
        debtors=pd.concat([debtors,business],ignore_index=True)
        frame=debtors[['company','isin','published_date']].iloc[:1].copy()
        frame['rank']=1
        frame['cash_loan_pct']=5.0
        frame['coupon_pct']=5.0
        frame['maturity_year']=2056
        original=frame.copy(deep=True)
        display=terminal_table(frame,debtors=debtors)
        self.assertEqual(display['Private %'].iloc[0],50)
        self.assertEqual(display['Business %'].iloc[0],50)
        self.assertEqual(display['Cash share %'].iloc[0],5)
        self.assertEqual(display['Maturity'].iloc[0],'2056')
        self.assertIn('Coupon %',display)
        pd.testing.assert_frame_equal(frame,original)

    def test_percentages_use_each_bonds_selected_segment_and_type(self):
        rows=pd.DataFrame([
            dict(company='Nykredit',isin=isin,published_date=date,laan_gruppe=group,restgaeldinterval=interval,restgaeld_obl=bond,restgaeld_obl_kontant=cash)
            for isin,date,group,interval,bond,cash in [
                ('first','2026-09-21','A',1,60,10),('first','2026-09-21','B',2,20,10),
                ('second','2026-09-25','A',1,0,50),('second','2026-09-25','B',2,50,0),
                ('first','2026-09-21','C',1,9999,9999),
            ]])
        frame=comparison_distributions(rows,['first','second'])
        self.assertEqual(frame.groupby('isin').share_pct.sum().tolist(),[100,100])
        self.assertEqual(frame.loc[(frame['isin']=='first') & (frame.restgaeldinterval==1),'share_pct'].iloc[0],70)
        self.assertEqual(frame.published_date.nunique(),2)
        pd.testing.assert_series_equal(frame.private_pct+frame.business_pct,frame.share_pct,check_names=False)
        cash=comparison_distributions(rows,['first','second'],'cash','business')
        self.assertEqual(cash.loc[(cash['isin']=='first') & (cash.restgaeldinterval==2),'share_pct'].iloc[0],100)
        self.assertTrue(cash.loc[cash['isin']=='second','share_pct'].isna().all())
        private=comparison_distributions(rows,['first'],'bond','private')
        self.assertEqual(private.loc[private.restgaeldinterval==1,'share_pct'].iloc[0],100)
        self.assertEqual(private.business_pct.sum(),0)

    def test_average_comparison_weights_counts_and_keeps_zero_loan_intervals_missing(self):
        rows=pd.DataFrame([
            dict(company='Jyske',isin=isin,published_date='2026-09-21',laan_gruppe=group,restgaeldinterval=1,
                 restgaeld_obl=bond,restgaeld_obl_kontant=cash,antal_obl_laan=count,antal_kontant_laan=1)
            for isin,group,bond,cash,count in [('first','A',60,10,2),('first','B',20,10,1),('second','A',80,0,1)]])
        result=comparison_averages(rows,['first','second'],'bond','all')
        self.assertAlmostEqual(result.loc[(result['isin']=='first') & (result.restgaeldinterval==1),'average_dkk'].iloc[0],80/3)
        self.assertEqual(result.loc[(result['isin']=='second') & (result.restgaeldinterval==1),'average_dkk'].iloc[0],80)
        self.assertTrue(result.loc[result.restgaeldinterval==2,'average_dkk'].isna().all())
        private=comparison_averages(rows,['first'],'bond','private')
        self.assertEqual(private.loc[private.restgaeldinterval==1,'average_dkk'].iloc[0],30)
        cash=comparison_averages(rows,['first'],'cash','all')
        self.assertEqual(cash.loc[cash.restgaeldinterval==1,'average_dkk'].iloc[0],10)
        chart=vertical_distribution_chart(result,['first','second'],100,value_column='average_m',unit='DKKm')
        self.assertIn('DKKm',chart.plain)
        self.assertNotIn('%',chart.plain)

    def test_vertical_chart_has_interval_labels_bond_key_and_common_scale(self):
        frame=comparison_distributions(debtor_fixture(),['DK0009540981','DK0009541013'])
        for width in [100,40]:
            chart=vertical_distribution_chart(frame,['DK0009540981','DK0009541013'],width)
            self.assertIn('100%',chart.plain)
            self.assertIn('0–200k',chart.plain)
            self.assertIn('>50m',chart.plain)
            self.assertIn('1  DK0009540981',chart.plain)
            self.assertIn('2  DK0009541013',chart.plain)
            self.assertLessEqual(max(len(line) for line in chart.plain.splitlines() if '│' in line),width)

    def test_keyboard_marks_compares_changes_controls_and_prunes_filtered_marks(self):
        async def check():
            args=parser().parse_args(['tui'])
            app=create_app(args,debtor_fixture());app.question='give me 5-56'
            async with app.run_test(size=(160,55)) as pilot:
                table=app.query_one('#results',DataTable);table.focus()
                await pilot.press('space')
                self.assertEqual(app.marked_isins,{'DK0009540981'})
                await pilot.press('down','space','c')
                await pilot.pause()
                self.assertEqual(len(app.marked_isins),2)
                self.assertTrue(app.comparison_open)
                self.assertEqual(set(app.comparison_frame['isin']),app.marked_isins)
                app.query_one('#comparison-kind',Select).value='cash'
                app.query_one('#comparison-segment',Select).value='private'
                await pilot.pause()
                self.assertEqual(app.comparison_frame.groupby('isin').share_pct.sum().tolist(),[100,100])
                app.query_one('#comparison-view',Select).value='average'
                await pilot.pause()
                self.assertIn('average_dkk',app.comparison_frame)
                actual=app.comparison_frame[app.comparison_frame.restgaeldinterval==1].set_index('isin')
                self.assertEqual(actual.loc['DK0009540981','average_dkk'],900)
                self.assertEqual(actual.loc['DK0009541013','average_dkk'],400)
                app.query_one('#question',Input).focus()
                app.query_one('#question',Input).value=''
                await pilot.press('c','space')
                self.assertTrue(app.comparison_open)
                self.assertEqual(app.query_one('#question',Input).value,'c ')
                table.focus()
                await pilot.press('ctrl+a')
                self.assertEqual(len(app.marked_isins),2)
                app.query_one('#min-outstanding',Input).value='4000'
                await app.apply_current_filters()
                self.assertEqual(len(app.marked_isins),0)
                self.assertTrue(app.comparison_frame.empty)
        with patch('debitor.cli.load_reference',return_value=reference_fixture()):
            asyncio.run(check())
