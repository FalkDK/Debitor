"""Terminal entry point: python debitor_cli.py --help."""
import argparse
from pathlib import Path
from debitor.paths import DATA_DIR
import re
import requests

import pandas as pd
from rich.console import Console
from rich.table import Table

from debitor.analysis.bond_analysis import comparison, distribution, load_local_debtors, select_bonds

console = Console()


def parser():
    result = argparse.ArgumentParser(description="Compare Danish mortgage bond debtor distributions.")
    result.add_argument("command", choices=["list", "compare", "distribution", "rank", "ask", "tui", "refresh", "reference", "sync-reference", "status"])
    result.add_argument("question", nargs="?", help='For ask: "compare 5-56 bonds"')
    result.add_argument('--llm', action='store_true', help='Translate questions with your signed-in Codex CLI')
    result.add_argument('--llm-model', default='gpt-6-luna', help='Codex model for --llm (default gpt-6-luna)')
    result.add_argument("--source", choices=["xml", "sql"], default="sql", help="SQL uses stored Nasdaq publications and SQL reference mappings; xml uses historical local files")
    result.add_argument("--data-dir", default=str(DATA_DIR))
    result.add_argument("--reference", default=str(DATA_DIR / "bond_reference.csv"), help="Debitor bond reference CSV: isin,coupon_pct,maturity_date")
    result.add_argument("--url", action="append", help="For reference: Nasdaq admission announcement URL (repeatable)")
    result.add_argument("--provider", choices=["nasdaq", "nykredit", "dlr", "rd", "jyske", "nordea", "all"], default="all", help="Reference data provider")
    result.add_argument("--file", help="Import a downloaded issuer file (use with --provider dlr, rd or jyske)")
    result.add_argument("--coupon", type=float, help="Coupon in percentage points, e.g. 5")
    result.add_argument("--maturity", type=int, help="Maturity year, e.g. 2056")
    result.add_argument("--issuer", action="append", default=[])
    result.add_argument("--isin", action="append", default=[])
    result.add_argument("--csv", help="Export the displayed result")
    result.add_argument("--limit", type=int, default=20, help="Number of ranked bonds")
    result.add_argument("--rank-by", choices=["cash-loan-share", "cash-loan-count-share", "private-share", "average-loan-size", "debt"], default="cash-loan-share")
    result.add_argument("--ascending", action="store_true", help="Lowest values first")
    result.add_argument("--segment", choices=["all", "private", "business"], default="all", help="Borrower segment supplying the cash-loan numerator")
    result.add_argument("--share-denominator", choices=["all", "segment"], default="all", help="Cash-loan share denominator: all A+B loans (default), or selected segment only")
    result.add_argument("--min-outstanding", type=float, default=2_000_000_000, help="Minimum issuer-reported total ISIN outstanding in DKK (default 2000m); 0 disables the filter")
    return result


def parse_question(question):
    """Small, explicit query grammar; never execute generated SQL."""
    text = question.lower().strip()
    if not text:
        raise ValueError("Enter a question, e.g. compare 5-56 bonds.")
    from debitor.queries.query_filters import explicit_filters
    overrides=explicit_filters(text)
    pair = re.search(r"\b(\d+(?:[.,]\d+)?)\s*[-/]\s*(\d{2}|20\d{2})\b", text)
    coupon = re.search(r"\b(\d+(?:[.,]\d+)?)\s*%", text)
    year = re.search(r"\b20\d{2}\b", text)
    isins = re.findall(r"\bDK[A-Z0-9]{10}\b", question.upper())
    issuers = [name for name in ["jyske", "nordea", "nykredit", "dlr", "rd"] if re.search(r"\b" + name + r"\b", text)]
    if "realkredit danmark" in text:
        issuers.append("Realkredit Danmark")
    issuers = ["Realkredit Danmark" if name == "rd" else name for name in issuers]
    top = re.search(r"\btop\s*(\d+)\b", text)
    ranking = bool(top or re.search(r"\b(rank|highest|lowest|largest|smallest)\b", text))
    metric = None
    if ranking:
        if re.search(r"cash[ -]?loans?", text):
            metric = "cash-loan-count-share" if re.search(r"\b(count|number)\b", text) else "cash-loan-share"
        elif "private" in text:
            metric = "private-share"
        elif "average" in text and "loan" in text:
            metric = "average-loan-size"
        elif "debt" in text or "outstanding" in text:
            metric = "debt"
        else:
            raise ValueError("Supported rankings: cash-loan share, cash-loan count share, private share, average loan size, or outstanding debt.")
    if not (pair or coupon or year or isins or issuers or metric or overrides):
        raise ValueError("Supported questions specify coupon/maturity (5-56 or 5% 2056), issuer, or ISIN. Use explicit commands for other queries.")
    # Do not silently pretend to answer ranking or other analytical questions.
    if re.search(r"\b(below|cashflow|prepayment)\b", text) or ("above" in text and 'min_outstanding' not in overrides):
        raise ValueError("Thresholds, cashflows and prepayments are not supported by this question parser yet.")
    return {
        "coupon": float((pair.group(1) if pair else coupon.group(1)).replace(",", ".")) if pair or coupon else None,
        "maturity": (2000 + int(pair.group(2)) if len(pair.group(2)) == 2 else int(pair.group(2))) if pair else int(year.group()) if year else None,
        "issuers": issuers, "isins": isins,
        "command": "rank" if metric else "distribution" if "distribution" in text else "compare",
        "rank_by": metric or "cash-loan-share", "limit": int(top.group(1)) if top else 20,
        "ascending": bool(re.search(r"\b(lowest|smallest)\b", text)),
        "segment": overrides.get('segment'),
        "min_outstanding": overrides.get('min_outstanding'),
    }


def load_reference_csv(args):
    if args.reference and Path(args.reference).exists():
        ref = pd.read_csv(args.reference, dtype={"isin": str})
        missing = {"isin", "coupon_pct"} - set(ref.columns)
        if not {"maturity_date", "maturity_year"}.intersection(ref.columns):
            missing.add("maturity_date or maturity_year")
        if missing:
            raise ValueError("Reference CSV missing columns: " + ", ".join(sorted(missing)))
        ref['isin'] = ref['isin'].str.strip().str.upper()
        return ref.drop_duplicates('isin', keep='last')
    raise ValueError("No Debitor reference CSV. Run reference to import the Nasdaq starter announcements, or supply --reference PATH. Direct ISIN/issuer searches work without it.")


def load_reference(args):
    if args.source == "sql":
        from debitor.data.data_loader_sql import get_engine
        from debitor.data.reference_store import load_reference as load_sql_reference
        return load_sql_reference(get_engine())
    return load_reference_csv(args)


def sync_reference(args):
    from debitor.data.data_loader_sql import get_engine
    from debitor.data.reference_store import save_reference
    return save_reference(load_reference_csv(args), get_engine())


def load_debtors(args):
    if args.source == "xml":
        return load_local_debtors(args.data_dir)
    from debitor.data.data_loader_sql import get_recent_debtor_data
    debtors = get_recent_debtor_data()
    if debtors.empty:
        raise ValueError("No SQL debtor records. Run refresh or use --source xml for historical files.")
    return debtors


def load_cashflows(args):
    if args.source=='xml':
        from debitor.analysis.bond_analysis import load_local_cashflows
        return load_local_cashflows(args.data_dir)
    from debitor.data.data_loader_sql import get_recent_cashflow_data
    return get_recent_cashflow_data()


def load_prepayments(args):
    if args.source=='xml':
        from debitor.analysis.bond_analysis import load_local_prepayments
        return load_local_prepayments(args.data_dir)
    from debitor.data.data_loader_sql import get_prepayment_history
    return get_prepayment_history()


def refresh_reference_cache(args, progress=None):
    frames, results = [], []
    if args.file and args.provider not in ["dlr", "rd", "jyske"]:
        raise ValueError("--file requires --provider dlr, rd or jyske.")
    providers = ["nasdaq", "nykredit", "dlr", "rd", "nordea", "jyske"] if args.provider == "all" else [args.provider]
    for provider in providers:
        if progress:
            progress(f"Fetching {provider} references...")
        try:
            if provider == "nasdaq":
                from debitor.providers.nasdaq_reference import fetch_reference
                frame = fetch_reference(args.url)
            elif provider == "nykredit":
                from debitor.providers.nykredit_reference import fetch_reference
                frame = fetch_reference(progress=progress)
            elif provider == "nordea":
                from debitor.providers.nordea_reference import fetch_reference
                frame = fetch_reference()
            else:
                from debitor.providers.issuer_reference import fetch_reference
                frame = fetch_reference(provider, args.file)
            if frame.empty or 'isin' not in frame or frame['isin'].isna().any():
                raise ValueError('No valid bond reference records returned.')
            frame['isin'] = frame['isin'].str.strip().str.upper()
            frame = frame.drop_duplicates('isin', keep='last')
            frames.append(frame)
            gaps=frame.attrs.get('maturity_errors',[])
            detail = 'Downloaded'
            if gaps:
                conflicts = sum(gap['error'] == 'CouponYearMismatch' for gap in gaps)
                detail = f'{len(gaps)} maturity dates unresolved'
                if conflicts:
                    detail += f' ({conflicts} final coupon years differ from maturity years)'
            results.append(dict(provider=provider,status='partial' if gaps else 'success',records=len(frame),
                                detail=detail))
            message = f"{provider}: imported {len(frame)} bonds"
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
                detail = f'Provider returned HTTP {exc.response.status_code}'
            if isinstance(exc, requests.exceptions.Timeout):
                detail = 'Provider download timed out; retry the refresh. Cached rows retained.'
            results.append(dict(provider=provider,status="error",records=0,detail=detail))
            message = f"{provider}: failed ({detail}); cached rows retained."
        if progress:
            progress(message)
    if not frames:
        return pd.DataFrame(results)
    frame = pd.concat(frames, ignore_index=True).drop_duplicates("isin", keep="last")
    destination = Path(args.reference)
    try:
        if destination.exists():
            frame = pd.concat([pd.read_csv(destination), frame], ignore_index=True)
        frame['isin'] = frame['isin'].str.strip().str.upper()
        frame = frame.drop_duplicates('isin', keep='last')
        destination.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        import os
        handle, temporary = tempfile.mkstemp(prefix='.debitor-reference-',suffix='.csv',dir=destination.parent)
        os.close(handle)
        try:
            frame.to_csv(temporary,index=False)
            os.replace(temporary,destination)
        finally:
            Path(temporary).unlink(missing_ok=True)
        results.append(dict(provider='CSV cache',status='stored',records=len(frame),detail=''))
    except Exception as exc:
        results.append(dict(provider='CSV cache',status='error',records=0,detail=type(exc).__name__))
        return pd.DataFrame(results)
    if args.source == "sql":
        try:
            count = sync_reference(args)
            results.append(dict(provider='SQL sync',status='stored',records=count,detail=''))
        except Exception as exc:
            results.append(dict(provider='SQL sync',status='error',records=0,detail=type(exc).__name__))
    return pd.DataFrame(results)


def query(args, debtors, describe=True, allow_empty=False):
    filters = dict(coupon=args.coupon, maturity=args.maturity, issuers=args.issuer, isins=args.isin, segment=args.segment)
    command = args.command
    rank_by, limit, ascending = args.rank_by, args.limit, args.ascending
    min_outstanding = args.min_outstanding
    if command == "ask":
        parsed = parse_question(args.question or "")
        command = parsed.pop("command")
        rank_by, limit, ascending = parsed.pop("rank_by"), parsed.pop("limit"), parsed.pop("ascending")
        stated_minimum = parsed.pop('min_outstanding')
        if stated_minimum is not None:
            min_outstanding = stated_minimum
        if parsed.get("segment") is None:
            parsed.pop("segment", None)
        filters.update(parsed)
        if describe:
            console.print(f"Resolved query: {filters}", markup=False)
    try:
        ref = load_reference(args)
    except ValueError:
        if filters["coupon"] is not None or filters["maturity"] is not None or args.source == "sql":
            raise
        ref = None
    if ref is not None:
        from debitor.data.reference_store import with_outstanding_fallback
        ref = with_outstanding_fallback(ref,debtors)
    selected = select_bonds(debtors, ref, **filters)
    if min_outstanding < 0 or not pd.notna(min_outstanding) or min_outstanding == float('inf'):
        raise ValueError("Minimum outstanding must be a finite non-negative DKK amount.")
    if min_outstanding > 0:
        if ref is None or 'outstanding_dkk' not in ref:
            raise ValueError("Outstanding filter needs issuer-reported outstanding_dkk reference data; use --min-outstanding 0 to disable it.")
        amounts = pd.to_numeric(ref['outstanding_dkk'], errors='coerce')
        selected = selected[selected['isin'].isin(ref.loc[amounts >= min_outstanding, 'isin'])]
        if describe:
            console.print(f"Minimum total ISIN outstanding: DKK {min_outstanding:,.0f}. Missing issuer amounts use the XML A+B balance when issuer outstanding is missing; remaining unknown amounts are excluded. The segment does not change this threshold.")
    if selected.empty and allow_empty:
        return selected[['company', 'isin', 'published_date']].copy()
    if selected.empty:
        raise ValueError("No matching bonds in these debtor snapshots. Check publication dates and refresh the data.")
    if command == "distribution":
        frame = distribution(selected)
    elif command == "list":
        frame = selected[["company", "isin", "published_date"]].drop_duplicates().sort_values(["company", "isin"])
    else:
        frame = comparison(selected)
    if 'cash_loan_pct' in frame:
        whole = comparison(debtors)[['company', 'isin', 'published_date', 'debt_dkk', 'loan_count']].rename(
            columns={'debt_dkk':'total_loan_balance_dkk', 'loan_count':'total_loan_count'})
        frame = frame.merge(whole, on=['company', 'isin', 'published_date'], how='left', validate='many_to_one')
        if args.share_denominator == 'all':
            frame['cash_loan_pct'] = 100 * frame.cash_loan_balance_dkk / frame.total_loan_balance_dkk.replace(0, float('nan'))
            frame['cash_loan_count_pct'] = 100 * frame.cash_loan_count / frame.total_loan_count.replace(0, float('nan'))
    if command == "rank":
        if limit < 1 or limit > 10000:
            raise ValueError("Ranking limit must be between 1 and 10000.")
        metric = {"cash-loan-share":"cash_loan_pct", "cash-loan-count-share":"cash_loan_count_pct", "private-share":"private_pct", "average-loan-size":"average_loan_dkk", "debt":"debt_dkk"}[rank_by]
        tie = "cash_loan_balance_dkk" if metric == "cash_loan_pct" else "loan_count" if metric == "cash_loan_count_pct" else "debt_dkk"
        sort_columns = list(dict.fromkeys([metric, tie, "isin", "company"]))
        frame = frame.dropna(subset=[metric]).sort_values(sort_columns, ascending=[ascending if name == metric else False if name == tie else True for name in sort_columns]).head(limit).copy()
        frame.insert(0, "rank", range(1, len(frame) + 1))
    if ref is not None:
        from debitor.data.reference_store import attach_reference
        frame = attach_reference(frame, ref)
    frame["segment"] = filters["segment"]
    frame['share_denominator'] = args.share_denominator
    if command == "rank":
        frame.attrs['ranking_metric'] = metric
        if describe:
            denominator = 'all private + business loan balances' if args.share_denominator == 'all' else 'selected segment loan balance'
            console.print(f"Ranking by {rank_by}; numerator segment: {filters['segment']}; cash balance denominator: {denominator}.", markup=False)
    return frame


def show(frame):
    from debitor.ui.terminal_views import terminal_table
    frame = terminal_table(frame)
    table = Table(show_lines=False)
    for column in frame.columns:
        table.add_column(column, min_width=12 if column == "ISIN" else None,
                         no_wrap=column == "ISIN")
    for row in frame.itertuples(index=False, name=None):
        table.add_row(*["—" if pd.isna(value) else f"{value:,.2f}" if isinstance(value, float) else str(value) for value in row])
    console.print(table)


def tui(args, debtors):
    from debitor.ui.debitor_tui import create_app
    create_app(args, debtors).run()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "sync-reference":
            console.print(f"Stored {sync_reference(args)} issuer references in debitor_bond_reference (SQL).")
            return 0
        if args.command == "reference":
            from debitor.data.refresh_reports import refresh_summary, SUCCESS
            report = refresh_reference_cache(args, lambda message: console.print(message, markup=False))
            show(report)
            console.print(refresh_summary(report,'References'),markup=False)
            return 0 if not report.empty and report.status.isin(SUCCESS).all() else 1
        if args.command == "refresh":
            from debitor.data.data_loader_sql import fetch_and_process_xml
            report = fetch_and_process_xml(lambda message: console.print(message, markup=False))
            show(report)
            failed = report.status.isin(["error", "no_publication"]).any()
            from debitor.data.refresh_reports import refresh_summary
            console.print(refresh_summary(report,'Nasdaq'),markup=False)
            return 1 if failed else 0
        debtors = load_debtors(args)
        if args.command == "status":
            from debitor.data.reference_store import mapping_summary,with_outstanding_fallback
            from debitor.data.maturity_reference import maturity_coverage
            reference=with_outstanding_fallback(load_reference(args),debtors)
            summary, missing = mapping_summary(debtors, reference)
            show(summary)
            console.print('Maturity coverage across the reference universe:')
            show(maturity_coverage(reference))
            if not missing.empty:
                console.print(f"{len(missing)} debtor ISINs lack reference mappings; ISIN queries still retain them.")
                if args.csv:
                    missing.to_csv(args.csv, index=False)
            return 0
        dates = debtors[["company", "published_date"]].drop_duplicates()
        console.print("Debtor snapshot dates (historical data may differ from today's bond universe):")
        show(dates)
        if args.command == "tui":
            tui(args, debtors)
        else:
            from debitor.queries.cashflow_queries import is_timing_question
            from debitor.queries.prepayment_queries import is_prepayment_question
            if args.command=='ask' and (is_timing_question(args.question or '') or is_prepayment_question(args.question or '')):
                from debitor.queries.conversation import run_question
                frame,_,description=run_question(args.question or '',debtors,args)
                console.print(description,markup=False)
            elif args.llm and args.command == 'ask':
                from debitor.queries.codex_queries import run_codex_question
                frame, _, description = run_codex_question(args.question or '', debtors, args)
                console.print(description, markup=False)
            else:
                frame = query(args, debtors)
            show(frame)
            if args.csv:
                frame.to_csv(args.csv, index=False)
        return 0
    except (ValueError, FileNotFoundError) as exc:
        console.print(str(exc), style="red", markup=False)
        return 1
    except Exception as exc:
        # Driver errors can contain connection strings; do not echo credentials.
        console.print(f"{type(exc).__name__}: operation failed. Check database configuration, tables and installed dependencies.", style="red")
        return 1
