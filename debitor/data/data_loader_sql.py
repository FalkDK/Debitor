from functools import cache
from pathlib import Path
from debitor.paths import PROJECT_ROOT
import os
import requests
from datetime import datetime, timedelta
import xml.etree.ElementTree as ET
import pandas as pd
import logging
import enum
from sqlalchemy import create_engine, Column, Integer, String, Date, Float, ForeignKey, Enum, func
from sqlalchemy.orm import Session as SQLSession, declarative_base, relationship

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# SQLAlchemy setup
Base = declarative_base()
def get_database_url():
    """Read deployment configuration without embedding credentials in source."""
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return database_url

    # Support existing local installations without the web application.
    path = PROJECT_ROOT / ".streamlit" / "secrets.toml"
    if path.is_file():
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        with path.open("rb") as handle:
            url = tomllib.load(handle).get("DATABASE_URL")
        if url:
            return url
    raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection URL for SQL mode.")


@cache
def get_engine():
    return create_engine(get_database_url(), pool_pre_ping=True)


def Session():
    return SQLSession(bind=get_engine())


class DocumentType(enum.Enum):
    debtor = 'debtor'
    cashflow = 'cashflow'
    prepayment = 'prepayment'

class XMLDocument(Base):
    __tablename__ = 'xml_documents'
    id = Column(Integer, primary_key=True)
    company = Column(String(255))
    company_short = Column(String(50))
    published_date = Column(Date)
    xml_content = Column(String)
    document_type = Column(Enum(DocumentType))

    debtors = relationship("Debtor", back_populates="xml_document")
    cashflows = relationship("Cashflow", back_populates="xml_document")
    prepayments = relationship("Prepayment", back_populates="xml_document")

class Debtor(Base):
    __tablename__ = 'debtors'
    id = Column(Integer, primary_key=True)
    xml_document_id = Column(Integer, ForeignKey('xml_documents.id'))
    isin = Column(String(50))
    laan_gruppe = Column(String(100))
    restgaeldinterval = Column(Integer)
    restgaeld_obl = Column(Float)
    restgaeld_obl_kontant = Column(Float)
    restgaeld_kontant = Column(Float)
    kontant_rente = Column(Float)
    antal_obl_laan = Column(Integer)
    antal_kontant_laan = Column(Integer)
    fradrags_konto = Column(Float)
    fradrags_konto_laan = Column(Float)

    xml_document = relationship("XMLDocument", back_populates="debtors")

class Cashflow(Base):
    __tablename__ = 'cashflow'
    id = Column(Integer, primary_key=True)
    xml_document_id = Column(Integer, ForeignKey('xml_documents.id'))
    isin = Column(String(50))
    terminsdato = Column(Date)
    afdrag_belob = Column(Float)
    rente_belob = Column(Float)

    xml_document = relationship("XMLDocument", back_populates="cashflows")

class Prepayment(Base):
    __tablename__ = 'prepayments'
    id = Column(Integer, primary_key=True)
    xml_document_id = Column(Integer, ForeignKey('xml_documents.id'))
    isin = Column(String(50))
    termin_dato = Column(Date)
    indfrielses_beloeb = Column(Float)

    xml_document = relationship("XMLDocument", back_populates="prepayments")

# Combined dictionary for company data
company_data = {
    "Jyske Realkredit A/S": {
        "debtor_text": "Data on debtor",
        "cashflow_text": "Cash Flows",
        "prepayment_text": "Prepayments",
        "short_name": "Jyske"
    },
    "Nordea Kredit Realkreditaktieselskab": {
        "debtor_text": "debtor",
        "cashflow_text": "CK 94",
        "prepayment_text": "CK93",
        "short_name": "Nordea"
    },
    "Nykredit Realkredit A/S": {
        "debtor_text": "Debtor distribution",
        "cashflow_text": "CK94",
        "prepayment_text": "Prepayments",
        "short_name": "Nykredit"
    },
    "DLR Kredit A/S": {
        "debtor_text": "Debitormassens sammensætning",
        "cashflow_text": "CK94",
        "prepayment_text": "CK93",
        "short_name": "DLR"
    },
    "Realkredit Danmark A/S": {
        "debtor_text": "Breakdown of debtors",
        "cashflow_text": "Repayments",
        "prepayment_text": "Prepayments",
        "short_name": "RD"
    }
}

def get_news(free_text='', from_date=None, to_date=None, market='', company='', category='', raise_on_error=False,limit=20,start=0):
    """
    Fetch news from the Nasdaq API.

    Args:
        free_text (str): Text to search for in the news.
        from_date (datetime): Start date for the search.
        to_date (datetime): End date for the search.
        market (str): Market to search in.
        company (str): Company to search for.
        category (str): Category of news to search for.

    Returns:
        dict: JSON response from the API, or None if the request failed.
    """
    url = "https://api.news.eu.nasdaq.com/news/query.action"

    params = {
        'type': 'json',
        'showAttachments': 'true',
        'showCnsSpecific': 'true',
        'showCompany': 'true',
        'countResults': 'false',
        'displayLanguage': 'en',
        'freeText': free_text,
        'market': market,
        'company': company,
        'cnscategory': category,
        'fromDate': int(from_date.timestamp() * 1000) if from_date else '',
        'toDate': int(to_date.timestamp() * 1000) if to_date else '',
        'limit': str(limit),
        'start': str(start)
    }

    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        if raise_on_error:
            raise
        logger.error(f"Error fetching news: {e}")
        return None

def process_xml(company, company_short, published_date, xml_content, document_type, raise_on_error=False):
    """
    Process XML content and store it in the database.
    """
    session = Session()
    try:
        existing_doc = session.query(XMLDocument).filter_by(
            company=company,
            published_date=published_date,
            document_type=document_type
        ).first()

        if existing_doc and (document_type!=DocumentType.prepayment or existing_doc.xml_content==xml_content):
            logger.info(f"Document for {company} on {published_date} already exists. Skipping.")
            return False

        if existing_doc:
            # CK93 corrections on the same publication date replace that snapshot.
            session.query(Prepayment).filter_by(xml_document_id=existing_doc.id).delete(synchronize_session=False)
            existing_doc.xml_content=xml_content
            new_doc=existing_doc
        else:
            new_doc = XMLDocument(
                company=company,company_short=company_short,published_date=published_date,
                xml_content=xml_content,document_type=document_type)
            session.add(new_doc)
        session.flush()

        root = ET.fromstring(xml_content)
        expected = {DocumentType.debtor: 'debitormasse', DocumentType.cashflow: 'ydelsesraekke', DocumentType.prepayment: 'ekstraordindfrielse'}[document_type]
        valid_empty_prepayment=document_type==DocumentType.prepayment and root.tag.split('}')[-1]=='ekstraordindfrielser'
        if not root.findall('.//{*}' + expected) and not valid_empty_prepayment:
            raise ValueError(f"XML has no {expected} records; existing data retained.")
        if document_type == DocumentType.debtor:
            for debitormasse in root.findall('.//{*}debitormasse'):
                debtor = Debtor(
                    xml_document_id=new_doc.id,
                    isin=debitormasse.findtext('{*}isin'),
                    laan_gruppe=debitormasse.findtext('{*}laan_gruppe'),
                    restgaeldinterval=int(debitormasse.findtext('{*}restgaeldinterval') or 0)
                )
                D = debitormasse.find('{*}D')
                if D is not None:
                    for child in D:
                        field_name = child.tag.split('}')[-1]
                        if field_name in ['antal_obl_laan', 'antal_kontant_laan']:
                            setattr(debtor, field_name, int(child.text) if child.text is not None else None)
                        else:
                            setattr(debtor, field_name, float(child.text) if child.text is not None else None)
                session.add(debtor)
        elif document_type == DocumentType.cashflow:
            for ydelsesraekke in root.findall('.//{*}ydelsesraekke'):
                isin = ydelsesraekke.findtext('{*}isin')
                for termin in ydelsesraekke.find('{*}terminer').findall('{*}termin'):
                    cashflow = Cashflow(
                        xml_document_id=new_doc.id,
                        isin=isin,
                        terminsdato=datetime.strptime(termin.findtext('{*}terminsdato'), '%Y-%m-%d').date(),
                        afdrag_belob=float(termin.findtext('{*}afdrag_belob')),
                        rente_belob=float(termin.findtext('{*}rente_belob'))
                    )
                    session.add(cashflow)
        elif document_type == DocumentType.prepayment:
            for prepayment in root.findall('.//{*}ekstraordindfrielse'):
                import math
                amount=float(prepayment.findtext('{*}indfrielses_beloeb'))
                if not math.isfinite(amount) or amount<0:
                    raise ValueError('CK93 has a negative or non-finite redemption amount.')
                prep = Prepayment(
                    xml_document_id=new_doc.id,
                    isin=prepayment.findtext('{*}isin'),
                    termin_dato=datetime.strptime(prepayment.findtext('{*}termin_dato'), '%Y-%m-%d').date(),
                    indfrielses_beloeb=amount
                )
                session.add(prep)

        session.commit()
        logger.info(f"Successfully processed and stored {document_type.value} XML for {company} on {published_date}")
        return True
    except Exception as e:
        session.rollback()
        if raise_on_error:
            raise
        logger.error(f"Error processing {document_type.value} XML for {company} on {published_date}: {e}")
        return False
    finally:
        session.close()


def get_recent_cashflow_data():
    session = Session()
    try:
        # Subquery
        subquery = session.query(
            XMLDocument.company,
            func.max(XMLDocument.published_date).label('max_date')
        ).filter(
            XMLDocument.document_type == DocumentType.cashflow
        ).group_by(
            XMLDocument.company
        ).order_by(
            func.max(XMLDocument.published_date).desc()
        ).limit(5).subquery()

        # Main query
        query = session.query(Cashflow, XMLDocument.company, XMLDocument.published_date).join(
            XMLDocument
        ).join(
            subquery,
            (XMLDocument.company == subquery.c.company) &
            (XMLDocument.published_date == subquery.c.max_date)
        ).order_by(
            XMLDocument.published_date.desc()
        )

        # Convert to DataFrame
        df = pd.read_sql(query.statement, session.connection())
        return df
    finally:
        session.close()


def get_prepayment_history():
    """All stored CK93 snapshots; preserve publication coverage for absent ISINs."""
    with Session() as session:
        statement=session.query(Prepayment,XMLDocument.company,XMLDocument.published_date).join(XMLDocument).filter(
            XMLDocument.document_type==DocumentType.prepayment).order_by(XMLDocument.published_date,Prepayment.id)
        frame=pd.read_sql(statement.statement,session.connection())
        documents=session.query(XMLDocument.company,XMLDocument.published_date).filter(
            XMLDocument.document_type==DocumentType.prepayment).distinct().all()
        frame.attrs['publications']=[dict(company=company,published_date=str(date)) for company,date in documents]
        return frame

def get_recent_debtor_data():
    """
    Retrieve debtor data from the most recent document for each of the 5 unique companies.

    Returns:
        pandas.DataFrame: DataFrame containing the debtor data.
    """
    session = Session()
    try:
        # Subquery to get the most recent document for each company
        subquery = session.query(
            XMLDocument.company,
            func.max(XMLDocument.published_date).label('max_date')
        ).filter(
            XMLDocument.document_type == DocumentType.debtor
        ).group_by(
            XMLDocument.company
        ).order_by(
            func.max(XMLDocument.published_date).desc()
        ).limit(5).subquery()

        # Main query to get the debtor data
        query = session.query(Debtor, XMLDocument.company, XMLDocument.published_date).join(
            XMLDocument
        ).join(
            subquery,
            (XMLDocument.company == subquery.c.company) &
            (XMLDocument.published_date == subquery.c.max_date)
        ).order_by(
            XMLDocument.published_date.desc()
        )

        # Convert to DataFrame
        df = pd.read_sql(query.statement, session.connection())
        return df
    finally:
        session.close()

def fetch_prepayment_history(progress=None,days=95,companies=None):
    """Backfill CK93 publication snapshots; latest correction wins within a day."""
    import re
    Base.metadata.create_all(get_engine())
    results=[]
    for company in companies or company_data:
        data=company_data[company]
        result=dict(company=company,document_type='prepayment',published_date=None,status='no_publication',detail='')
        stored=unchanged=0
        failures=[]
        try:
            items=[]
            start=0
            while True:
                news=get_news(company=company,from_date=datetime.now()-timedelta(days=days),
                              to_date=datetime.now(),limit=100,start=start,raise_on_error=True)
                page=(news or {}).get('results',{}).get('item',[])
                items.extend(page)
                if len(page)<100:
                    break
                start+=100
            publications={}
            for item in sorted(items,key=lambda row:pd.to_datetime(row['published'],utc=True)):
                attachments=item.get('attachment',[])
                attachments=[attachments] if isinstance(attachments,dict) else attachments
                text=' '.join([str(item.get('headline','')),str(item.get('title',''))]+[str(a.get('fileName','')) for a in attachments])
                if not re.search(r'CK\s*93|prepayment|early redemption|ekstraordin|indfrielse',text,re.I):
                    continue
                has_xml=any(a.get('mimetype') in ['text/xml','application/xml','application/octet-stream'] for a in attachments)
                # General funding news may mention prepayments without being a CK93 release.
                if not has_xml and not re.search(r'CK\s*93',text,re.I):
                    continue
                date=pd.to_datetime(item['published']).date()
                publications[date]=(item,attachments)
            for date,(_,attachments) in sorted(publications.items()):
                try:
                    attachment=next((a for a in attachments if a.get('mimetype') in ['text/xml','application/xml','application/octet-stream']),None)
                    if not attachment:
                        raise ValueError('No XML attachment')
                    response=requests.get(attachment['attachmentUrl'],timeout=30);response.raise_for_status()
                    changed=process_xml(company,data['short_name'],date,response.text,DocumentType.prepayment,raise_on_error=True)
                    stored+=int(changed);unchanged+=int(not changed)
                    result['published_date']=date
                except Exception as exc:
                    failures.append(f'{date}: {type(exc).__name__}')
                if progress:
                    progress(f"{data['short_name']} CK93 {date}: {stored} stored, {unchanged} unchanged, {len(failures)} failed")
            result['status']='partial' if failures and stored+unchanged else 'error' if failures else 'stored' if stored else 'unchanged' if unchanged else 'no_publication'
            result['detail']=f'{stored} stored; {unchanged} unchanged; {len(failures)} failed. '+'; '.join(failures)
        except Exception as exc:
            result.update(status='error',detail=type(exc).__name__)
        results.append(result)
    return pd.DataFrame(results)


def fetch_and_process_xml(progress=None):
    """Fetch latest publications; report stored/skipped/missing/error per issuer/type."""
    Base.metadata.create_all(get_engine())
    start_date = datetime.now() - timedelta(days=95)
    end_date = datetime.now()
    results = []
    for company, data in company_data.items():
        for doc_type in ['debtor', 'cashflow', 'prepayment']:
            if doc_type=='prepayment':
                results.extend(fetch_prepayment_history(progress=progress,companies=[company]).to_dict('records'))
                continue
            result = dict(company=company, document_type=doc_type, published_date=None)
            if progress:
                progress(f"Fetching {data['short_name']} {doc_type}...")
            try:
                news = get_news(free_text=data[f"{doc_type}_text"], from_date=start_date,
                                to_date=end_date, company=company,
                                market="Main Market, Copenhagen", raise_on_error=True)
                items = (news or {}).get('results', {}).get('item', [])
                if not items:
                    result.update(status="no_publication", detail="No publication in the last 95 days")
                else:
                    newest = max(items, key=lambda item: pd.to_datetime(item['published'], utc=True))
                    published_date = pd.to_datetime(newest['published']).date()
                    result['published_date'] = published_date
                    # A later PDF companion can follow the XML release. Only
                    # consider the newest publication day to avoid stale fallback.
                    attachment = None
                    for candidate in sorted(items, key=lambda item: pd.to_datetime(item['published'], utc=True), reverse=True):
                        if pd.to_datetime(candidate['published']).date() != published_date:
                            continue
                        attachments = candidate.get('attachment', [])
                        if isinstance(attachments, dict):
                            attachments = [attachments]
                        attachment = next((att for att in attachments if att.get('mimetype') in
                                           ['text/xml', 'application/xml', 'application/octet-stream']), None)
                        if attachment:
                            break
                    if not attachment:
                        result.update(status="error", detail="Latest publication day has no XML attachment")
                        results.append(result)
                        if progress:
                            progress(f"{data['short_name']} {doc_type}: error (no XML attachment)")
                        continue
                    response = requests.get(attachment['attachmentUrl'], timeout=30)
                    response.raise_for_status()
                    stored = process_xml(company, data['short_name'], published_date,
                                         response.text, DocumentType[doc_type], raise_on_error=True)
                    result.update(status="stored" if stored else "unchanged", detail="")
            except Exception as exc:
                # Report useful status without exposing connection strings or credentials.
                result.update(status="error", detail=type(exc).__name__)
            results.append(result)
            if progress:
                progress(f"{data['short_name']} {doc_type}: {result['status']}")
    return pd.DataFrame(results)
