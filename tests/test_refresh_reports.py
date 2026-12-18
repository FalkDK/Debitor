import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import pandas as pd
from debitor.cli import parser, refresh_reference_cache
from debitor.data.refresh_reports import refresh_summary
from debitor.data.reference_store import with_outstanding_fallback, attach_reference


class RefreshReportTests(unittest.TestCase):
    def test_nasdaq_unchanged_is_success_missing_publication_is_partial(self):
        report=pd.DataFrame([dict(company='DLR',document_type='debtor',status='stored'),dict(company='RD',document_type='cashflow',status='unchanged')])
        self.assertIn('ALL SUCCESSFUL',refresh_summary(report,'Nasdaq'))
        report.loc[1,'status']='no_publication'
        text=refresh_summary(report,'Nasdaq')
        self.assertIn('PARTIAL SUCCESS',text)
        self.assertIn('RD / cashflow: no_publication',text)
        report['status']='error'
        self.assertIn('FAILED',refresh_summary(report,'Nasdaq'))

    def test_reference_success_includes_csv_and_sql_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            args=parser().parse_args(['reference','--provider','jyske','--reference',str(Path(directory)/'ref.csv')])
            frame=pd.DataFrame([dict(isin='DK0009399941',coupon_pct=1,outstanding_dkk=3e9)])
            with patch('debitor.providers.issuer_reference.fetch_reference',return_value=frame),patch('debitor.cli.sync_reference',return_value=1):
                report=refresh_reference_cache(args)
            self.assertEqual(report.provider.tolist(),['jyske','CSV cache','SQL sync'])
            self.assertIn('ALL SUCCESSFUL',refresh_summary(report,'References'))
            with patch('debitor.providers.issuer_reference.fetch_reference',return_value=frame),patch('debitor.cli.sync_reference',side_effect=RuntimeError('private database details')):
                report=refresh_reference_cache(args)
            self.assertIn('PARTIAL SUCCESS',refresh_summary(report,'References'))
            self.assertEqual(report.iloc[-1].provider,'SQL sync')
            self.assertEqual(report.iloc[-1].status,'error')
            self.assertNotIn('private database details',str(report))

    def test_maturity_conflict_report(self):
        with tempfile.TemporaryDirectory() as directory:
            args = parser().parse_args(['reference','--provider','nykredit','--source','xml',
                                        '--reference',str(Path(directory)/'ref.csv')])
            frame = pd.DataFrame([dict(isin='DK0004717717',maturity_year=2038)])
            frame.attrs['maturity_errors'] = [dict(isin='DK0004717717',error='CouponYearMismatch')]
            with patch('debitor.providers.nykredit_reference.fetch_reference',return_value=frame):
                report = refresh_reference_cache(args)
            self.assertEqual(report.iloc[0].status,'partial')
            self.assertIn('1 final coupon years differ',report.iloc[0].detail)

    def test_failed_or_empty_fetch_preserves_existing_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            cache=Path(directory)/'ref.csv';cache.write_text('isin,coupon_pct\nDK0009399941,1\n')
            args=parser().parse_args(['reference','--provider','jyske','--source','xml','--reference',str(cache)])
            for result in [pd.DataFrame(),None]:
                with self.subTest(result=result),patch('debitor.providers.issuer_reference.fetch_reference',return_value=result):
                    report=refresh_reference_cache(args)
                self.assertIn('FAILED',refresh_summary(report,'References'))
                self.assertEqual(cache.read_text(),'isin,coupon_pct\nDK0009399941,1\n')

    def test_fallback_for_every_issuer_and_missing_metadata_stays_unmapped(self):
        for issuer in ['DLR Kredit A/S','Jyske Realkredit A/S','Nordea Kredit','Nykredit Realkredit A/S','Realkredit Danmark A/S']:
            with self.subTest(issuer=issuer):
                debtors=pd.DataFrame([dict(company=issuer,isin='DK0002055839',published_date='2026-09-21',laan_gruppe='A',restgaeld_obl=2e9,restgaeld_obl_kontant=0)])
                ref=pd.DataFrame(columns=['isin','coupon_pct','maturity_year','outstanding_dkk'])
                effective=with_outstanding_fallback(ref,debtors)
                self.assertEqual(effective.outstanding_dkk.iloc[0],2e9)
                joined=attach_reference(debtors,effective)
                self.assertFalse(joined.reference_mapped.iloc[0])
