import asyncio
from datetime import date
import unittest
from unittest.mock import patch,Mock
import pandas as pd
from debitor.analysis.prepayment_analysis import prepayment_view,latest_prepayments
from test_screener import debtor_fixture,reference_fixture


def reference():
    frame=reference_fixture()
    frame['currency']='DKK'
    frame['maturity_effective_date']='2056-10-01'
    frame['callable']=True
    frame['outstanding_as_of']='2026-10-19'
    frame['outstanding_source']='Issuer reported'
    return frame


def history():
    frame=pd.DataFrame([
        dict(company='Nykredit Realkredit A/S',isin=isin,published_date=publication,termin_dato=payment,indfrielses_beloeb=amount)
        for isin,publication,payment,amount in [
            ('DK0009540981','2026-10-05','2027-01-01',30e6),
            ('DK0009540981','2026-10-12','2027-01-01',60e6),
            ('DK0009540981','2026-10-19','2027-01-01',45e6),
            ('DK0009540981','2026-10-19','2027-04-01',3e6),
            ('DK0009541013','2026-10-05','2027-01-01',20e6)]])
    frame.attrs['publications']=[dict(company='Nykredit Realkredit A/S',published_date=d) for d in ['2026-10-05','2026-10-12','2026-10-19']]
    return frame


class PrepaymentTests(unittest.TestCase):
    def test_weekly_snapshots_not_summed_and_current_denominator_used(self):
        result=prepayment_view(history(),reference(),['DK0009540981','DK0009541013'])
        jan=result[(result['isin']=='DK0009540981') & (result.payment=='2027-01-01')]
        self.assertEqual(jan.amount_m.tolist(),[30,60,45])
        self.assertEqual(jan.prepayment_pct.tolist(),[1,2,1.5])
        self.assertEqual(jan.delta_m.iloc[1:].tolist(),[30,-15])
        current=latest_prepayments(result)
        self.assertEqual(current[(current['isin']=='DK0009540981') & (current.payment=='2027-01-01')].amount_m.iloc[0],45)
        missing=current[current['isin']=='DK0009541013']
        self.assertTrue(missing.amount.isna().all())
        self.assertEqual(set(missing.status),{'Not listed'})
        self.assertFalse(missing.early_redemption.any())
        updated=reference();updated['outstanding_dkk']=1.5e9
        changed=prepayment_view(history(),updated,['DK0009540981'])
        self.assertEqual(changed[changed.payment=='2027-01-01'].prepayment_pct.tolist(),[2,4,3])

    def test_maturity_and_unknown_currency_do_not_create_false_early_flags_or_percentages(self):
        ref=reference();ref['maturity_effective_date']='2027-01-01'
        ref['currency']='EUR';ref['outstanding_dkk']=float('nan')
        current=latest_prepayments(prepayment_view(history(),ref,['DK0009540981']))
        self.assertFalse(current.early_redemption.any())
        self.assertEqual(set(current.status),{'At/after maturity'})
        self.assertTrue(current.prepayment_pct.isna().all())
        self.assertEqual(current.amount_m.tolist(),[45,3])

    def test_new_payment_dates_and_missing_publications_remain_separate(self):
        old=history()
        extra=old.iloc[[0]].copy();extra['published_date']='2027-01-04';extra['termin_dato']='2027-07-01';extra['indfrielses_beloeb']=9e6
        combined=pd.concat([old,extra],ignore_index=True)
        result=prepayment_view(combined,reference(),['DK0009540981'])
        latest=latest_prepayments(result)
        self.assertEqual(latest[latest.payment=='2027-07-01'].amount_m.iloc[0],9)
        self.assertNotIn('2027-01-01',latest.payment.tolist())
        self.assertEqual(set(result[result.payment=='2027-01-01'].published_date),{'2026-10-05','2026-10-12','2026-10-19'})

    def test_empty_published_file_does_not_reuse_older_positive_amount(self):
        frame=history()
        frame.attrs['publications'].append(dict(company='Nykredit Realkredit A/S',published_date='2026-10-26'))
        current=latest_prepayments(prepayment_view(frame,reference(),['DK0009540981']))
        self.assertEqual(set(current.published_date),{'2026-10-26'})
        self.assertTrue(current.amount.isna().all())

    def test_new_issuer_payment_date_appears_even_when_selected_isin_is_absent(self):
        frame=history()
        extra=frame.iloc[[0]].copy()
        extra['isin']='DK0009541013'
        extra['termin_dato']='2027-07-01'
        extra['published_date']='2027-01-04'
        frame=pd.concat([frame,extra],ignore_index=True)
        current=latest_prepayments(prepayment_view(frame,reference(),['DK0009540981']))
        july=current[current.payment=='2027-07-01']
        self.assertEqual(len(july),1)
        self.assertEqual(july.status.iloc[0],'Not listed')
        self.assertTrue(pd.isna(july.amount.iloc[0]))

    def test_ck93_sql_snapshots_and_same_day_corrections_are_transactional(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        import debitor.data.data_loader_sql as sql
        engine=create_engine('sqlite://')
        sql.Base.metadata.create_all(engine)
        xml=lambda amount:f'<ekstraordindfrielser><ekstraordindfrielse><isin>DK0009540981</isin><termin_dato>2027-01-01</termin_dato><indfrielses_beloeb>{amount}</indfrielses_beloeb></ekstraordindfrielse></ekstraordindfrielser>'
        with patch.object(sql,'Session',sessionmaker(bind=engine)):
            for day,amount in [(5,30e6),(12,60e6),(12,45e6)]:
                self.assertTrue(sql.process_xml('Nykredit Realkredit A/S','Nykredit',date(2026,10,day),xml(amount),sql.DocumentType.prepayment,raise_on_error=True))
            with self.assertRaises(Exception):
                sql.process_xml('Nykredit Realkredit A/S','Nykredit',date(2026,10,12),'<invalid/>',sql.DocumentType.prepayment,raise_on_error=True)
            frame=sql.get_prepayment_history()
            self.assertEqual(frame.indfrielses_beloeb.tolist(),[30e6,45e6])
            self.assertEqual(len(frame.attrs['publications']),2)
            self.assertTrue(sql.process_xml('Nykredit Realkredit A/S','Nykredit',date(2026,10,19),'<ekstraordindfrielser/>',sql.DocumentType.prepayment,raise_on_error=True))
            self.assertEqual(len(sql.get_prepayment_history().attrs['publications']),3)

    def test_backfill_keeps_newest_correction_per_day_and_skips_non_data_news(self):
        from sqlalchemy import create_engine
        import debitor.data.data_loader_sql as sql
        def item(date,url,title='Prepayments'):
            return dict(published=date,headline=title,attachment=[dict(mimetype='text/xml',fileName='CK93.xml',attachmentUrl=url)] if url else [])
        news=dict(results=dict(item=[item('2026-10-19 08:00:00','latest'),item('2026-10-12 08:00:00','original'),
            item('2026-10-12 09:00:00','corrected'),item('2026-10-14 09:00:00',None,'Funding plans and early redemptions')]))
        response=Mock(text='<ekstraordindfrielser/>')
        with patch.object(sql,'get_engine',return_value=create_engine('sqlite://')),patch.object(sql,'get_news',return_value=news),patch.object(sql.requests,'get',return_value=response) as download,patch.object(sql,'process_xml',return_value=True) as store:
            report=sql.fetch_prepayment_history(companies=['Nykredit Realkredit A/S'])
            self.assertEqual(report.status.tolist(),['stored'])
            self.assertEqual([call.args[0] for call in download.call_args_list],['corrected','latest'])
            self.assertEqual(store.call_count,2)

    def test_question_and_tui_prepaid_followup_run_locally(self):
        from debitor.cli import parser
        from debitor.ui.debitor_tui import create_app
        from debitor.queries.conversation import run_question
        from textual.widgets import Select,Input,Static
        async def check():
            app=create_app(parser().parse_args(['tui','--llm']),debtor_fixture())
            app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                question=app.query_one('#question',Input)
                question.value='show their prepayments';question.focus()
                await pilot.press('enter')
                await app.workers.wait_for_complete()
                self.assertEqual(app.query_state,'success')
                self.assertEqual(app.query_one('#comparison-view',Select).value,'prepayments')
                self.assertEqual(set(app.frame.ck93_status),{'Early redemption announced','Not listed'})
                app.query_one('#comparison-prepayment-payment',Select).value='2027-04-01'
                await pilot.pause()
                self.assertIn('payment 2027-04-01',str(app.query_one('#comparison-body',Static).content.renderables[2]))
                app.inspect_bond('DK0009540981')
                self.assertFalse(app.comparison_frame.empty)
        # The TUI derives effective maturity from source fields on each refresh.
        bonds = reference().assign(maturity_date='2056-10-01')
        with patch('debitor.cli.load_reference',return_value=bonds),patch('debitor.cli.load_prepayments',return_value=history()),patch('debitor.queries.codex_queries.translate') as model:
            asyncio.run(check())
            model.assert_not_called()

    def test_loading_error_waits_for_explicit_retry(self):
        from debitor.cli import parser
        from debitor.ui.debitor_tui import create_app
        from textual.widgets import Select
        async def check(loader):
            app=create_app(parser().parse_args(['tui']),debtor_fixture());app.question='give me 5-56'
            async with app.run_test(size=(180,60)) as pilot:
                app.marked_isins=set(app.display_isins)
                app.query_one('#comparison-view',Select).value='prepayments'
                app.toggle_comparison()
                await app.workers.wait_for_complete()
                await pilot.pause()
                app.render_comparison()
                self.assertEqual(loader.call_count,1)
                self.assertIn('Could not load CK93',app.prepayment_error)
                app.ensure_prepayments(force=True)
                await app.workers.wait_for_complete()
                self.assertEqual(loader.call_count,2)
        with patch('debitor.cli.load_reference',return_value=reference()),patch('debitor.cli.load_prepayments',side_effect=RuntimeError('private connection details')) as loader:
            asyncio.run(check(loader))
