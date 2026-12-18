"""Explicit question filters shared by local, CK93 and model-backed queries."""
import re


def explicit_filters(text):
    text=text.lower()
    changes={}
    if re.search(r'\ball\s+(?:(?:borrower|loan)\s+)?(?:segments?|borrowers?)\b|\bsegment\s*(?:to\s*|[:=]\s*)?all\b|\bboth\s+(?:segments?|borrowers?)\b|\b(?:private\s*(?:and|&|,)\s*business|business\s*(?:and|&|,)\s*private)\b',text):
        changes['segment']='all'
    elif re.search(r'\b(business|commercial)\b',text):
        changes['segment']='business'
    elif re.search(r'\bprivate\b(?!\s+share)',text):
        changes['segment']='private'
    if 'outstanding' not in text:
        return changes
    if re.search(r'\b(?:no|without)\s+(?:a\s+)?min(?:imum)?\s+(?:total\s+)?outstanding|\b(?:no|without)\s+outstanding\s+(?:minimum|filter)|\b(?:remove|clear|disable)\b[^.;]*\b(?:minimum|outstanding)\b',text):
        changes['min_outstanding']=0
        return changes
    number=r'(\d+(?:[.,]\d+)?)\s*(billion|million|bn|m)?\b'
    match=re.search(r'\b(?:min(?:imum)?\s+(?:total\s+)?outstanding|outstanding\s+(?:min(?:imum)?|at least)|outstanding)\s*(?:amount\s*)?(?:of\s*|[:=]\s*|>=?\s*)?(?:dkk\s*)?'+number,text)
    if match is None:
        match=re.search(r'\b(?:at least|minimum|min|above|over)\s*(?:dkk\s*)?'+number,text)
    if match:
        amount=float(match.group(1).replace(',','.'))
        unit=match.group(2)
        if unit is None and amount!=0:
            raise ValueError('Specify outstanding with a unit, e.g. minimum outstanding 2000m, or no minimum outstanding.')
        changes['min_outstanding']=amount*(1e9 if unit in ['billion','bn'] else 1e6 if unit else 1)
    return changes
