from html import escape
import json
from unittest.mock import patch
import unittest

from debitor.providers.issuer_reference import parse_dlr, parse_jyske, parse_rd
from debitor.providers.nordea_reference import combine, parse_fixed_text
import pandas as pd


class IssuerReferenceTests(unittest.TestCase):
    def test_nordea_prefers_published_document_link(self):
        from debitor.providers.nordea_reference import discover_sources
        document = dict(name_2="Fixed rate callables", uri="https://www.nordea.com/storage.pdf",
                        url="https://www.nordea.com/en/doc/terms.pdf")
        payload = escape(json.dumps({"results": [document]}))
        _, url = discover_sources('<a href="/emt.xlsx">EMT</a>',
                                  f'<vue-documents-list first-results="{payload}"></vue-documents-list>')
        self.assertEqual(url, document["url"])

    def test_curl_timeout_remains_a_provider_timeout(self):
        import requests
        import subprocess
        from debitor.providers.issuer_reference import download, DLR_URL
        with patch("debitor.providers.issuer_reference.requests.get", side_effect=requests.Timeout()), \
             patch("debitor.providers.issuer_reference.subprocess.check_output", side_effect=subprocess.CalledProcessError(28, "curl")):
            with self.assertRaises(requests.Timeout):
                download(DLR_URL)

    def test_dlr_uses_explicit_current_coupon(self):
        rows = [dict(isin="DK0006363049", name="0,00% DLR CB6 RF 2031",
                     currency="DKK", coupon_pct=2.48, maturity_date="2031-07-01T00:00:00.000",
                     fixed_variable="Variable", bond_characteristics="Floater", ann_type="Ann. var",
                     circulating_amount_dkk="9443697261")]
        html = '<dlr-bond-data v-bind:bonddata="' + escape(json.dumps(rows)) + '"></dlr-bond-data>'
        result = parse_dlr(html).iloc[0]
        self.assertEqual(result.coupon_pct, 2.48)
        self.assertEqual(result.maturity_year, 2031)
        self.assertFalse(result.fixed_coupon)

    def test_jyske_coupon_and_publication_date(self):
        row = {"ISIN":"DK0009409922", "Name":"5% 111.E. 56", "Currency":"DKK",
               "Coupon":5, "Maturity date":pd.Timestamp("2056-10-01"),
               "Coupon type":"Fixed", "Callability":"Callable", "Amortisation":"Annuity",
               "Interest Only Periode":0, "Volume circulating, DKK":1_000_000}
        with patch("debitor.providers.issuer_reference.read_table", return_value=([row], [("Date of publication: 14-10-2026",)])):
            result = parse_jyske(b"").iloc[0]
        self.assertEqual(result.coupon_pct, 5)
        self.assertEqual(result.source_as_of, "2026-10-14")
        self.assertEqual(result.outstanding_dkk, 1_000_000)

    def test_rd_maturity_uses_date_not_display_name(self):
        row = {"ISIN":"DK0003211928", "Name":"08.00 F RD 2029", "Currency":"DKK",
               "Coupon rate":8, "Maturity":pd.Timestamp("2027-01-01"),
               "Fixed or floating rate":"Fixed", "Callable":"Y",
               "Repayment profile":"Annuity", "Outstanding amount":2114.3}
        with patch("debitor.providers.issuer_reference.read_table", return_value=([row], [("Updated 02OCT26",)])):
            result = parse_rd(b"").iloc[0]
        self.assertEqual(result.maturity_year, 2027)
        self.assertEqual(result.source_as_of, "2026-10-02")

    def test_nordea_fixed_table_uses_last_date_and_keeps_unknown_coupons(self):
        terms = parse_fixed_text("SDRO DK0002058346 5,00% 22-05-2023 45068 31-08-2026 01-10-2056 No\nPublished on 4 December 2024", "https://terms.example")
        self.assertEqual(terms.maturity_date.iloc[0], "2056-10-01")
        self.assertEqual(terms.coupon_pct.iloc[0], 5)
        catalogue = pd.DataFrame([dict(isin="DK0002058346", instrument_name="5NDASDRO56", source_url="https://catalogue.example"),
                                  dict(isin="DK0002065473", instrument_name="2.25% variable", source_url="https://catalogue.example")])
        result = combine(catalogue, terms).set_index("isin")
        self.assertTrue(pd.isna(result.loc["DK0002065473", "coupon_pct"]))
        self.assertEqual(result.loc["DK0002058346", "terms_source_url"], "https://terms.example")

    def test_nordea_4_56_uses_contractual_maturity_not_catalogue_closing_date(self):
        lines='\n'.join(f'SDRO {isin} 4,00% 11-12-2023 11-12-2023 31-08-2026 01-10-2056 Yes' for isin in ['DK0002059237','DK0002059906','DK0002060086'])
        terms=parse_fixed_text(lines+'\nPublished on 4 December 2024','https://terms.example')
        catalogue=pd.DataFrame([dict(isin=isin,instrument_name='4NDASDRO56',coupon_pct=4,maturity_date='2026-08-31',maturity_year=2026,source_url='https://emt.example') for isin in terms['isin']])
        result=combine(catalogue,terms)
        self.assertEqual(result.maturity_year.tolist(),[2056,2056,2056])
        self.assertEqual(result.maturity_date.tolist(),['2056-10-01']*3)
        self.assertEqual(result.catalogue_maturity_date.tolist(),['2026-08-31']*3)
        self.assertEqual(result.maturity_source_url.tolist(),['https://terms.example']*3)
        self.assertEqual(result.maturity_as_of.tolist(),['2024-12-04']*3)



if __name__ == "__main__":
    unittest.main()
