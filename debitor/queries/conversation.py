"""Explicit question and follow-up handling over the shared screener engine."""
import argparse
import re

from debitor.cli import load_reference, parse_question, query


def describe_request(request, count):
    scope = 'all private + business loan balances' if request.share_denominator == 'all' else 'selected segment loan balances'
    return (f"{count} ISINs · minimum total outstanding DKK {request.min_outstanding / 1_000_000:,.0f}m · "
            f"coupon: {request.coupon if request.coupon is not None else 'any'} · maturity: {request.maturity or 'any'} · "
            f"issuers: {', '.join(request.issuer) or 'all'} · cash-loan numerator: {request.segment} · denominator: {scope}.")


def apply_filters(changes, debtors, defaults, previous):
    if not previous:
        raise ValueError('Select some bonds first, then change their filters.')
    request = argparse.Namespace(**previous['request'])
    request.source, request.reference = defaults.source, defaults.reference
    allowed = {'coupon','maturity','issuer','segment','min_outstanding','limit','isin'}
    if set(changes) - allowed:
        raise ValueError('Unsupported filter change.')
    if 'maturity' in changes and changes['maturity']!=getattr(request,'maturity',None):
        request.maturity_from=request.maturity_to=request.maturity_month=None
    for key, value in changes.items():
        setattr(request, key, value)
    if getattr(request,'prepayment_rank',None):
        from debitor.queries.prepayment_queries import execute_prepayment_ranking
        request.segment='all'
        return execute_prepayment_ranking(request,debtors)
    if getattr(request,'cashflow_rank',False):
        from debitor.queries.cashflow_queries import rank_timing
        return rank_timing(request,debtors)
    if getattr(request,'prepayment_view',False):
        request.segment='all'
    frame = query(request, debtors, describe=False, allow_empty=True)
    if getattr(request,'prepayment_view',False):
        from debitor.queries.prepayment_queries import with_prepayment_summary
        frame=with_prepayment_summary(frame,debtors,request)
    selected = frame['isin'].drop_duplicates().tolist()
    return frame, dict(request=vars(request).copy(), selected_isins=selected), describe_request(request, len(selected))


def parse_filter_change(text):
    lower = text.lower().strip()
    if not re.match(r'^(change|set|increase|decrease|raise|lower|remove|clear)\b', lower):
        return None
    if lower in ['clear filters','remove all filters']:
        return dict(coupon=None, maturity=None, issuer=[], segment='all', min_outstanding=0, isin=[])
    from debitor.queries.query_filters import explicit_filters
    explicit=explicit_filters(lower)
    if 'min_outstanding' in explicit:
        return explicit
    if re.search(r'(minimum|outstanding)', lower):
        if lower.startswith(('remove','clear')):
            return {'min_outstanding':0}
        match = re.search(r'(\d+(?:[.,]\d+)?)\s*(billion|million|bn|m)\b', lower)
        if match:
            return {'min_outstanding':float(match.group(1).replace(',','.')) * (1e9 if match.group(2) in ['bn','billion'] else 1e6)}
        raise ValueError('Specify the minimum with a unit, for example: increase the minimum to 5bn.')
    if 'coupon' in lower:
        if lower.startswith(('remove','clear')):
            return {'coupon':None}
        match = re.search(r'(\d+(?:[.,]\d+)?)\s*%?', lower)
        if match:
            return {'coupon':float(match.group(1).replace(',','.'))}
    if 'maturity' in lower:
        if lower.startswith(('remove','clear')):
            return {'maturity':None}
        match = re.search(r'\b(20\d{2})\b', lower)
        if match:
            return {'maturity':int(match.group(1))}
    if 'issuer' in lower and lower.startswith(('remove','clear')):
        return {'issuer':[]}
    if 'segment' in lower:
        for value in ['business','private','all']:
            if value in lower:
                return {'segment':value}
    if re.search(r'(result|limit|top)', lower):
        match = re.search(r'\b(\d+)\b', lower)
        if match:
            return {'limit':int(match.group(1))}
    raise ValueError('Specify coupon, maturity, minimum outstanding, segment or result count to change.')


def run_question(text, debtors, defaults, previous=None):
    from debitor.queries.query_filters import explicit_filters
    from debitor.queries.prepayment_queries import is_prepayment_question,run_prepayment_question
    if is_prepayment_question(text):
        return run_prepayment_question(text,debtors,defaults,previous)
    from debitor.queries.cashflow_queries import is_timing_question,run_timing_question
    if is_timing_question(text):
        return run_timing_question(text,debtors,defaults,previous)
    lower = text.lower().strip()
    changes = parse_filter_change(text)
    if changes is not None:
        changes.update(explicit_filters(text))
        return apply_filters(changes, debtors, defaults, previous)
    follow_up = bool(re.search(r"\b(those|their|them|these)\b", lower) or re.match(r"^(only|just)\b", lower))
    if follow_up and not previous:
        raise ValueError("Select some bonds first, for example: give me 5-56.")
    request = argparse.Namespace(**vars(defaults))
    if follow_up:
        request = argparse.Namespace(**previous['request'])
        request.source = defaults.source
        request.reference = defaults.reference
        request.min_outstanding = defaults.min_outstanding
        request.isin = previous['selected_isins']
    explicit = re.findall(r"\bDK[A-Z0-9]{10}\b", text.upper())
    short_codes = re.findall(r"\b\d{6,7}\b", text)
    if short_codes:
        reference = load_reference(defaults)
        universe = set(reference['isin']) | set(debtors['isin'])
        for code in short_codes:
            matches = sorted(isin for isin in universe if code in isin)
            if len(matches) != 1:
                raise ValueError(f"Code {code} matches {len(matches)} ISINs. Please use a full ISIN.")
            explicit.append(matches[0])
        text += ' ' + ' '.join(explicit)
    detail = bool(re.match(r"^(explain|what is|tell me about|specify)\b", lower))
    if follow_up and 'distribution' in lower and not re.search(r"\d\s*%|\d-\d", lower):
        request.command = 'distribution'
        request.segment = 'business' if re.search(r'\b(business|commercial)\b', lower) else 'all'
    else:
        parsed = parse_question(text)
        command = parsed.pop('command')
        if not follow_up or command != 'compare':
            request.command = command
        names = {'issuers':'issuer', 'isins':'isin'}
        for key, value in parsed.items():
            if value is None or value == []:
                continue
            if key == 'limit' and not re.search(r'\btop\s*\d+\b', lower):
                continue
            if follow_up and key in ['limit', 'rank_by', 'ascending'] and command != 'rank':
                continue
            setattr(request, names.get(key, key), value)
    for key,value in explicit_filters(text).items():
        setattr(request,key,value)
    if detail:
        if not explicit:
            raise ValueError("Specify the bond to explain using its ISIN or short code.")
        request.command, request.segment, request.min_outstanding = 'compare', 'all', 0
        request.isin = explicit
    request.prepayment_view=False
    frame = query(request, debtors, describe=False)
    if detail:
        business = argparse.Namespace(**vars(request))
        business.segment = 'business'
        try:
            business_frame = query(business, debtors, describe=False)
            frame = frame.merge(business_frame[['company', 'isin', 'published_date', 'cash_loan_pct']].rename(
                columns={'cash_loan_pct':'business_cash_loan_pct'}), on=['company','isin','published_date'], how='left', validate='one_to_one')
        except ValueError:
            frame['business_cash_loan_pct'] = 0.0
    selected = frame['isin'].drop_duplicates().tolist()
    state = dict(request=vars(request).copy(), selected_isins=selected)
    description = describe_request(request, len(selected))
    if detail:
        description += ' Detail lookup includes the bond even if it falls below the screening minimum.'
    return frame, state, description
