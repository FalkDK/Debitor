"""Question-driven terminal screener for Danish mortgage bonds."""
import argparse
import asyncio
import re
from datetime import datetime
from pathlib import Path
from time import monotonic

import pandas as pd
from rich.text import Text
from rich.table import Table
from rich.console import Group
from textual.theme import Theme
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll, ScrollableContainer
from textual.widgets import Button, Collapsible, DataTable, Footer, Input, RichLog, Select, Static


class QuestionInput(Input):
    async def _on_click(self, event: events.Click) -> None:
        if event.chain == 2:
            self.focus()
            self.select_all()
            event.stop()
        else:
            await super()._on_click(event)


def create_app(args, debtors):
    from debitor.cli import load_debtors, refresh_reference_cache, sync_reference
    from debitor.queries.conversation import apply_filters, run_question

    class DebitorApp(App):
        TITLE = "Debitor — bond screener"
        CSS = """
        Screen { background: #080808; color: #eeeeea; }
        #masthead { height: 3; padding: 0 2; border: solid #dfdfd7; border-left: thick #efff00; }
        #query-label { height: 1; padding: 0 2; color: #efff00; text-style: bold; }
        Input { background: #101010; border: solid #444444; color: #eeeeea; padding: 0 1; }
        Input:focus { border: solid #efff00; }
        #question { margin: 0 1; height: 3; }
        #query-status { height: 1; margin: 0 2; color: #aaaaa4; }
        #workspace { height: 1fr; min-height: 10; margin: 0 1; }
        #selection-pane { width: 3fr; border: solid #aaaaa4; }
        #detail-pane { width: 2fr; border: solid #aaaaa4; border-left: none; }
        .section-label { height: 1; background: #efff00; color: #080808; text-style: bold; padding: 0 1; }
        #selection-meta { height: 2; padding: 0 1; color: #aaaaa4; }
        #results { height: 1fr; background: #080808; }
        #selection-pane.comparing #results { max-height: 8; }
        #mark-status { height: 1; padding: 0 1; color: #aaaaa4; }
        #compare-toolbar { height: 3; padding: 0 1; }
        #compare-toolbar Button { min-width: 10; width: 1fr; }
        #comparison-pane { display: none; height: 2fr; min-height: 10; border-top: solid #aaaaa4; }
        #comparison-controls { height: 3; }
        #comparison-controls Select { width: 1fr; height: 3; border: none; }
        #comparison-scroll { height: 1fr; padding: 0 1; }
        #comparison-body { height: auto; }

        DataTable > .datatable--header { background: #181818; color: #efff00; text-style: bold; }
        DataTable > .datatable--cursor { background: #efff00; color: #080808; }
        DataTable > .datatable--hover { background: #303028; color: #ffffff; }
        #cashflow-controls { height: 3; }
        #cashflow-controls Select { width: 1fr; height: 3; border: none; }
        #cashflow-controls Button { width: 19; height: 3; margin: 0; }
        #inspector-cashflow { height: auto; margin: 1 0 0 0; }
        #cashflow-body { height: auto; }
        #prepayment-body { height: auto; }
        #inspector-prepayments { height: auto; margin: 1 0 0 0; }
        #prepayment-controls { height: 3; }
        #prepayment-controls Select { width: 1fr; height: 3; border: none; }
        #prepayment-controls Button { width: 20; height: 3; margin: 0; }
        #detail-scroll { height: 1fr; padding: 1 2; }
        .detail-block { height: auto; margin-bottom: 1; }
        #bond-title { color: #ffffff; text-style: bold; }
        #status { height: auto; max-height: 2; padding: 0 2; color: #b7b7ad; }
        Collapsible { border: solid #333333; padding: 0; margin: 0 1; background: #080808; }
        CollapsibleTitle { color: #efff00; background: #080808; }
        CollapsibleTitle:focus, CollapsibleTitle:hover { color: #080808; background: #efff00; text-style: bold; }
        #eligibility { height: 3; }
        #eligibility Static { width: 30; padding-top: 1; }
        #min-outstanding { width: 18; }
        #filters { height: 3; }
        #filters Input { width: 16; height: 3; }
        #filters Select { width: 19; height: 3; border: none; margin: 0; }
        #controls { height: 3; }
        #controls Button { width: 1fr; min-width: 0; height: 3; margin: 0; }
        #controls Select { width: 1fr; min-width: 0; height: 3; border: none; margin: 0; }
        Button { background: #171717; border: solid #555555; color: #eeeeea; min-width: 14; margin-right: 1; }
        Button:hover, Button:focus { background: #efff00; color: #080808; border: solid #efff00; }
        Select { background: #101010; border: solid #444444; }
        #log { height: 4; background: #080808; color: #aaaaa4; }
        Footer { background: #181818; }
        """
        BINDINGS = [("ctrl+q", "quit", "Quit"), ("ctrl+r", "refresh", "Fetch Nasdaq"),
                    ("ctrl+k", "focus_question", "Ask"), ("ctrl+f", "toggle_filters", "Filters"), ("ctrl+d", "toggle_data", "Data"), ("ctrl+e", "export", "Export CSV"), ("ctrl+l", "reload", "Reload SQL")]

        def __init__(self):
            super().__init__()
            self.register_theme(Theme(name='debitor-terminal', primary='#efff00', secondary='#aaaaa4',
                                      accent='#efff00', foreground='#eeeeea', background='#080808',
                                      surface='#101010', panel='#181818', dark=True))
            self.theme = 'debitor-terminal'
            self.cashflows = None
            self.cashflow_loading = False
            self.cashflow_error = None
            self.prepayments=None
            self.prepayment_reference=None
            self.prepayment_loading=False
            self.prepayment_error=None
            self.prepayment_options={}
            self.prepayment_requested={}
            self.inspected_isin = None
            self.display_isins = []
            self.marked_isins = set()
            self.comparison_open = False
            self.comparison_frame = pd.DataFrame()
            self.debtors = debtors
            self.busy = False
            self.question = "give me the top 20 ISINs with highest share of cash loans in the business segment"
            self.frame = pd.DataFrame()
            self.context = None
            self.query_state = 'ready'
            self.query_started = 0.0
            self.query_stage = ''

        def compose(self) -> ComposeResult:
            mode = f'CODEX / {args.llm_model}' if getattr(args,'llm',False) else 'PARSER'
            source = 'POSTGRES' if args.source == 'sql' else 'HISTORICAL XML'
            yield Static(Text.from_markup(f"[bold #efff00]⟨D⟩[/]  [bold]DEBITOR[/]  /  BOND RESEARCH                                      {source}  ·  {mode}  ·  {datetime.now():%Y-%m-%d}"), id='masthead')
            yield Static('// ASK THE BOND UNIVERSE   ·   Enter to run   ·   Ctrl+K to focus', id='query-label')
            yield QuestionInput(value=self.question, placeholder='give me 5-56 · show their distributions · explain 9399941', id='question')
            yield Static('READY · Enter to run your question',id='query-status')
            with Horizontal(id='workspace'):
                with Vertical(id='selection-pane'):
                    yield Static('// SELECTION', id='selection-title', classes='section-label')
                    yield Static('Loading stored publications…', id='selection-meta')
                    yield DataTable(id='results', cursor_type='row', zebra_stripes=True, fixed_columns=1)
                    yield Static('Space to mark · Ctrl+A mark all · C compare',id='mark-status')
                    with Horizontal(id='compare-toolbar'):
                        yield Button('Mark all',id='mark-all')
                        yield Button('Clear marks',id='clear-marks')
                        yield Button('Compare · C',id='compare-marked')
                    with Vertical(id='comparison-pane'):
                        yield Static('// DISTRIBUTION COMPARISON',id='comparison-title',classes='section-label')
                        with Horizontal(id='comparison-controls'):
                            yield Select([('Distribution','distribution'),('Average size','average'),('Cashflow','cashflow'),('Prepayments','prepayments')],value='distribution',allow_blank=False,id='comparison-view')
                            yield Select([('Combined','total'),('Bond loans','bond'),('Cash loans','cash')],value='total',allow_blank=False,id='comparison-kind')
                            yield Select([('All borrowers','all'),('Private only','private'),('Business only','business')],value='all',allow_blank=False,id='comparison-segment')
                            yield Select([('Principal','principal'),('Interest','interest'),('Principal + interest','total')],value='principal',allow_blank=False,id='comparison-cashflow-measure')
                            yield Select([('Annual','annual'),('Payment dates','payment')],value='payment',allow_blank=False,id='comparison-cashflow-period')
                            yield Select([('First 8 dates','8'),('First 16 dates','16'),('Full schedule','all')],value='8',allow_blank=False,id='comparison-cashflow-range')
                            yield Select([('Remaining principal','remaining'),('Payment bars','payments')],value='remaining',allow_blank=False,id='comparison-cashflow-visual')
                            yield Select([('Next payment date','next')],value='next',allow_blank=False,id='comparison-prepayment-payment')
                        with ScrollableContainer(id='comparison-scroll'):
                            yield Static('Mark at least two bonds to compare.',id='comparison-body')
                with Vertical(id='detail-pane'):
                    yield Static('// BOND INSPECTOR', classes='section-label')
                    with VerticalScroll(id='detail-scroll'):
                        yield Static('Select a result to inspect its underlying loans.', id='bond-title', classes='detail-block')
                        yield Static('', id='bond-facts', classes='detail-block')
                        yield Static('', id='bond-shares', classes='detail-block')
                        yield Static('', id='bond-distribution', classes='detail-block')
                        yield Static('', id='bond-averages', classes='detail-block')
                        yield Static('', id='bond-source', classes='detail-block')
                        with Collapsible(title='PREPAYMENTS · CK93 announcements',collapsed=True,id='inspector-prepayments'):
                            with Horizontal(id='prepayment-controls'):
                                yield Select([('Next payment date','next')],value='next',allow_blank=False,id='inspector-prepayment-payment')
                                yield Button('Reload prepayments',id='reload-prepayments')
                            yield Static('Expand to load stored CK93 publications.',id='prepayment-body')
                        with Collapsible(title='CASHFLOW · XML schedule',collapsed=True,id='inspector-cashflow'):
                            with Horizontal(id='cashflow-controls'):
                                yield Select([('Principal','principal'),('Interest','interest'),('Principal + interest','total')],value='principal',allow_blank=False,id='inspector-cashflow-measure')
                                yield Button('Reload cashflows',id='reload-cashflows')
                            yield Static('Expand this section to load published XML cashflows.',id='cashflow-body')
            yield Static(id='status')
            with Collapsible(title='FILTERS · coupon / maturity / issuer / outstanding', collapsed=True, id='filter-panel'):
                with Horizontal(id="eligibility"):
                    yield Static("Min total outstanding (DKK m)")
                    yield Input(value=str(args.min_outstanding / 1_000_000), type="number", id="min-outstanding")
                with Horizontal(id='filters'):
                    yield Input(value='' if args.coupon is None else str(args.coupon), placeholder='Coupon %: any', id='coupon')
                    yield Input(value='' if args.maturity is None else str(args.maturity), placeholder='Maturity: any', id='maturity')
                    yield Select([(name,name) for name in ['all','DLR','Jyske','Nordea','Nykredit','RD']], value='all', allow_blank=False, id='issuer')
                    yield Select([(name,name) for name in ['all','business','private']], value=args.segment, allow_blank=False, id='segment')
                    yield Input(value=str(args.limit), placeholder='Result count', type='integer', id='limit')
                    yield Button('Apply filters', id='apply-filters')
            with Collapsible(title='DATA & ACTIVITY · refresh / references / export', collapsed=True, id='data-panel'):
                with Horizontal(id="controls"):
                    yield Button("Fetch Nasdaq", id="refresh", disabled=args.source != "sql")
                    yield Button("Reload data", id="reload")
                    yield Button("Sync cached references", id="sync", disabled=args.source != "sql")
                    yield Select([(name, name) for name in ["all", "nykredit", "dlr", "rd", "nordea", "jyske", "nasdaq"]], value=args.provider, allow_blank=False, id="provider")
                    yield Button("Fetch references", id="reference")
                yield Static('No refresh run in this session.', id='refresh-summary', classes='detail-block')
                yield RichLog(id='log', wrap=True, markup=False)
            yield Footer()

        async def on_mount(self):
            self.set_interval(0.2,self.animate_query_status)
            self.query_one('#comparison-prepayment-payment').styles.display='none'
            for selector in ['#comparison-cashflow-measure','#comparison-cashflow-period','#comparison-cashflow-range','#comparison-cashflow-visual']:
                self.query_one(selector).styles.display='none'
            # The prefilled startup query is known grammar: no model call is needed.
            await self.run_question(self.question, use_llm=False)
            self.query_one('#question', Input).focus()

        def on_key(self,event: events.Key):
            if self.focused is not self.query_one('#results',DataTable):
                return
            if event.key in ['space','ctrl+a','c']:
                event.prevent_default()
                event.stop()
                if event.key=='space':
                    self.toggle_mark()
                elif event.key=='ctrl+a':
                    self.marked_isins=set(self.display_isins)
                    self.update_marks()
                else:
                    self.toggle_comparison()

        def toggle_mark(self):
            row=self.query_one('#results',DataTable).cursor_row
            if 0 <= row < len(self.display_isins):
                isin=self.display_isins[row]
                if isin in self.marked_isins:
                    self.marked_isins.remove(isin)
                else:
                    self.marked_isins.add(isin)
                self.update_marks()

        def update_marks(self):
            table=self.query_one('#results',DataTable)
            for index,isin in enumerate(self.display_isins):
                table.update_cell(str(index),'marked',Text('✓',style='bold #efff00') if isin in self.marked_isins else '')
            self.query_one('#mark-status',Static).update(f'{len(self.marked_isins)} marked · Space mark/unmark · Ctrl+A all · C compare')
            if self.comparison_open:
                self.render_comparison()

        def toggle_comparison(self):
            self.comparison_open=not self.comparison_open
            self.query_one('#selection-pane').set_class(self.comparison_open,'comparing')
            self.query_one('#comparison-pane').styles.display='block' if self.comparison_open else 'none'
            self.query_one('#compare-marked',Button).label='Hide · C' if self.comparison_open else 'Compare · C'
            if self.comparison_open:
                self.render_comparison()
                self.call_after_refresh(self.render_comparison)

        def on_resize(self):
            if self.comparison_open:
                self.call_after_refresh(self.render_comparison)

        def on_select_changed(self,event: Select.Changed):
            if event.select.id=='inspector-prepayment-payment':
                self.render_inspector_prepayments()
            if event.select.id=='comparison-prepayment-payment' and self.comparison_open:
                self.render_comparison()
            if event.select.id=='inspector-cashflow-measure':
                self.render_inspector_cashflow()
            if event.select.id in ['comparison-kind','comparison-segment','comparison-view','comparison-cashflow-measure','comparison-cashflow-period','comparison-cashflow-range','comparison-cashflow-visual'] and self.comparison_open:
                self.render_comparison()

        def on_collapsible_expanded(self,event: Collapsible.Expanded):
            if event.collapsible.id=='inspector-prepayments':
                self.ensure_prepayments()
                self.render_inspector_prepayments()
            if event.collapsible.id=='inspector-cashflow':
                self.ensure_cashflows()
                self.render_inspector_cashflow()

        def ensure_prepayments(self,force=False):
            if not self.prepayment_loading and (force or (self.prepayments is None and self.prepayment_error is None)):
                self.prepayment_loading=True
                self.run_worker(self.load_prepayment_data(),group='prepayments',exclusive=True)

        async def load_prepayment_data(self):
            from debitor.cli import load_prepayments,load_reference
            from debitor.data.reference_store import with_outstanding_fallback
            try:
                history,reference=await asyncio.to_thread(lambda:(load_prepayments(args),with_outstanding_fallback(load_reference(args),self.debtors)))
                self.prepayments,self.prepayment_reference=history,reference
                self.prepayment_error=None
            except Exception as exc:
                self.prepayment_error=f'Could not load CK93 data ({type(exc).__name__}). Reload prepayments to retry.'
            finally:
                self.prepayment_loading=False
            self.render_inspector_prepayments()
            if self.comparison_open and self.query_one('#comparison-view',Select).value=='prepayments':
                self.render_comparison()

        def prepayment_payment(self,selector,isins):
            from debitor.analysis.prepayment_analysis import payment_dates,prepayment_publications
            dates=payment_dates(self.prepayments,isins)
            widget=self.query_one(selector,Select)
            options=tuple(dates)
            if self.prepayment_options.get(selector)!=options:
                self.prepayment_options[selector]=options
                previous=widget.value
                widget.set_options([(date,date) for date in dates] or [('Next payment date','next')])
                publications=prepayment_publications(self.prepayments)
                latest=publications.published_date.max() if not publications.empty else ''
                upcoming=[date for date in dates if date>latest]
                widget.value=previous if previous in dates else upcoming[0] if upcoming else dates[-1] if dates else 'next'
            requested=self.prepayment_requested.get(selector)
            if requested in dates:
                self.prepayment_requested.pop(selector)
                widget.value=requested
            return widget.value if widget.value in dates else None

        def render_inspector_prepayments(self):
            body=self.query_one('#prepayment-body',Static)
            if not self.inspected_isin:
                body.update('Select a bond to inspect CK93 announcements.')
                return
            if self.prepayments is None:
                body.update(self.prepayment_error or ('Loading CK93 publications…' if self.prepayment_loading else 'Expand to load stored CK93 publications.'))
                return
            from debitor.ui.prepayment_views import render_prepayments
            try:
                payment=self.prepayment_payment('#inspector-prepayment-payment',[self.inspected_isin])
                content=render_prepayments(self.prepayments,self.prepayment_reference,[self.inspected_isin],payment=payment)
                body.update(Group(Text(self.prepayment_error+' Showing previously loaded data.\n',style='#ee8fba'),content) if self.prepayment_error else content)
            except ValueError as exc:
                body.update(Text(str(exc)))

        def render_prepayment_comparison(self,isins):
            body=self.query_one('#comparison-body',Static)
            self.query_one('#comparison-title',Static).update('// PREPAYMENT COMPARISON · CK93')
            if self.prepayments is None:
                self.ensure_prepayments()
                body.update(self.prepayment_error or 'Loading CK93 publications…')
                return
            from debitor.analysis.prepayment_analysis import prepayment_view
            from debitor.ui.prepayment_views import render_prepayments
            try:
                payment=self.prepayment_payment('#comparison-prepayment-payment',isins)
                self.comparison_frame=prepayment_view(self.prepayments,self.prepayment_reference,isins)
                body.update(render_prepayments(self.prepayments,self.prepayment_reference,isins,payment=payment,comparison=True,
                    width=max(30,self.query_one('#comparison-scroll').size.width-3)))
                # Keep the weekly timeline continuous; the comparison container scrolls horizontally.
                pubs=self.comparison_frame.published_date.nunique() if not self.comparison_frame.empty else 0
                body.styles.width=max(self.query_one('#comparison-scroll').size.width-3,len(isins)*42+15,
                    pubs*max(12,len(isins)*2+2)+10 if len(isins)<=5 else 0)
                if self.prepayment_error:
                    self.message(self.prepayment_error+' Showing previously loaded CK93 data.')
            except ValueError as exc:
                body.update(Text(str(exc)))

        def ensure_cashflows(self,force=False):
            if not self.cashflow_loading and (force or self.cashflows is None):
                self.cashflow_loading=True
                self.run_worker(self.load_cashflow_data(),group='cashflows',exclusive=True)

        async def load_cashflow_data(self):
            from debitor.cli import load_cashflows
            try:
                self.cashflows=await asyncio.to_thread(load_cashflows,args)
                self.cashflow_error=None
            except Exception as exc:
                self.cashflow_error=f'Could not load XML cashflows ({type(exc).__name__}). Check the stored data; use Reload cashflows to retry.'
                if self.cashflows is None:
                    self.cashflows=pd.DataFrame()
            finally:
                self.cashflow_loading=False
            self.render_inspector_cashflow()
            if self.comparison_open and self.query_one('#comparison-view',Select).value=='cashflow':
                self.render_comparison()

        def render_inspector_cashflow(self):
            from debitor.analysis.cashflow_analysis import cashflow_schedule
            body=self.query_one('#cashflow-body',Static)
            if self.cashflows is None:
                body.update(Text('Loading XML cashflows…' if self.cashflow_loading else 'Expand Cashflow below to load the published XML schedule.'))
                return
            if not self.inspected_isin:
                body.update(Text('Select a bond in the results.'))
                return
            try:
                schedule=cashflow_schedule(self.cashflows,self.inspected_isin)
            except ValueError as exc:
                body.update(Text(str(exc)))
                return
            if schedule.empty:
                body.update(Text(self.cashflow_error or f'No XML cashflow schedule is loaded for {self.inspected_isin}. Fetch Nasdaq and reload cashflows, or check the data source.'))
                return
            heading=Text(f'// CASHFLOW · {self.inspected_isin}\n',style='bold #efff00')
            heading.append(f"Cashflow XML publication: {schedule.published_date.iloc[0]}\n",style='#aaaaa4')
            heading.append('Percentages use the sum of principal in this XML schedule. No coupon/reference or outstanding assumptions.\n',style='#92928b')
            principal=schedule.principal_xml.sum()
            heading.append(f'XML scheduled principal total: {principal:,.0f}\n',style='#eeeeea')
            if self.cashflow_error:
                heading.append(self.cashflow_error+' Showing previously loaded data.\n',style='#efff00')
            measure=self.query_one('#inspector-cashflow-measure',Select).value
            bars=Text(f'\n{measure.upper()} · % OF XML PRINCIPAL\n',style='bold #ffffff')
            top=max(100,schedule[f'{measure}_pct'].max())
            for _,row in schedule.iterrows():
                value=row[f'{measure}_pct']
                bars.append(row.terminsdato+' ',style='#aaaaa4')
                if pd.isna(value):
                    bars.append('—\n',style='#92928b')
                else:
                    cells=max(0,min(20,round(value/top*20)))
                    bars.append('━'*cells,style='#efff00')
                    bars.append('·'*(20-cells),style='#333333')
                    bars.append(f' {value:10.6f}%\n',style='#eeeeea')
            table=Table(box=None,padding=(0,1),header_style='bold #efff00')
            for label in ['Payment date','Principal %','Interest %','Total %']:
                table.add_column(label,justify='left' if label=='Payment date' else 'right')
            for _,row in schedule.iterrows():
                table.add_row(row.terminsdato,*['—' if pd.isna(row[f'{kind}_pct']) else f"{row[f'{kind}_pct']:.6f}" for kind in ['principal','interest','total']])
            raw=Table(box=None,padding=(0,1),header_style='bold #efff00')
            for label in ['Payment date','Principal','Interest','Total']:
                raw.add_column(label,justify='left' if label=='Payment date' else 'right')
            for _,row in schedule.iterrows():
                raw.add_row(row.terminsdato,*['—' if pd.isna(row[f'{kind}_xml']) else f"{row[f'{kind}_xml']:,.0f}" for kind in ['principal','interest','total']])
            body.update(Group(heading,bars,Text('\nEXACT PERCENTAGES',style='bold #efff00'),table,
                              Text('\nRAW XML AMOUNTS · original published units',style='bold #efff00'),raw,
                              Text('Principal sums to 100%. Interest and total use the same principal denominator, so they do not separately sum to 100%. This is the published schedule, not a prepayment forecast.',style='#92928b')))

        def render_cashflow_comparison(self,isins):
            from debitor.analysis.cashflow_analysis import compare_cashflows
            from debitor.ui.tui_comparison import vertical_distribution_chart, remaining_principal_chart
            body=self.query_one('#comparison-body',Static)
            self.query_one('#comparison-title',Static).update('// XML CASHFLOW COMPARISON')
            if self.cashflows is None:
                self.ensure_cashflows()
                body.update(Text('Loading XML cashflows…'))
                return
            measure=self.query_one('#comparison-cashflow-measure',Select).value
            period=self.query_one('#comparison-cashflow-period',Select).value
            try:
                frame=compare_cashflows(self.cashflows,isins,measure,period)
            except ValueError as exc:
                body.update(Text(str(exc)))
                return
            self.comparison_frame=frame
            self.query_one('#comparison-body').styles.width='100%'
            present=list(dict.fromkeys(frame['isin']))
            missing=[isin for isin in isins if isin not in present]
            if frame.empty:
                body.update(Text(self.cashflow_error or 'No XML cashflow schedules loaded for these bonds. Missing schedules are not treated as zeros.'))
                return
            heading=Text(f'{measure.upper()} · {period} · % OF EACH XML PRINCIPAL TOTAL\n',style='bold #efff00')
            heading.append('Whole ISIN schedules from XML only. No private/business split or coupon/outstanding estimates.\n',style='#92928b')
            if self.cashflow_error:
                heading.append(self.cashflow_error+' Showing previously loaded data.\n',style='#efff00')
            if missing:
                heading.append('Missing XML schedules: '+', '.join(missing)+'\n',style='#efff00')
            if frame.published_date.nunique()>1:
                heading.append('CASHFLOW PUBLICATION DATES DIFFER.\n',style='#efff00')
            heading.append('Principal sums to 100%; interest and total use that same principal denominator.\n',style='#92928b')
            periods=sorted(frame.payment.unique())
            extent=self.query_one('#comparison-cashflow-range',Select).value
            shown=periods if extent=='all' else periods[:int(extent)]
            frame=frame[frame.payment.isin(shown)]
            heading.append(f"Showing {shown[0]} to {shown[-1]} ({len(shown)}/{len(periods)} dates). Full XML principal denominator is unchanged.\n",style='#aaaaa4')
            heading.append('One timeline · scroll right for later dates; scroll down for the bond key and exact values.\n',style='#92928b')
            sections=[heading]
            if len(present)<=5:
                from debitor.analysis.cashflow_analysis import principal_timing,crossing_principal_profiles
                as_of=self.frame.cashflow_as_of.iloc[0] if 'cashflow_as_of' in self.frame and not self.frame.empty else None
                timing=principal_timing(self.cashflows,present,as_of=as_of)
                if not timing.empty:
                    summary=Text(f'PRINCIPAL TIMING · as of {timing.cashflow_as_of.iloc[0]} · lower WAL = earlier repayment\n',style='bold #efff00')
                    for row in timing.sort_values('wal_years').itertuples():
                        summary.append(f'{row.isin} · WAL {row.wal_years:.2f} years\n',style='#aaaaa4')
                    pairs=crossing_principal_profiles(self.cashflows,present,timing.cashflow_as_of.iloc[0])
                    for first,second in pairs:
                        summary.append(f'Profiles cross: {first} / {second}; the faster payer changes over time.\n',style='#ee8fba')
                    sections.append(summary)
                width=max(30,self.query_one('#comparison-scroll').size.width-3)
                if self.query_one('#comparison-cashflow-visual',Select).value=='remaining':
                    principal=compare_cashflows(self.cashflows,present,'principal',period)
                    chart=remaining_principal_chart(principal,present,shown,width)
                else:
                    chart=vertical_distribution_chart(frame,present,width,value_column='value_pct',unit='%',category_column='payment',category_labels={value:value for value in frame.payment.unique()},wrap=False)
                sections.append(chart)
                chart_width=max(len(line) for line in chart.plain.splitlines())
                body.styles.width=max(self.query_one('#comparison-scroll').size.width-3,chart_width+2)
            else:
                sections.append(Text('More than 5 bonds: exact table below.'))
            table=Table(box=None,padding=(0,1),header_style='bold #efff00')
            table.add_column('Payment')
            for index,isin in enumerate(present):
                table.add_column(f'{index+1} · {isin[-7:]}',justify='right')
            pivot=frame.pivot(index='payment',columns='isin',values='value_pct')
            for payment,row in pivot.iterrows():
                table.add_row(str(payment),*['—' if pd.isna(row[isin]) else f'{row[isin]:.6f}' for isin in present])
            sections.extend([Text('\nEXACT XML CASHFLOW PERCENTAGES',style='bold #efff00'),table])
            body.update(Group(*sections))

        def render_comparison(self):
            from debitor.ui.tui_comparison import comparison_distributions, comparison_averages
            from debitor.ui.screener_views import BUCKETS,percent
            isins=list(dict.fromkeys(isin for isin in self.display_isins if isin in self.marked_isins))
            self.comparison_frame=pd.DataFrame()
            body=self.query_one('#comparison-body',Static)
            body.styles.width='100%'
            cashflow_mode=self.query_one('#comparison-view',Select).value=='cashflow'
            prepayment_mode=self.query_one('#comparison-view',Select).value=='prepayments'
            self.query_one('#comparison-prepayment-payment').styles.display='block' if prepayment_mode else 'none'
            for selector in ['#comparison-kind','#comparison-segment']:
                self.query_one(selector).styles.display='none' if cashflow_mode or prepayment_mode else 'block'
            for selector in ['#comparison-cashflow-measure','#comparison-cashflow-period','#comparison-cashflow-range','#comparison-cashflow-visual']:
                self.query_one(selector).styles.display='block' if cashflow_mode else 'none'
            if len(isins)<2:
                body.update(Text('Mark at least two bonds in the results table. Space toggles a mark; Ctrl+A marks all.'))
                return
            if cashflow_mode:
                self.render_cashflow_comparison(isins)
                return
            if prepayment_mode:
                self.render_prepayment_comparison(isins)
                return
            kind=self.query_one('#comparison-kind',Select).value
            segment=self.query_one('#comparison-segment',Select).value
            average_mode=self.query_one('#comparison-view',Select).value=='average'
            self.query_one('#comparison-title',Static).update('// AVERAGE LOAN SIZE COMPARISON' if average_mode else '// DISTRIBUTION COMPARISON')
            frame=(comparison_averages if average_mode else comparison_distributions)(self.debtors,isins,kind,segment)
            self.comparison_frame=frame
            missing=[isin for isin in isins if isin not in set(frame['isin'])]
            if frame.empty:
                body.update(Text('No debtor-distribution records available for the selected bonds:\n'+
                    '\n'.join(missing)+'\nMissing records are not zero balances. Cashflow schedules may still be available.'))
                return
            dates=frame[['isin','issuer','published_date']].drop_duplicates()
            heading=Text(f'{len(isins)} bonds selected · {len(isins)-len(missing)} with debtor data · {segment} borrowers · {kind} loans\n',style='bold #efff00')
            heading.append('Height = average balance per loan, DKK million. Total is balance ÷ count, weighted across borrowers.\n' if average_mode else 'Height = share of each bond’s selected balance. Available non-zero balances total 100% across intervals.\n',style='#92928b')
            if missing:
                heading.append('No debtor distribution: '+', '.join(missing)+'. Missing means unavailable, not zero.\n',style='#ee8fba')
            if dates.published_date.nunique()>1:
                heading.append('PUBLICATION DATES DIFFER — not a same-date comparison.\n',style='bold #efff00')
            sections=[heading]
            if len(isins)<=5:
                from debitor.ui.tui_comparison import vertical_distribution_chart
                width=max(30,self.query_one('#comparison-scroll').size.width-3)
                sections.append(vertical_distribution_chart(frame,isins,width,value_column='average_m' if average_mode else 'share_pct',unit='DKKm' if average_mode else '%'))
            else:
                sections.append(Text('More than 5 marked bonds: compact table. Mark 2–5 to show grouped bars.',style='#92928b'))
            table=Table(box=None,padding=(0,1),header_style='bold #efff00')
            table.add_column('ISIN')
            intervals=sorted(frame.restgaeldinterval.unique())
            for interval in intervals:
                table.add_column(BUCKETS.get(interval,'Unknown'),justify='right')
            format_value=(lambda value: '—' if pd.isna(value) else f'{value:,.3f}') if average_mode else percent
            for isin in isins:
                rows=frame[frame['isin']==isin].set_index('restgaeldinterval')
                table.add_row(isin,*[format_value(rows.loc[interval,'average_m' if average_mode else 'share_pct']) if interval in rows.index else '—' for interval in intervals])
            sections.extend([Text('\nAVERAGE SIZE · DKKm · — means unavailable data, no loans or missing counts' if average_mode else '\nEXACT SHARES · — means unavailable data or no balance in this segment',style='bold #efff00'),table])
            body.update(Group(*sections))

        def action_focus_question(self):
            self.query_one('#question', Input).focus()

        def action_toggle_filters(self):
            panel = self.query_one('#filter-panel', Collapsible)
            panel.collapsed = not panel.collapsed

        def action_toggle_data(self):
            panel = self.query_one('#data-panel', Collapsible)
            panel.collapsed = not panel.collapsed

        def inspect_bond(self, isin):
            from debitor.ui.screener_views import loan_breakdown, loan_size_breakdown, average_loan_sizes, BUCKETS, percent
            rows = self.frame[self.frame['isin'] == isin]
            if rows.empty:
                return
            self.inspected_isin=isin
            self.render_inspector_cashflow()
            self.render_inspector_prepayments()
            terms = rows.iloc[0]
            title = str(terms.get('instrument_name', isin))
            if title == 'nan':
                title = isin
            self.query_one('#bond-title', Static).update(Text(f'{title}\n{isin}'))
            def number(key, suffix=''):
                value = terms.get(key)
                return 'Not reported' if value is None or pd.isna(value) else f'{value:g}{suffix}'
            outstanding = terms.get('outstanding_dkk')
            amount = 'Not reported' if outstanding is None or pd.isna(outstanding) else f'DKK {outstanding / 1e9:,.3f}bn'
            if str(terms.get('outstanding_source','')).startswith('XML A+B'):
                amount += ' · XML A+B estimate'
            facts = [('ISSUER', str(terms.get('company',''))), ('COUPON', number('coupon_pct','%')),
                     ('MATURITY',str(terms['maturity_effective_date']) if pd.notna(terms.get('maturity_effective_date')) else number('maturity_year')), ('OUTSTANDING', amount),
                     ('DATE BASIS',str(terms.get('maturity_basis','Year only'))),
                     ('PUBLICATION', str(terms.get('published_date',''))),
                     ('AMOUNT BASIS', str(terms.get('outstanding_source') or 'Not reported')),
                     ('AMOUNT DATE', str(terms.get('outstanding_as_of') or 'Not reported'))]
            text = Text('// QUICK FACTS\n', style='bold #efff00')
            for label, value in facts:
                text.append(f'{label:<13} ', style='#92928b')
                text.append(value+'\n', style='#eeeeea')
            self.query_one('#bond-facts', Static).update(text)
            if not self.debtors['isin'].eq(isin).any():
                for selector in ['#bond-shares','#bond-distribution','#bond-averages']:
                    self.query_one(selector,Static).update('Debtor distribution not available.' if selector=='#bond-shares' else '')
                self.query_one('#bond-source',Static).update('Cashflow ranking uses the XML principal schedule and issuer reference outstanding.')
                return
            categories, metrics = loan_breakdown(self.debtors, isin)
            balances = Table(box=None, padding=(0,1), expand=True, header_style='bold #efff00')
            for label in ['DKK million','Bond','Cash','Total']:
                balances.add_column(label, justify='left' if label=='DKK million' else 'right')
            for segment in ['Private','Business']:
                values = categories[categories.segment==segment].set_index('loan_type').balance_m
                balances.add_row(segment, f"{values['Bond loans']:,.2f}",f"{values['Cash loans']:,.2f}", f'{values.sum():,.2f}')
            balances.add_row('Total',f"{metrics['bond']/1e6:,.2f}",f"{metrics['cash']/1e6:,.2f}",f"{metrics['total']/1e6:,.2f}",style='bold #ffffff')
            shares = Table(box=None, padding=(0,1), show_header=False, expand=True)
            shares.add_column(style='#aaaaa4')
            shares.add_column(justify='right',style='#ffffff')
            for label, key in [('Private / all','private_pct'),('Business / all','business_pct'),
                               ('Cash / all','cash_pct'),('Bond / all','bond_pct'),
                               ('Business cash / all','business_cash_pct')]:
                shares.add_row(label,percent(metrics[key]))
            self.query_one('#bond-shares', Static).update(Group(
                Text('// LOANS BEHIND THE BOND',style='bold #efff00'), balances, Text(''), shares))
            dist = loan_size_breakdown(self.debtors,isin)
            sections = [Text('// LOAN-SIZE DISTRIBUTIONS',style='bold #efff00')]
            legend = Text('─ Private   ',style='#eeeeea')
            legend.append('━ Business',style='#efff00')
            sections.append(legend)
            for kind, label in [('total','COMBINED TOTAL'),('bond','BOND LOANS'),('cash','CASH LOANS')]:
                bars = Text('\n'+label+'\n',style='bold #ffffff')
                for _, row in dist.iterrows():
                    share = row[f'{kind}_pct']
                    interval = f"{BUCKETS.get(row['restgaeldinterval'],'Unknown'):<10} "
                    bars.append(' '*11)
                    if pd.isna(share):
                        bars.append('—\n',style='#92928b')
                        bars.append(interval,style='#aaaaa4')
                        bars.append('P      —   B      —   Total      —\n',style='#92928b')
                    else:
                        private = row[f'private_{kind}_pct']
                        business = row[f'business_{kind}_pct']
                        cells = max(0,min(20,round(share/5)))
                        private_cells = max(0,min(cells,round(private/5)))
                        bars.append('─' * private_cells,style='#eeeeea')
                        bars.append('━' * (cells-private_cells),style='#efff00')
                        bars.append('·' * (20-cells),style='#333333')
                        bars.append('\n')
                        bars.append(interval,style='#aaaaa4')
                        bars.append(f'P {private:6.2f}%  ',style='#aaaaa4')
                        bars.append(f'B {business:6.2f}%  ',style='#efff00')
                        bars.append(f'Total {share:6.2f}%\n',style='#eeeeea')
                sections.append(bars)
            sections.append(Text('Bar length = interval share. P + B = that share, not shares within the interval. Each section totals 100% across intervals; its denominator is that loan type’s private + business balance. Bars are approximate; percentages are exact to 2 decimals.',style='#92928b'))
            self.query_one('#bond-distribution', Static).update(Group(*sections))
            averages = average_loan_sizes(self.debtors,isin)
            sections = [Text('// AVERAGE LOAN SIZE · DKK MILLION',style='bold #efff00'),
                        Text('Bar = Total average. P / B / Total are averages, not additive shares.',style='#92928b')]
            # One scale across all three sections keeps average sizes comparable.
            maximum = averages[[f'all_{kind}_avg_dkk' for kind in ['total','bond','cash']]].max().max()
            def average_text(value):
                return '      —' if pd.isna(value) else f'{value/1e6:7.3f}'
            for kind, label in [('total','COMBINED TOTAL'),('bond','BOND LOANS'),('cash','CASH LOANS')]:
                bars = Text('\n'+label+'\n',style='bold #ffffff')
                for _, row in averages.iterrows():
                    total_average = row[f'all_{kind}_avg_dkk']
                    interval = f"{BUCKETS.get(row['restgaeldinterval'],'Unknown'):<10} "
                    bars.append(' '*11)
                    if pd.notna(total_average) and pd.notna(maximum) and maximum>0:
                        cells = max(0,min(20,round(20*total_average/maximum)))
                        bars.append('━'*cells,style='#efff00')
                        bars.append('·'*(20-cells),style='#333333')
                    else:
                        bars.append('—',style='#92928b')
                    bars.append('\n')
                    bars.append(interval,style='#aaaaa4')
                    bars.append(f"P {average_text(row[f'private_{kind}_avg_dkk'])}  ",style='#aaaaa4')
                    bars.append(f"B {average_text(row[f'business_{kind}_avg_dkk'])}  ",style='#efff00')
                    bars.append(f"Total {average_text(total_average)}\n",style='#eeeeea')
                sections.append(bars)
            sections.append(Text('Average = loan balance ÷ loan count in that interval and segment. Total is weighted across private + business. — means no loans or an unavailable count. All amounts are DKK million.',style='#92928b'))
            self.query_one('#bond-averages',Static).update(Group(*sections))
            self.query_one('#bond-source', Static).update(Text('Snapshot data · group C excluded.\nBusiness cash share uses all A+B loan balances as its denominator.\nOutstanding and debtor publications may have different dates.', style='#92928b'))

        def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
            # A queued highlight can arrive while the screen is unmounting.
            if not len(self.query('#cashflow-body')):
                return
            if 0<=event.cursor_row < len(self.display_isins):
                self.inspect_bond(self.display_isins[event.cursor_row])

        def message(self, text):
            self.query_one("#status", Static).update(text)
            self.query_one(RichLog).write(text)

        def progress(self, text):
            self.call_from_thread(self.message, text)

        def render_frame(self, frame):
            self.frame = frame
            table = self.query_one('#results',DataTable)
            self.marked_isins.intersection_update(frame['isin'].unique())
            table.clear(columns=True)
            from debitor.ui.terminal_views import terminal_table
            display = terminal_table(frame, debtors=self.debtors)
            self.display_isins = frame['isin'].tolist()
            table.add_column('✓',key='marked',width=2)
            table.add_columns(*display.columns)
            for index,row in enumerate(display.itertuples(index=False, name=None)):
                table.add_row('',*["—" if pd.isna(value) else f"{value:,.2f}" if isinstance(value, float) else str(value) for value in row],key=str(index))
            self.update_marks()
            if self.display_isins:
                self.inspect_bond(self.display_isins[0])
            else:
                self.inspected_isin=None
                self.render_inspector_cashflow()
                self.render_inspector_prepayments()
                for selector in ['#bond-title','#bond-facts','#bond-shares','#bond-distribution','#bond-averages','#bond-source']:
                    self.query_one(selector, Static).update('No matching bonds.' if selector == '#bond-title' else '')
            request = self.context['request'] if self.context else vars(args)
            dates = pd.to_datetime(self.debtors.published_date)
            self.query_one('#selection-title', Static).update(f"// SELECTION · {frame['isin'].nunique()} ISINs")
            self.query_one('#selection-meta', Static).update(f"Outstanding ≥ DKK {request['min_outstanding']/1e9:g}bn · {request['segment']} numerator\nPublications {dates.min():%d %b %Y} – {dates.max():%d %b %Y} · ↑↓ to inspect")
            segment = frame['segment'].iloc[0] if not frame.empty else args.segment
            denominator = 'all private + business loans' if request['share_denominator'] == 'all' else 'selected segment only'
            self.message(f"{len(frame)} results · source: {args.source} · cash numerator: {segment} · denominator: {denominator}. Cash balance shares use bond-denominated balances; count shares use loan counts. Dates are publication dates.")
            if frame.attrs.get('prepayment_view'):
                target='Payment '+request['prepayment_payment'] if request.get('prepayment_payment') else 'Amounts across upcoming payment dates'
                self.query_one('#selection-meta',Static).update(f"Outstanding ≥ DKK {request['min_outstanding']/1e9:g}bn · CK93 announcements\n{target} · % of latest outstanding")
                self.message('CK93 announced redemptions · percentages use latest outstanding · weekly snapshots are not added together.')

        def read_filters(self):
            request = argparse.Namespace(**vars(args))
            request.min_outstanding = float(self.query_one('#min-outstanding', Input).value) * 1_000_000
            coupon = self.query_one('#coupon', Input).value.strip()
            maturity = self.query_one('#maturity', Input).value.strip()
            request.coupon = float(coupon.replace(',', '.')) if coupon else None
            request.maturity = int(maturity) if maturity else None
            request.limit = int(self.query_one('#limit', Input).value)
            issuer = self.query_one('#issuer', Select).value
            request.issuer = [] if issuer == 'all' else ['Realkredit Danmark' if issuer == 'RD' else issuer]
            request.segment = self.query_one('#segment', Select).value
            return request

        def sync_controls(self):
            request = self.context['request']
            for name in ['coupon','maturity']:
                self.query_one('#'+name, Input).value = '' if request[name] is None else str(request[name])
            self.query_one('#limit', Input).value = str(request['limit'])
            self.query_one('#min-outstanding', Input).value = str(request['min_outstanding'] / 1_000_000)
            self.query_one('#segment', Select).value = request['segment']
            issuers = request['issuer']
            if not issuers:
                self.query_one('#issuer', Select).value = 'all'
            elif len(issuers) == 1:
                label = next((name for name in ['DLR','Jyske','Nordea','Nykredit','RD'] if name.lower() in issuers[0].lower() or (name == 'RD' and 'realkredit danmark' in issuers[0].lower())), None)
                if label:
                    self.query_one('#issuer', Select).value = label

        def open_cashflow_selection(self, text):
            selected=self.context['selected_isins'] if self.context else []
            measure='total' if re.search(r'\b(total|combined)\b',text.lower()) else 'interest' if re.search(r'\binterest\b',text.lower()) else 'principal'
            if len(selected)==1:
                if self.comparison_open:
                    self.toggle_comparison()
                self.query_one('#inspector-cashflow-measure',Select).value=measure
                self.query_one('#inspector-cashflow',Collapsible).collapsed=False
                self.call_after_refresh(lambda: self.query_one('#inspector-cashflow').scroll_visible(top=True))
                self.ensure_cashflows()
            elif selected:
                self.marked_isins=set(selected)
                self.query_one('#comparison-view',Select).value='cashflow'
                self.query_one('#comparison-cashflow-measure',Select).value=measure
                self.query_one('#comparison-cashflow-period',Select).value='annual' if re.search(r'annual|yearly',text.lower()) else 'payment'
                if not self.comparison_open:
                    self.toggle_comparison()
                self.update_marks()
                self.render_comparison()
            else:
                raise ValueError('Select a bond first, or ask: cashflow 954810.')

        def open_prepayment_selection(self):
            selected=self.context['selected_isins'] if self.context else []
            payment=self.context['request'].get('prepayment_payment') if self.context else None
            if payment:
                self.prepayment_requested.update({'#inspector-prepayment-payment':payment,'#comparison-prepayment-payment':payment})
            if len(selected)==1:
                self.query_one('#inspector-prepayments',Collapsible).collapsed=False
                self.call_after_refresh(lambda:self.query_one('#inspector-prepayments').scroll_visible(top=True))
                self.ensure_prepayments()
                self.render_inspector_prepayments()
            elif selected:
                self.marked_isins=set(selected)
                self.query_one('#comparison-view',Select).value='prepayments'
                if not self.comparison_open:
                    self.toggle_comparison()
                self.update_marks()
                self.render_comparison()

        def set_query_status(self,state,detail):
            self.query_state=state
            self.query_stage=detail
            widget=self.query_one('#query-status',Static)
            widget.tooltip=detail
            if state=='loading':
                self.animate_query_status()
            else:
                color={'success':'#7bd4b0','failed':'#ff8b8b'}.get(state,'#aaaaa4')
                widget.update(Text(f'{state.upper()} · {detail}',style=color))

        def animate_query_status(self):
            if self.query_state=='loading':
                elapsed=monotonic()-self.query_started
                spinner='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'[int(elapsed*5)%10]
                self.query_one('#query-status',Static).update(Text(
                    f'{spinner} RUNNING · {self.query_stage} · {elapsed:.1f}s',style='#efff00'))

        async def run_question(self, text, *, use_llm=True):
            self.busy = True
            self.query_started=monotonic()
            self.set_query_status('loading','Checking your question…')
            try:
                if not text.strip():
                    raise ValueError('Type a question, then press Enter.')
                request = self.read_filters()
                from debitor.queries.cashflow_queries import is_timing_question
                from debitor.queries.prepayment_queries import is_prepayment_question
                prepayment_question=is_prepayment_question(text)
                timing_question=not prepayment_question and is_timing_question(text)
                cashflow_question=not timing_question and not prepayment_question and bool(re.search(r'\bcash\s*flows?\b',text.lower()))
                translated_text=text
                if cashflow_question:
                    if re.search(r'\b(private|business|commercial)\b',text.lower()):
                        raise ValueError('Cashflow XML contains whole-ISIN schedules, not a private/business breakdown.')
                    if re.search(r'\b(?:19|20)\d{2}\b|\b(historical|history|previous|forecast|scenario|between|before|after)\b|\b(last|next)\s+(year|month|quarter)|as of',text.lower()):
                        raise ValueError('Cashflow shows the latest published XML schedule. Historical or custom-date filtering is not implemented; use Annual or Payment dates in comparison.')
                    identifiers=re.findall(r'\bDK[A-Z0-9]{10}\b|\b\d{6,7}\b',text.upper())
                    if identifiers:
                        translated_text='explain '+' '.join(identifiers)
                    elif self.context and self.context['selected_isins']:
                        self.open_cashflow_selection(text)
                        self.question=text
                        self.set_query_status('success','Opened XML cashflows · schedules load separately')
                        return
                    else:
                        raise ValueError('Specify an ISIN/short code, for example cashflow 954810, or select bonds first.')
                handler = run_question
                if use_llm and getattr(args,'llm',False) and not cashflow_question and not timing_question and not prepayment_question:
                    from debitor.queries.codex_queries import run_codex_question
                    handler = run_codex_question
                    self.message('Codex is interpreting your question…')
                    self.set_query_status('loading','Codex is interpreting your question, then querying stored data…')
                else:
                    self.set_query_status('loading','Querying stored bond data…')
                frame, self.context, _ = await asyncio.to_thread(handler, translated_text, self.debtors, request, self.context)
                self.question = text
                self.sync_controls()
                self.render_frame(frame)
                if 'timing_description' in frame.attrs:
                    self.message(frame.attrs['timing_description'])
                if cashflow_question:
                    self.open_cashflow_selection(text)
                if prepayment_question:
                    self.open_prepayment_selection()
                    if frame.attrs.get('prepayment_description'):
                        self.message(frame.attrs['prepayment_description'])
                count=frame['isin'].nunique()
                self.set_query_status('success',f'{count} matching ISINs · {monotonic()-self.query_started:.1f}s' if count else 'No matching bonds · try adjusting your question or filters')
            except ValueError as exc:
                self.message(str(exc))
                self.set_query_status('failed',str(exc))
            except Exception as exc:
                error=f"Query failed ({type(exc).__name__}); check SQL connection and reference mappings."
                self.message(error)
                self.set_query_status('failed',error)
            finally:
                self.busy = False
                if self.query_state=='loading':
                    self.set_query_status('cancelled','Question interrupted · Enter to retry')

        async def apply_current_filters(self):
            if not self.context:
                await self.run_question(self.question, use_llm=False)
                return
            try:
                request = self.read_filters()
                fields = ['coupon','maturity','issuer','segment','limit','min_outstanding']
                frame, self.context, _ = await asyncio.to_thread(apply_filters, {name:getattr(request,name) for name in fields}, self.debtors, request, self.context)
                self.sync_controls()
                self.render_frame(frame)
            except ValueError as exc:
                self.message(str(exc))
            except Exception as exc:
                self.message(f'Filter update failed ({type(exc).__name__}).')

        async def on_input_submitted(self, event: Input.Submitted):
            if not self.busy:
                if event.input.id == 'question':
                    self.run_worker(self.run_question(event.value), group='question', exclusive=True)
                else:
                    await self.apply_current_filters()

        def show_refresh_report(self,report,completion):
            self.query_one('#refresh-summary',Static).update(Text(completion))
            for row in report.to_dict('records'):
                name = row.get('provider',row.get('company','source'))
                feed = ' / '+str(row['document_type']) if 'document_type' in row else ''
                date = ' · '+str(row['published_date']) if row.get('published_date') is not None else ''
                count = ' · '+str(row['records'])+' records' if 'records' in row else ''
                self.query_one(RichLog).write(f"{name}{feed}: {row['status']}{date}{count} · {row.get('detail','')}")
            self.message(completion)

        async def job(self, kind):
            if self.busy:
                return
            self.busy = True
            for button in self.query(Button):
                button.disabled = True
            completion = None
            try:
                if kind == "refresh":
                    if args.source != "sql":
                        raise ValueError("Nasdaq refresh writes to SQL. Start the TUI with --source sql.")
                    from debitor.data.data_loader_sql import fetch_and_process_xml
                    report = await asyncio.to_thread(fetch_and_process_xml, self.progress)
                    from debitor.data.refresh_reports import refresh_summary
                    completion = refresh_summary(report,'Nasdaq')
                    self.show_refresh_report(report,completion)
                elif kind == "sync":
                    count = await asyncio.to_thread(sync_reference, args)
                    self.message(f"Synced {count} issuer reference records to SQL.")
                elif kind == "reference":
                    request = argparse.Namespace(**vars(args))
                    request.provider = self.query_one('#provider', Select).value
                    report = await asyncio.to_thread(refresh_reference_cache, request, self.progress)
                    from debitor.data.refresh_reports import refresh_summary
                    completion = refresh_summary(report,'References')
                    self.show_refresh_report(report,completion)
                self.debtors = await asyncio.to_thread(load_debtors, args)
                if self.cashflows is not None:
                    self.ensure_cashflows(force=True)
                if self.prepayments is not None:
                    self.ensure_prepayments(force=True)
                await self.apply_current_filters()
                if completion:
                    self.message(completion)
            except ValueError as exc:
                self.message(str(exc))
            except Exception as exc:
                self.message(f"Operation failed ({type(exc).__name__}). Existing SQL/cache data retained; check connection and source availability.")
            finally:
                self.busy = False
                for button in self.query(Button):
                    button.disabled = args.source != "sql" and button.id in ["refresh", "sync"]

        def on_button_pressed(self, event: Button.Pressed):
            if event.button.id=='reload-prepayments':
                self.ensure_prepayments(force=True)
                return
            if event.button.id=='reload-cashflows':
                self.ensure_cashflows(force=True)
                return
            if event.button.id in ['mark-all','clear-marks','compare-marked']:
                if event.button.id=='compare-marked':
                    self.toggle_comparison()
                else:
                    self.marked_isins=set(self.display_isins) if event.button.id=='mark-all' else set()
                    self.update_marks()
                return
            if not self.busy and event.button.id == 'apply-filters':
                self.run_worker(self.apply_current_filters(), exclusive=True)
            else:
                self.run_worker(self.job(event.button.id), exclusive=True)

        def action_refresh(self):
            if not self.busy:
                self.run_worker(self.job("refresh"), exclusive=True)

        def action_reload(self):
            if not self.busy:
                self.run_worker(self.job("reload"), exclusive=True)

        def action_export(self):
            if self.frame.empty:
                self.message("No results to export.")
                return
            destination = Path(args.data_dir) / "exports" / f"debitor_{datetime.now():%Y%m%d_%H%M%S}.csv"
            destination.parent.mkdir(parents=True, exist_ok=True)
            self.frame.to_csv(destination, index=False)
            self.message(f"Exported {len(self.frame)} rows to {destination}")

    return DebitorApp()
