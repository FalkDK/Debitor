# Bond analysis

## Screening and ranking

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
Equal balance shares rank by cash-loan balance descending, then ISIN. Zero denominators are excluded.

## Compare marked bonds in the TUI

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
