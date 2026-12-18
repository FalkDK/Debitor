"""Explicit CK93 questions use local selection and published amounts."""
import argparse
import re


PATTERN=r'\b(?:ck\s*93|prepayments?|prepaid|prepay(?:ed)?|early redemptions?)\b'


def is_prepayment_question(text):
    return bool(re.search(PATTERN,text,re.I))


def parse_payment_date(text):
    """Payment dates are day-first; strip them before coupon/maturity parsing."""
    import pandas as pd
    pattern=r'\b(?:20\d{2}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-](?:20\d{2}|\d{2})|\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20\d{2})\b'
    matches=list(re.finditer(pattern,text,re.I))
    if len(matches)>1:
        raise ValueError('Choose one CK93 payment date per ranking.')
    if not matches:
        return None,text
    match=matches[0]
    value=match.group()
    try:
        date=pd.to_datetime(value,dayfirst=not bool(re.match(r'^20\d{2}-',value)),errors='raise')
    except (ValueError,TypeError):
        raise ValueError('Use a valid payment date, e.g. 01/01/27 or 2027-01-01.') from None
    return date.date().isoformat(),text[:match.start()]+' '+text[match.end():]


def is_prepayment_ranking(text):
    return is_prepayment_question(text) and bool(re.search(r'\btop\s*\d+|\b(?:highest|largest|biggest|rank|jump|increase)\b',text,re.I))


def run_prepayment_ranking(text,debtors,defaults,previous=None):
    from debitor.cli import parse_question
    from debitor.queries.query_filters import explicit_filters
    payment,clean=parse_payment_date(text)
    if re.search(r'\b(?:drop|decline|decrease|relative)\b',clean,re.I):
        raise ValueError('Supported CK93 rankings are highest rate or largest positive weekly increase in percentage points.')
    weekly=bool(re.search(r'\b(?:weekly|weeklly|week.on.week|week.to.week|jump|increase)\b',clean,re.I))
    follow=bool(re.search(r'\b(?:those|their|them|these)\b',clean,re.I))
    if follow and not previous:
        raise ValueError('Select bonds first, or ask for the highest prepayment % for a payment date.')
    request=argparse.Namespace(**(previous['request'] if follow else vars(defaults)))
    request.source,request.reference=defaults.source,defaults.reference
    if not follow:
        request.coupon=request.maturity=None
        request.issuer=[];request.isin=[]
    else:
        request.isin=list(previous['selected_isins'])
    request.command='compare';request.segment='all';request.cashflow_rank=False
    request.prepayment_rank='weekly' if weekly else 'percentage'
    request.prepayment_view=True
    request.prepayment_payment=payment or (getattr(request,'prepayment_payment',None) if follow else None)
    top=re.search(r'\btop\s*(\d+)\b',clean,re.I)
    if top:
        request.limit=int(top.group(1))
    overrides=explicit_filters(clean)
    if overrides.get('segment') in ['business','private']:
        raise ValueError('CK93 rankings use whole bonds, not private/business splits. Ask for all segments.')
    if 'min_outstanding' in overrides:
        request.min_outstanding=overrides['min_outstanding']
    # Remove ranking language before using the existing coupon/issuer/ISIN grammar.
    clean=re.sub(r'\btop\s*\d+|\b(?:highest|largest|biggest|rank|jump|increase)\b',' ',clean,flags=re.I)
    clean=re.sub(PATTERN,'bonds',clean,flags=re.I)
    parsed=parse_question('compare across all segments '+clean)
    for source,target in [('coupon','coupon'),('maturity','maturity'),('issuers','issuer'),('isins','isin')]:
        if parsed[source] is not None and parsed[source]!=[]:
            setattr(request,target,parsed[source])
    return execute_prepayment_ranking(request,debtors)


def execute_prepayment_ranking(request,debtors):
    import pandas as pd
    from debitor.cli import load_reference,load_prepayments
    from debitor.data.reference_store import with_outstanding_fallback
    from debitor.analysis.bond_analysis import select_bonds,ISSUERS
    from debitor.analysis.prepayment_analysis import rank_prepayments
    reference=with_outstanding_fallback(load_reference(request),debtors)
    candidates=reference.copy()
    candidates['company']=candidates.issuer.replace(ISSUERS)
    candidates=select_bonds(candidates,reference,coupon=request.coupon,maturity=request.maturity,issuers=request.issuer,isins=request.isin)
    minimum=request.min_outstanding
    if pd.isna(minimum) or minimum<0 or minimum==float('inf'):
        raise ValueError('Minimum outstanding must be finite and non-negative.')
    if minimum>0:
        candidates=candidates[pd.to_numeric(candidates.outstanding_dkk,errors='coerce')>=minimum]
    ranked=rank_prepayments(load_prepayments(request),reference,candidates['isin'].unique(),
                           payment=request.prepayment_payment,weekly=request.prepayment_rank=='weekly',limit=request.limit)
    if ranked.empty:
        raise ValueError('No qualifying CK93 amounts/jumps. Weekly rankings require reported amounts in consecutive calendar weeks; missing is not zero. Check payment date and outstanding filters.')
    request.prepayment_payment=ranked.attrs['payment']
    metadata=candidates.drop(columns=['company'],errors='ignore')
    frame=ranked.rename(columns={'amount_m':'ck93_amount_m','prepayment_pct':'ck93_pct','published_date':'ck93_published',
        'jump_pp':'ck93_jump_pp','previous_pct':'ck93_previous_pct','previous_published':'ck93_previous_published','status':'ck93_status'})
    fields=[column for column in metadata if column not in frame or column=='isin']
    frame=frame.merge(metadata[fields],on='isin',how='left',validate='many_to_one')
    frame['published_date']=frame['isin'].map(debtors.groupby('isin').published_date.max())
    frame['segment']='all';frame['share_denominator']='all'
    frame.attrs.update(prepayment_view=True,prepayment_ranking=request.prepayment_rank)
    description=f'CK93 payment {request.prepayment_payment} · '+('largest weekly increase in percentage points' if request.prepayment_rank=='weekly' else 'highest announced prepayment %')
    description+=' · latest available outstanding denominator'+(' for both weeks' if request.prepayment_rank=='weekly' else '')+' · missing records excluded.'
    description+=f' Minimum outstanding: DKK {request.min_outstanding/1e6:,.0f}m.'
    description+=' Current CK93 publications: '+', '.join(sorted(frame.ck93_published.unique()))+'.'
    if request.prepayment_rank=='weekly':
        description+=' Previous-week publications: '+', '.join(sorted(frame.ck93_previous_published.unique()))+'.'
    frame.attrs['prepayment_description']=description
    state=dict(request=vars(request).copy(),selected_isins=frame['isin'].tolist())
    return frame,state,description


def run_prepayment_question(text,debtors,defaults,previous=None):
    if is_prepayment_ranking(text):
        return run_prepayment_ranking(text,debtors,defaults,previous)
    payment,text=parse_payment_date(text)
    from debitor.queries.conversation import run_question
    from debitor.cli import query
    from debitor.queries.query_filters import explicit_filters
    overrides=explicit_filters(text)
    if overrides.get('segment') in ['business','private']:
        raise ValueError('CK93 contains whole-bond announcements, not private/business amounts. Ask for all segments; debtor-distribution queries support those segment filters.')
    defaults=argparse.Namespace(**vars(defaults))
    defaults.segment='all'  # CK93 announcements contain no borrower-segment split.
    if 'min_outstanding' in overrides:
        defaults.min_outstanding=overrides['min_outstanding']
    clean=re.sub(PATTERN,'bonds',text,flags=re.I)
    if payment:
        clean+=' across all segments'
    follow=bool(re.search(r'\b(those|their|them|these)\b',text,re.I))
    if follow and not re.search(r'\b\d|\bDK[A-Z0-9]{10}\b',text,re.I):
        if not previous:
            raise ValueError('Select bonds first, e.g. give me 5-56, then show their prepayments.')
        request=argparse.Namespace(**previous['request'])
        request.command='compare'
        request.isin=list(previous['selected_isins'])
        request.cashflow_rank=False
        request.segment='all'
        if 'min_outstanding' in overrides:
            request.min_outstanding=overrides['min_outstanding']
        frame=query(request,debtors,describe=False,allow_empty=True)
        state=dict(request=vars(request).copy(),selected_isins=frame['isin'].drop_duplicates().tolist())
    else:
        frame,state,_=run_question(clean,debtors,defaults,previous)
    request=argparse.Namespace(**state['request'])
    request.cashflow_rank=False
    request.prepayment_rank=None
    request.prepayment_payment=payment or (getattr(request,'prepayment_payment',None) if follow else None)
    request.segment='all'
    request.prepayment_view=True
    state['request']=vars(request).copy()
    frame=with_prepayment_summary(frame,debtors,request)
    description='CK93 announcements for upcoming payment dates. % uses latest available outstanding; weekly snapshots are never summed.'
    return frame,state,description


def with_prepayment_summary(frame,debtors,defaults):
    from debitor.cli import load_prepayments,load_reference
    from debitor.data.reference_store import with_outstanding_fallback
    from debitor.analysis.prepayment_analysis import prepayment_view,latest_prepayments
    reference=with_outstanding_fallback(load_reference(defaults),debtors)
    view=latest_prepayments(prepayment_view(load_prepayments(defaults),reference,frame['isin'].unique()))
    payment=getattr(defaults,'prepayment_payment',None)
    if payment:
        view=view[view.payment==payment]
    values=[]
    for isin in frame['isin']:
        rows=view[view['isin']==isin]
        reported=rows[rows.amount.notna()]
        values.append(dict(isin=isin,ck93_early=bool(rows.early_redemption.any()),
            ck93_amount_m=reported.amount_m.sum() if not reported.empty and reported.currency.eq('DKK').all() else float('nan'),
            ck93_pct=reported.prepayment_pct.sum(min_count=1),
            ck93_status='No issuer CK93 publication' if rows.empty else 'Not listed' if reported.empty else 'Early redemption announced' if rows.early_redemption.any() else 'Announced amount',
            ck93_published=rows.published_date.max() if not rows.empty else None))
    import pandas as pd
    if values:
        frame=frame.merge(pd.DataFrame(values).drop_duplicates('isin'),on='isin',how='left',validate='many_to_one')
    frame.attrs['prepayment_view']=True
    frame.attrs['prepayment_payment']=payment
    return frame
