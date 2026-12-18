# Data and refreshes

## SQL configuration

Keep `DATABASE_URL` outside Git. The terminal also reads existing local
`.streamlit/secrets.toml` files for backwards compatibility. The environment
variable takes priority. No web application is required.

```bash
python debitor_cli.py refresh
python debitor_cli.py reference
python debitor_cli.py status
python debitor_cli.py compare --source sql --coupon 5 --maturity 2056
```

Nasdaq publications and issuer references refresh separately.

The TUI has Fetch Nasdaq, Reload data, Sync cached references and Fetch references
controls. Ctrl+R fetches Nasdaq publications into SQL, Ctrl+L reloads stored data,
and Ctrl+E exports the displayed result. Refresh reports stored, unchanged,
missing and failed feeds; failed feeds retain their previous snapshots.
Successful `reference` imports also update SQL when using the default SQL source.

## Issuer and Nasdaq references

`reference` imports issuer feeds and a starter set of official Nasdaq Copenhagen
admission announcements into `Data/bond_reference.csv`.
Use `--provider nykredit`, `dlr`, `rd`, `jyske`, `nordea` or `nasdaq` to refresh one provider.
Each row retains its source URL,
retrieval timestamp, coupon, maturity, issuer and instrument name. This is
**partial reference coverage**, not a complete or current list of listed bonds.
Different amortisation/interest-only variants remain separate ISINs.

| Provider | Official source | Fields / limitations |
| --- | --- | --- |
| Nykredit | [Bond data](https://www.nykredit.com/en-gb/investor-relations/bond-issuance/bond-data/) | Embedded catalogue; coupon, maturity year, callable and fixed/variable flags |
| DLR | [Bond data](https://dlr.dk/investor/bond-data/) | Embedded catalogue; explicit current coupon, maturity date, type and outstanding |
| RD | [Bond information](https://rd.dk/investor/funding/bond-types) | Bond-data workbook; coupon, maturity date, type, outstanding and publication date |
| Jyske | [Bond fact sheet](https://jyskeberegner-api.jyskebank.dk/download/udstedelser.xlsx) | Workbook; coupon, maturity date, callable/interest-only variants and publication date. Automated downloads can return a human-verification page. |
| Nordea | [Investor information](https://www.nordea.dk/privat/produkter/boliglaan/investor-information.html) and [final terms](https://www.nordea.com/en/investors/debt-and-rating/nordea-kredit-realkreditaktieselskab) | EMT Excel catalogue supplies ISIN/name/currency/maturity; official fixed-callable final terms supply verified fixed coupons. Floating and other unverified coupons remain missing. |

Nordea downloads are discovered from the official pages rather than assuming a
permanent dated file URL. Its aggregate HTT workbooks are not a bond catalogue.
`source_as_of` retains publication dates when supplied; `retrieved_at` is the
import time. Nordea's `coupon_as_of` and `terms_source_url` identify the separate
fixed-terms source. These dates can differ from the debtor snapshot date.

To import a workbook downloaded in your browser:

```bash
python debitor_cli.py reference --provider jyske --file 'Data/udstedelser.xlsx'
```

Local files are also supported for RD workbooks and saved DLR HTML using their
respective providers. A failed provider retains its cached rows. An `all` refresh saves successful providers and returns a nonzero exit status for partial results or failures.

Add further announcements:

```bash
python debitor_cli.py reference --provider nasdaq --url 'https://view.news.eu.nasdaq.com/view?id=ANNOUNCEMENT_ID&lang=en'
```

You can also supply `--reference another.csv` with columns
`isin,coupon_pct,maturity_date` (or `maturity_year`). Coupon 5 means 5%, not 0.05.
No reference data is read from other projects' database tables. Debtor XML loan
rates are not used as bond coupons. Admission terms are historical; floating-rate
coupon changes are not tracked by the Nasdaq importer. Nykredit supplies current
coupon, maturity year, fixed/variable status, callable status, open/closed status
and links to its per-ISIN spreadsheets. No exact maturity date is inferred from
a year-only field. Reference refresh does not refresh debtor distributions.

## Maturity dates

Nordea fixed-callable contractual maturity is taken from its official final
terms when available. The EMT catalogue can contain an issuance closing date in
its maturity field. Original catalogue dates are retained in
`catalogue_maturity_date/year`; `maturity_source_url` and `maturity_as_of` identify
the verified contractual maturity used by screening.

Month searches such as `best cashflow jul29` use exact reference maturity dates.
Where Nykredit supplies only a maturity year, verified final coupon dates from
its individual bond workbooks are cached in `Data/nykredit_coupon_dates.csv`,
with source URLs. A final coupon date is used for month selection only when its
year agrees with the reference maturity year; it does not replace contractual
maturity or XML payment amounts. Unknown months are excluded and counted.

`Fetch references` now checks every Nykredit catalogue bond for a documented final
coupon date, caches successful reads, and preserves them when individual downloads
fail. Unresolved dates make the provider result partial rather than fully successful.
Install the updated requirements to enable legacy `.xls` reads (`xlrd`).
`python debitor_cli.py status` reports maturity coverage by issuer: issuer maturity
dates, documented final coupon dates, year-only records, unknown terms and year
conflicts. The selection table and inspector show full dates when available;
the inspector identifies their basis. Final coupon dates remain separately labelled
and do not overwrite contractual maturity dates.
Optional dates checked against issuer final terms can be supplied with source links
in `Data/verified_maturities.csv`. They fill missing contractual dates, including
historical bonds that have disappeared from the current issuer catalogue.
