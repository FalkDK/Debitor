"""Numerical comparison view for marked bonds, independent of TUI state."""
import pandas as pd
from debitor.ui.screener_views import loan_size_breakdown, ISSUER_SHORT


def comparison_distributions(debtors, isins, kind='total', segment='all'):
    if kind not in ['total','bond','cash'] or segment not in ['all','private','business']:
        raise ValueError('Unknown distribution type or borrower segment.')
    records=[]
    for isin in dict.fromkeys(isins):
        rows=debtors[debtors['isin']==isin]
        if rows.empty:
            continue
        # Align one snapshot per bond; never sum different publications.
        latest=pd.to_datetime(rows.published_date).max()
        rows=rows[pd.to_datetime(rows.published_date)==latest]
        buckets=loan_size_breakdown(rows,isin)
        column=f'{kind}_dkk' if segment=='all' else f'{segment}_{kind}_dkk'
        denominator=buckets[column].sum()
        for _,bucket in buckets.iterrows():
            private=bucket[f'private_{kind}_dkk'] if segment in ['all','private'] else 0
            business=bucket[f'business_{kind}_dkk'] if segment in ['all','business'] else 0
            records.append(dict(isin=isin,issuer=ISSUER_SHORT.get(rows.company.iloc[0],rows.company.iloc[0]),
                published_date=latest.date().isoformat(),restgaeldinterval=int(bucket.restgaeldinterval),
                private_pct=100*private/denominator if denominator else float('nan'),
                business_pct=100*business/denominator if denominator else float('nan'),
                share_pct=100*(private+business)/denominator if denominator else float('nan'),
                denominator_dkk=denominator))
    return pd.DataFrame(records,columns=['isin','issuer','published_date','restgaeldinterval','private_pct','business_pct','share_pct','denominator_dkk'])


def comparison_averages(debtors, isins, kind='total', segment='all'):
    """Compare balance/count averages; never average borrower-group averages."""
    from debitor.ui.screener_views import average_loan_sizes
    if kind not in ['total','bond','cash'] or segment not in ['all','private','business']:
        raise ValueError('Unknown average loan type or borrower segment.')
    records=[]
    for isin in dict.fromkeys(isins):
        rows=debtors[debtors['isin']==isin]
        if rows.empty:
            continue
        latest=pd.to_datetime(rows.published_date).max()
        rows=rows[pd.to_datetime(rows.published_date)==latest]
        averages=average_loan_sizes(rows,isin)
        for _,bucket in averages.iterrows():
            average=bucket[f'{segment}_{kind}_avg_dkk']
            records.append(dict(isin=isin,issuer=ISSUER_SHORT.get(rows.company.iloc[0],rows.company.iloc[0]),
                published_date=latest.date().isoformat(),restgaeldinterval=int(bucket.restgaeldinterval),
                average_dkk=average,average_m=average/1e6,loan_count=bucket[f'{segment}_{kind}_count']))
    return pd.DataFrame(records,columns=['isin','issuer','published_date','restgaeldinterval','average_dkk','average_m','loan_count'])


def remaining_principal_chart(principal, isins, shown, width=90):
    """After-payment remaining balance, with real calendar spacing and a fixed 0–100 axis.

    Calculate from the full principal schedule before selecting the visible dates.
    Never infer remaining principal from interest or total-payment percentages.
    """
    from rich.text import Text
    colors=['#efff00','#6cb6ff','#ee8fba','#eeeeea','#7bd4b0']
    width=max(30,width)
    plot_width=width-8
    height=10
    start,end=pd.to_datetime(shown[0]),pd.to_datetime(shown[-1])
    days=max(1,(end-start).days)
    cells={}
    def point(x,y,glyph,index):
        key=(x,y)
        existing=cells.get(key)
        if existing is not None and existing[1]==index and existing[0].isdigit() and glyph=='─':
            return
        if existing is None or existing[1]==index:
            cells[key]=(glyph,index)
        else:
            overlap='━' if existing[0] in ['─','━'] and glyph=='─' else '┃' if existing[0] in ['│','┃'] and glyph=='│' else '◆'
            cells[key]=(overlap,-1)
    for index,isin in enumerate(isins):
        rows=principal[principal['isin']==isin].sort_values('payment').copy()
        rows['remaining']=(100-rows.value_pct.cumsum()).clip(0,100)
        previous=rows.loc[rows.payment<shown[0],'remaining']
        level=float(previous.iloc[-1]) if not previous.empty else 100.0
        old_x=0
        old_y=round((100-level)/10)
        for row in rows[rows.payment.isin(shown)].itertuples():
            x=round((pd.to_datetime(row.payment)-start).days/days*(plot_width-1))
            y=round((100-row.remaining)/10)
            for horizontal in range(old_x,x+1):
                point(horizontal,old_y,'─',index)
            for vertical in range(min(old_y,y),max(old_y,y)+1):
                point(x,vertical,'│',index)
            point(x,y,str(index+1),index)
            old_x,old_y=x,y
        for horizontal in range(old_x,plot_width):
            point(horizontal,old_y,'─',index)
    chart=Text('REMAINING PRINCIPAL · % of full XML principal\n',style='bold #efff00')
    chart.append('Steps fall on payment dates; lines use actual calendar spacing.\n',style='#92928b')
    for y in range(height+1):
        chart.append(f'{100-y*10:3d}% │ ',style='#92928b')
        for x in range(plot_width):
            glyph,index=cells.get((x,y),('·',-2))
            chart.append(glyph,style=colors[index%len(colors)] if index>=0 else '#eeeeea' if index==-1 else '#343430')
        chart.append('\n')
    chart.append('     └'+'─'*(plot_width+1)+'\n',style='#92928b')
    labels=[' ']*plot_width
    for date in dict.fromkeys([shown[0],shown[len(shown)//2],shown[-1]]):
        x=round((pd.to_datetime(date)-start).days/days*(plot_width-1))
        pos=max(0,min(plot_width-len(date),x-len(date)//2))
        if all(char==' ' for char in labels[pos:pos+len(date)]):
            labels[pos:pos+len(date)]=list(date)
    chart.append('       '+''.join(labels)+'\n',style='#aaaaa4')
    chart.append('White strokes / ◆ = overlap · numbers = after-payment balances\n',style='#92928b')
    for index,isin in enumerate(isins):
        chart.append(f'{index+1}  {isin}\n',style=colors[index%len(colors)])
    return chart


def vertical_distribution_chart(frame, isins, width=90, value_column='share_pct', unit='%', category_column='restgaeldinterval', category_labels=None, wrap=True,title=None):
    """Grouped vertical terminal bars; colour/number identify the bond, not borrower."""
    import math
    from rich.text import Text
    from debitor.ui.screener_views import BUCKETS
    colors=['#efff00','#6cb6ff','#ee8fba','#eeeeea','#7bd4b0']
    intervals=sorted(frame[category_column].unique())
    group_width=max(11,len(isins)*2+1) if category_column=='payment' else max(12,len(isins)*2+2)
    maximum=frame[value_column].max()
    if unit=='%':
        top=max(10,math.ceil(maximum/10)*10) if pd.notna(maximum) else 100
        label_format=lambda value: f'{value:.0f}%'
    else:
        step=10**math.floor(math.log10(maximum)) if pd.notna(maximum) and maximum>0 else 1
        top=math.ceil(maximum/step)*step if pd.notna(maximum) and maximum>0 else 1
        label_format=lambda value: f'{value:.3g}'
    axis_width=max(4,len(label_format(top)),len(label_format(top/2)))
    prefix_width=axis_width+3
    per_row=max(1,(max(width,20)-prefix_width)//group_width) if wrap else max(1,len(intervals))
    height=10
    values=frame.set_index(['isin',category_column])[value_column]
    chart=Text(no_wrap=not wrap,overflow='ignore')
    if title:
        chart.append(title+'\n',style='#aaaaa4')
    elif unit!='%':
        chart.append(f'Average loan size · {unit}\n',style='#aaaaa4')
    for start in range(0,len(intervals),per_row):
        chunk=intervals[start:start+per_row]
        if start:
            chart.append('\n')
        for level in range(height,0,-1):
            label=label_format(top).rjust(axis_width) if level==height else label_format(top/2).rjust(axis_width) if level==height//2 else ' '*axis_width
            chart.append(label+' │ ',style='#aaaaa4')
            for interval in chunk:
                left=(group_width-len(isins)*2)//2
                chart.append(' '*left)
                for index,isin in enumerate(isins):
                    value=values.get((isin,interval),float('nan'))
                    fill=0 if pd.isna(value) else max(0,min(1,value/top*height-(level-1)))
                    character=' ' if fill<=0 else '▁▂▃▄▅▆▇█'[min(7,max(0,math.ceil(fill*8)-1))]
                    chart.append(character+' ',style=colors[index%len(colors)])
                chart.append(' '*(group_width-len(isins)*2-left))
            chart.append('\n')
        chart.append(label_format(0).rjust(axis_width)+' └'+'─'*(len(chunk)*group_width)+'\n',style='#aaaaa4')
        chart.append(' '*prefix_width)
        for _ in chunk:
            left=(group_width-len(isins)*2)//2
            chart.append(' '*left)
            for index in range(len(isins)):
                chart.append(str(index+1)+' ',style=colors[index%len(colors)])
            chart.append(' '*(group_width-len(isins)*2-left))
        chart.append('\n'+' '*prefix_width)
        for interval in chunk:
            chart.append((category_labels.get(interval,str(interval)) if category_labels is not None else BUCKETS.get(interval,'Unknown')).center(group_width),style='#eeeeea')
        chart.append('\n')
    chart.append('\nBOND KEY · same order at every date\n' if category_column=='payment' else '\nBOND KEY · same order in every interval\n',style='bold #efff00')
    for index,isin in enumerate(isins):
        rows=frame[frame['isin']==isin]
        if rows.empty:
            chart.append(f'{index+1}  {isin} · No data available\n',style=colors[index%len(colors)])
        else:
            row=rows.iloc[0]
            chart.append(f'{index+1}  {isin} · {row.issuer} · {row.published_date}\n',style=colors[index%len(colors)])
    return chart
