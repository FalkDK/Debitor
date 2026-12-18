"""Shared Rich inspector/comparison presentation for CK93 data."""
import pandas as pd
from rich.console import Group
from rich.table import Table
from rich.text import Text
from debitor.analysis.prepayment_analysis import prepayment_view,latest_prepayments,prepayment_publications


def render_prepayments(history,reference,isins,payment=None,comparison=False,width=90):
    view=prepayment_view(history,reference,isins)
    latest=latest_prepayments(view)
    heading=Text('CK93 · ANNOUNCED EARLY REDEMPTIONS\n',style='bold #efff00')
    heading.append('Future payment amounts, not completed payments. Weekly snapshots are not added together.\n',style='#92928b')
    if comparison and len(isins)>5:
        heading.append('Scroll right for the full weekly table, or mark fewer bonds for a compact comparison.\n',style='#aaaaa4')
    if view.empty:
        pubs=prepayment_publications(history)
        detail='No stored CK93 publications.' if pubs.empty else 'No CK93 entries or issuer coverage available for these ISINs.'
        return Group(heading,Text(detail+' Missing is not zero.'))
    if payment is None:
        payment=latest.payment.min() if not latest.empty else view.payment.max()
    latest_table=Table(box=None,padding=(0,1),header_style='bold #efff00')
    labels=['ISIN','Payment','Amount m','CCY','Outstanding %','Published','Signal'] if comparison else ['Payment','Amount m','CCY','Outstanding %','Signal']
    for label in labels:
        latest_table.add_column(label,justify='right' if label in ['Amount m','Outstanding %'] else 'left',no_wrap=label in ['ISIN','Payment','Published','CCY'])
    number=lambda value,precision=3:'—' if pd.isna(value) else f'{value:,.{precision}f}'
    current=latest[latest.payment==payment] if comparison else latest
    for row in current.itertuples():
        cells=[row.isin,row.payment,number(row.amount_m),row.currency,number(row.prepayment_pct,2),row.published_date,row.status] if comparison else [row.payment,number(row.amount_m),row.currency,number(row.prepayment_pct,2),row.status]
        latest_table.add_row(*cells,
            style='#ee8fba' if row.early_redemption else None)
    if current.empty:
        heading.append('No upcoming entries for this payment date.\n',style='#aaaaa4')
    elif not comparison:
        heading.append(f'Latest issuer publication: {current.published_date.max()}\n',style='#aaaaa4')
    for isin in isins:
        rows=view[view['isin']==isin]
        if rows.empty:
            heading.append(f'{isin}: no stored issuer CK93 publication.\n',style='#ee8fba')
            continue
        ref=rows.iloc[-1]
        value=number(ref.outstanding_dkk/1e6 if pd.notna(ref.outstanding_dkk) else float('nan'))
        date=ref.outstanding_as_of if pd.notna(ref.outstanding_as_of) else 'date not supplied'
        heading.append(f'{isin}: denominator DKK {value}m · {ref.outstanding_source or "unknown source"} · {date}\n',style='#aaaaa4')
    heading.append('All percentages, including history, use the latest available outstanding—not historical outstanding.\n',style='#92928b')
    heading.append('CK93 amount before maturity is highlighted; maturity redemptions are labelled separately.\n',style='#92928b')
    sections=[heading,latest_table,Text(f'\nWEEKLY REVISIONS · payment {payment}',style='bold #efff00')]
    selected=view[view.payment==payment].copy()
    if comparison and len(isins)<=5 and not selected.empty:
        # DKK amounts only on a shared DKK axis; other currencies remain in the tables.
        chart=selected.rename(columns={'published_date':'publication','company':'issuer'})
        chart['published_date']=chart['publication']
        chart.loc[chart.currency!='DKK','amount_m']=float('nan')
        from debitor.ui.tui_comparison import vertical_distribution_chart
        sections.append(vertical_distribution_chart(chart,isins,width,value_column='amount_m',unit='DKKm',
            category_column='publication',category_labels={d:d for d in chart.publication.unique()},wrap=False,title='CK93 announced amount · DKKm · missing is not zero'))
    history_table=Table(box=None,padding=(0,1),header_style='bold #efff00')
    history_table.add_column('Publication')
    for isin in isins:
        history_table.add_column(isin,justify='right')
    publications=sorted(selected.published_date.unique())[-(12 if comparison else 6):]
    for publication in publications:
        cells=[]
        for isin in isins:
            rows=selected[(selected['isin']==isin)&(selected.published_date==publication)]
            if rows.empty or pd.isna(rows.amount.iloc[0]):
                cells.append('Not listed' if not rows.empty else 'No publication')
            else:
                row=rows.iloc[0]
                delta='' if pd.isna(row.delta_m) else f' · Δ {row.delta_m:+,.3f}m'
                cells.append(f'{number(row.amount_m)}m {row.currency} / {number(row.prepayment_pct,2)}%{delta}')
        history_table.add_row(publication,*cells)
    sections+=[history_table,Text('Δ = change from the previous stored publication for the same payment date. These are announced amounts; revisions may fall as well as rise.',style='#92928b')]
    return Group(*sections)
