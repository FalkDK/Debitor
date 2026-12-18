# Debitor

Explore Danish mortgage bonds in a terminal. Compare borrower distributions,
inspect cash flows and track prepayments with the interactive TUI or CLI.

## Run

Use Python 3.10 or newer. For SQL mode, set `DATABASE_URL` in your environment
to a PostgreSQL database you control. The refresh commands write to this database.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python debitor_cli.py refresh
python debitor_cli.py reference
python debitor_cli.py tui
```

For offline analysis, supply your own dated XML files in `Data/` (for example
`2024-08-19_Nykredit.xml`) and run `python debitor_cli.py tui --source xml`.
Use `python debitor_cli.py reference --source xml` while online to build a local
reference cache for coupon and maturity filters. Local snapshots and credentials
are excluded from Git.

## CLI examples

```bash
python debitor_cli.py list
python debitor_cli.py compare --issuer Nykredit
python debitor_cli.py distribution --isin DK0009540981
python debitor_cli.py reference
python debitor_cli.py ask "compare 5-56 bonds"
python debitor_cli.py distribution --coupon 5 --maturity 2056 --csv comparison.csv
```

Both interfaces default to SQL. Use `python debitor_cli.py sync-reference`
to import a local reference CSV into the SQL table keyed by ISIN.
Both interfaces show publication dates. Issuers can publish on
different dates. No matching bonds means no match in the loaded snapshots, not
that the securities do not exist.

## Conversational screener

Try these questions and follow-ups in the TUI.

- `give me 5-56` selects 5% bonds maturing in 2056.
- `show their distributions` displays loan-size distributions for those ISINs.
- `only Jyske` narrows the previous result while keeping its query type.
- `rank those by business cash-loan share` ranks the selected bonds.
- `explain 9399941` resolves the short code and displays bond data plus the
  business cash-loan share, including the bond even below the screening minimum.

- `increase the minimum to 5bn`
- `change maturity to 2053`
- `set coupon to 4%`
- `remove coupon filter`
- `set result count to 50`

The TUI provides the same fields and Apply filters button, plus conversational
filter changes. The CLI exposes them as `--issuer`, `--coupon`, `--maturity`,
`--segment`, `--min-outstanding` (in DKK) and `--limit`.

## Nasdaq reference data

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
python debitor_cli.py reference --provider jyske --file 'Data/udstedelser (1).xlsx'
```

Local files are also supported for RD workbooks and saved DLR HTML using their
respective providers. A failed provider retains its cached rows. An `all` refresh
saves successful providers and returns a non-zero exit status if any provider
failed, so partial refreshes are visible.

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

`ask` supports coupon/year shorthand (`5-56`, `5% 2056`), issuer/ISIN filters,
distribution/comparison questions and top-N rankings. For example:

```bash
python debitor_cli.py ask "top 20 ISINs with highest share of cash loans in the business segment"
python debitor_cli.py ask "give me the distribution of 5% bonds maturing in 2056"
```

The default minimum **total ISIN outstanding is DKK 2,000 million**, inclusive.
This uses issuer-reported `outstanding_dkk` for the whole ISIN, independently of
the selected borrower segment. For every issuer, missing issuer-reported outstanding falls back to the latest
loaded XML private + business bond-denominated loan balance (A+B, excluding C).
This query-time estimate is labelled with its XML date, is used for the minimum
filter, and never overwrites stored issuer reference data. Remaining unknown
amounts are excluded. A reported issuer amount always takes precedence.
Use `--min-outstanding 0` to disable it or supply another DKK amount. The TUI has
a minimum outstanding field in DKK millions; Enter reapplies it to the question.

Business = borrower group B; private = A. Business cash-loan share is business
cash loans' bond-denominated balance divided by **all private + business loan
balances backing the same ISIN**, excluding group C. For DK0009399941 this is
2,576,241,359 / 3,351,413,574 = 76.87% in the 21 September 2026 snapshot.
The selected segment controls the numerator. Use `--share-denominator segment`
only when explicitly wanting the share within that segment instead.
Cash-loan count share is a separate ranking (say "by number of loans"), using
the same denominator scope for counts.
Equal balance shares rank by cash-loan balance descending, then ISIN. Zero
denominators are excluded. The parser is not yet a conversational language-model
agent and does not remember previous questions.
Use explicit filters for reproducible queries. It does not run generated SQL.

## SQL configuration

Keep `DATABASE_URL` outside Git. The terminal also reads existing local
`.streamlit/secrets.toml` files for backwards compatibility. The environment
variable takes priority. No web application is required.

```bash
python debitor_cli.py refresh
python debitor_cli.py sync-reference
python debitor_cli.py status
python debitor_cli.py compare --source sql --coupon 5 --maturity 2056
```

Nasdaq publications and issuer references refresh separately.

The TUI has Fetch Nasdaq, Reload data, Sync cached references and Fetch references
controls. Ctrl+R fetches Nasdaq publications into SQL, Ctrl+L reloads stored data,
and Ctrl+E exports the displayed result. Refresh reports stored, unchanged,
missing and failed feeds; failed feeds retain their previous snapshots.
Successful `reference` imports also update SQL when using the default SQL source.

## Calculations and checks

Terminal comparisons use A/B debtor records, excluding C as the existing app does.
Debt is bond-loan balance plus the bond-denominated cash-loan balance; distributions
are weighted by that debt. Average loan size is total debt divided by loan count,
not an average of bucket averages. Zero denominators display as missing values.

```bash
python -m unittest discover -s tests
```

## Query-first terminal workflow

```bash
source .venv/bin/activate
python debitor_cli.py tui
```

The TUI opens with the business cash-loan ranking. Type a new question and press
Enter; Ctrl+K returns focus to the question box. Follow-ups keep the current
selection. Try `give me 5-56`, `show their distributions`, `only Jyske`, or
`explain 9399941`. Ctrl+R fetches Nasdaq into SQL; Ctrl+E exports the results.

For a single command:

```bash
python debitor_cli.py ask "top 20 highest share of business cash loans"
```

You can use operating-system dictation in the question input if your terminal
supports it, then press Enter. Debitor does not yet have built-in microphone
recording or speech recognition. Queries use the explicit supported parser;
this is not an unrestricted language-model agent.

## Codex / Luna mode

Sign in through the installed Codex CLI, then run:

```bash
python debitor_cli.py tui --llm
# Single question:
python debitor_cli.py ask "give me 5-56" --llm
# Local historical XML instead of SQL:
python debitor_cli.py tui --source xml --llm
```

The default model is `gpt-6-luna`; override with `--llm-model MODEL`.
Debitor invokes `codex exec` with a JSON schema in an isolated temporary working
directory and a read-only sandbox. It uses saved CLI authentication and does not
inherit database credentials or API keys. Only the question, filter context and
selected ISINs are included in the translation prompt. This uses hosted Codex
inference and the applicable usage limits of your login. Codex is optional;
without `--llm`, the existing deterministic parser is used.

Model output is validated before Debitor executes its own analytical functions.
Unsupported questions (including historical comparisons until implemented) ask
for clarification. Codex is instructed to translate only, with no file reads or
tool use; raw analytical data and database credentials are not supplied in the
prompt. Codex failures preserve the previous successful results and show an error.

The TUI uses a black/yellow split workspace: results on the left and the highlighted
bond's facts, loan shares and distribution on the right. Use arrow keys in the
results table to inspect a bond, Ctrl+K to ask, Ctrl+F for filters, Ctrl+D for data
controls, Ctrl+E to export and Ctrl+Q to quit. Wider terminals show more table
columns; the result table scrolls horizontally and the inspector vertically.

Refresh completion reports distinguish ALL SUCCESSFUL, PARTIAL SUCCESS and FAILED.
Nasdaq `unchanged` is successful (already current); `no_publication` and `error`
need attention. Reference reports include each provider plus CSV storage and SQL
sync status. The TUI retains the completion summary and per-source details under
Data & Activity, including when reloading results afterward.

### Compare marked bonds in the TUI

Run `give me 5-56`, then focus the results table. Space marks/unmarks the highlighted
ISIN, Ctrl+A marks all results, and C opens or hides the comparison below the
selection. The Mark all, Clear marks and Compare buttons offer the same actions.
These shortcuts leave typing in the question box unchanged.

Compare Combined/Bond/Cash balances for All/Private/Business borrowers. Each
bond uses its own selected loan-type and borrower-segment balance as denominator;
percentages total 100% across its intervals when the balance is positive.
Comparison bars are vertical and grouped by loan-size interval. Colour and number
identify each bond; the borrower dropdown selects All/Private/Business. The
common percentage axis auto-scales across all selected bonds, and an exact-share
table appears below. The single-bond inspector retains its horizontal bars.
Differing publication dates are flagged. More than five marked
bonds use a compact percentage table. Marks survive queries/refreshes for ISINs
still in the results; filtered-out ISINs are unmarked. The inspector on the right
continues to follow the highlighted row independently.

The comparison view selector switches between Distribution (%) and Average size
(DKK million), retaining marks and loan-type/borrower controls. Average size uses
selected balance divided by selected loan count in each interval; combined
averages are weighted by counts, not averages of private/business averages. The
chart uses a common DKK scale for all bonds and shows an exact table below.
Intervals with zero loans or unavailable counts display —.

Nordea fixed-callable contractual maturity is taken from its official final
terms when available. The EMT catalogue can contain an issuance closing date in
its maturity field. Original catalogue dates are retained in
`catalogue_maturity_date/year`; `maturity_source_url` and `maturity_as_of` identify
the verified contractual maturity used by screening.

The TUI’s prefilled startup ranking runs through the built-in parser even with
`--llm`; it consumes no Codex inference. Codex is used only after you submit a
question. Filter changes, row inspection and comparison controls also run locally.

## XML cashflows in the TUI

Ask `cashflow 954810`, or expand Cashflow at the bottom of the inspector. Cashflows are loaded
only when needed and come exclusively from the published XML (SQL stores those
XML inputs). Principal is the default. Principal %, interest %, and total-payment
% all divide the respective XML amount by the sum of principal in that same XML
schedule; interest is never reconstructed from a reference coupon. Raw XML
amounts remain available in the table in their published units. Percentages show
six decimals. No issuer-outstanding or XML balance estimate is used as denominator.

For DK0009548109, the 12 October 2026 publication has eight payment dates and
scheduled principal of 7,194,746,976; the final 1 October 2028 principal payment
is 97.279162% of that XML total.

Marked-bond comparison includes a Cashflow view with Principal/Interest/Total
and Annual/Payment dates controls. The borrower and loan-type controls are hidden
because cashflow XML is a whole-ISIN schedule. Missing schedules are flagged, not
zero-filled; known schedules without a payment on another bond’s payment date
contribute zero on that date. Cashflow publication dates are displayed and differing
dates flagged. `show their cashflows` opens comparison for the previous selection;
explicit TUI cashflow shortcuts run locally even in LLM mode. These are published
schedules, not forecasts or historical cashflow comparisons. Reload cashflows
rereads the stored XML records without fetching a new publication.

Cashflow comparison defaults to payment dates (quarterly in the XML schedule),
with First 8 dates / First 16 dates / Full schedule range controls. It draws one
continuous timeline instead of wrapping date groups into multiple charts. Scroll
horizontally for wider schedules. Restricting the visible range never changes
the full XML principal denominator. Cashflow now lives beneath all loan details
in the inspector, in an expandable section; there is no separate inspector tab.

Ask `which 5-56 RD or Nykredit bond has the best cashflow` in the TUI or CLI:

```sh
python debitor_cli.py ask 'which 5-56 RD or Nykredit bond has the best cashflow'
```

`Best cashflow` / `earliest repayment` / `shortest WAL` ranks scheduled principal
by shortest weighted average life. Coupon/maturity shorthand, issuer names,
ISINs, `top20`, and maturity ranges such as `2027-2030` are supported locally,
including in LLM mode. The outstanding minimum still applies. The full remaining
XML principal schedule, including the final payment, supplies the weights;
interest is excluded. WAL uses ACT/365.25 and a common comparison date: the latest
cashflow publication among matching usable schedules. Payments on or before
that date are excluded and remaining principal is renormalised to 100%.
The table reports WAL in years, the gap from the fastest bond in months,
publication dates and the principal percentage paid before the final principal
payment. Missing/invalid/exhausted schedules are excluded and counted.
This measures scheduled repayment timing, not extraordinary prepayments or
spread risk. Existing payment tables retain their values. The comparison shows
WAL and flags profiles that cross, where the faster payer changes over time.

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

## CK93 prepayments

Ask `show prepayments for 5-56 bonds`, or select bonds and ask `show their prepayments`.
Questions can explicitly change filters, e.g. `show prepayments for 5-56 bonds
with no minimum outstanding across all segments`. "No min total outstanding"
or "outstanding > 0" sets the minimum control to 0 (disabled). "Across all
segments" or "both business and private" selects all borrowers. These explicit
changes replace previous control values; the visible controls and executed query
stay in sync. CK93 itself is whole-bond data and cannot be split by borrower segment.
These questions run locally even in LLM mode. The selection table flags positive
announced redemptions before maturity; maturity redemptions are labelled separately.
Expand **Prepayments · CK93** in the inspector, or select **Prepayments** in the
marked-bond comparison. Choose a payment date to inspect weekly revisions. New
dates (January, April, July, October) appear as they enter the publications.

Amounts are displayed in millions of the reference currency. Percentages divide
the CK93 amount by the latest available whole-bond outstanding, with source/date
shown. Historical percentages also use that current denominator, not historical
outstanding. Unknown currency or missing outstanding leaves percentages blank;
foreign-currency amounts are not converted to DKK. Missing CK93 entries are
labelled **Not listed**, not zero, and do not reuse a previous week's positive
amount. These are announcements for future payments, not completed repayments.

**Fetch Nasdaq** backfills CK93 publications over the last 95 days for all issuers
and preserves stored history. Same-day CK93 corrections replace that day's
snapshot transactionally; weekly snapshots remain distinct and are never added.
The comparison shows the last 12 relevant publications and the inspector the last
6. History for past payment dates is retained, alongside newer upcoming dates.
**Reload prepayments** rereads stored CK93 and current reference outstanding;
**Fetch references** updates the outstanding inputs. No weekly scheduler is installed.

CK93 rankings are also supported locally in the TUI and CLI:

- `show top 20 bonds with highest prepayment % for 01/01/27`
- `show top 20 bonds with biggest weekly jump in prepayment rate for 01/01/27`
- `show bonds with biggest weekly percentages jump in prepayment rate`

Dates are day-first, and ISO dates such as `2027-01-01` are accepted. Payment dates
are parsed separately from coupon/maturity filters; `5-56` can additionally restrict
the ranking. Without a date, the weekly ranking uses the next CK93 payment date.
The largest-jump ranking measures **percentage-point increases**, using the same
latest outstanding denominator for both observations. It compares the latest
publication within each of two consecutive calendar weeks, excluding missing
amounts, missing weeks and non-positive changes. A reported zero baseline is valid;
an absent entry is not treated as zero. Both publication dates are shown. Highest-
rate rankings include positive reported amounts only. The outstanding minimum still
applies and can be cleared explicitly. Reference bonds need no debtor-distribution
rows to qualify. Same-day corrections retain the existing CK93 snapshot rules.

The neighbouring `../bonds/data/bonds.duckdb` is an authorised secondary reference.
It must only be opened with `duckdb.connect(path, read_only=True)`. Its tables and
files must not be modified. CK93 amounts in Debitor continue to come from the
issuer XML; secondary reference fields need their units checked before use.
