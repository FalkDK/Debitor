import unittest
from unittest.mock import Mock, patch
import pandas as pd
import debitor.data.data_loader_sql as sql


class PublicationSelectionTests(unittest.TestCase):
    def run_fetch(self, xml_day):
        items = [dict(published='2026-10-19 09:43:11 +0000', attachment=[
            dict(mimetype='application/pdf', attachmentUrl='pdf')]),
            dict(published=f'{xml_day} 09:28:14 +0000', attachment={
                'mimetype': 'application/octet-stream', 'attachmentUrl': 'xml'})]
        company = 'Nordea Kredit Realkreditaktieselskab'
        with patch.object(sql, 'get_engine'), patch.object(sql.Base.metadata, 'create_all'), \
             patch.object(sql, 'company_data', {company: sql.company_data[company]}), \
             patch.object(sql, 'fetch_prepayment_history', return_value=pd.DataFrame()), \
             patch.object(sql, 'get_news', return_value={'results': {'item': items}}), \
             patch.object(sql.requests, 'get', return_value=Mock(text='<xml/>')) as download, \
             patch.object(sql, 'process_xml', return_value=True) as store:
            report = sql.fetch_and_process_xml()
            return report, download.call_args_list, store.call_args_list

    def test_pdf_companion_uses_same_day_xml(self):
        report, downloads, stored = self.run_fetch('2026-10-19')
        self.assertEqual(report.status.tolist(), ['stored', 'stored'])
        self.assertEqual([call.args[0] for call in downloads], ['xml', 'xml'])
        self.assertEqual(str(stored[0].args[2]), '2026-10-19')

    def test_missing_xml_does_not_fall_back_to_older_day(self):
        report, downloads, stored = self.run_fetch('2026-09-21')
        self.assertEqual(report.status.tolist(), ['error', 'error'])
        self.assertIn('no XML attachment', report.detail.iloc[0])
        self.assertEqual(downloads, [])
        self.assertEqual(stored, [])
