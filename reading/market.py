"""Public book announcements and library lists. No file URLs or private queries.

An announced edition cannot be passed to the downloader. Saving a title is
the only way its metadata enters the household library.
"""
import csv
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
import io
import json
import re
import time
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from . import book_news, catalogue, store
from .catalogue import normalized, simplified_text
from .library import norm

NCL = 'https://data.gov.tw/en/datasets/6730'
HK = 'https://data.gov.hk/sc-data/dataset/hk-lcsd-lib-lib-'
CHAMO = 'https://webcat.hkpl.gov.hk/lib/item?id=chamo:'
BORROWED = 'https://www.hkpl.gov.hk/en/common/attachments/collections/top-100-most-borrowed/'
ARCHIVE = 'https://app.data.gov.hk/v1/historical-archive/'
FICTION = ('https://webcat.hkpl.gov.hk/search/syndication?facet_format=book&facet_item_class=3'
           '&facet_lang=chi&field_1=&match_1=PHRASE&sort=dateNewest&syndication=true'
           '&term_1=%E5%B0%8F%E8%AA%AA&theme=WEB')
PROVIDERS = {
    **book_news.BULLETINS,
    'isbn': ('台湾新书预告', NCL),
    'hk': ('香港公共图书馆 · 新增小说', HK+'newadd'),
    'novels': ('香港公共图书馆 · 小说借阅榜', HK+'top100'),
    'nonfiction': ('香港公共图书馆 · 非小说借阅榜', HK+'top100'),
}
ANNOUNCEMENTS = {name for name, _ in PROVIDERS.values()}
TOP = {'novels':'CALF', 'nonfiction':'CALNF'}
TOPICS = {'小說':'小说', '漫畫書':'漫画', '人文史地':'人文历史', '文學':'文学',
          '社會科學':'社会', '商業與管理':'商业', '心理勵志':'心理', '科學與技術':'科学'}
ISBN_FILE = re.compile(r'https://www\.ncl\.edu\.tw/OpenDataFile/[a-zA-Z0-9]+/[a-f0-9-]{36}')
STORED_FILE = re.compile(r'https://historical-resource-download\.oss-cn-hongkong\.aliyuncs\.com/[0-9a-f]{64}(?:\?[^#]*)?')


def setup(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS notices(
          id TEXT PRIMARY KEY, provider TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
          author TEXT NOT NULL, category TEXT NOT NULL, issued TEXT NOT NULL, ref TEXT NOT NULL,
          publisher TEXT NOT NULL, place INTEGER NOT NULL, loans INTEGER NOT NULL,
          forms TEXT NOT NULL, keywords TEXT NOT NULL, exact TEXT NOT NULL, first_seen TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS notice_edition ON notices(provider,issued DESC,place);
        CREATE INDEX IF NOT EXISTS notice_exact ON notices(exact);
        CREATE TABLE IF NOT EXISTS lists(provider TEXT PRIMARY KEY,version TEXT NOT NULL);
    """)


def clean(text,limit):
    return simplified_text(' '.join(text.split())[:limit])


def entry(provider,ref,title,author,category,issued,*,publisher='',place=0,loans=0,forms=''):
    title=clean(title,160)
    author=clean(author,90)
    publisher=clean(publisher,80)
    # Do not join different volumes, translators' titles, or anonymous editions.
    exact=norm(title)
    if not exact or not ref:
        raise ValueError('Invalid record')
    kind='comic' if category=='漫画' else 'book'
    identity=kind+':'+exact+':'+(norm(author) or ref)
    return dict(id=store.uid('notice:'+provider+':'+identity),provider=provider,
                title=title,author=author,category=category,issued=issued,ref=ref,
                publisher=publisher,place=place,loans=loans,forms=forms,
                kind=kind,
                keywords=normalized(' '.join([title,author,publisher,category,ref])),
                exact=exact,first_seen=store.today())


def rows(raw):
    return csv.DictReader(io.StringIO(raw.decode('utf-8-sig'),newline=''))


def announcements(raw):
    """The national ISBN file records plans, including reissues and multiple formats."""
    merged={}
    for r in rows(raw):
        category=TOPICS.get(r['建議上架分類'])
        if (not category or r['作品語文'] not in ('繁體中文','簡體中文')
                or r['適讀對象'] not in ('成人(一般)','青少年','樂齡')
                or r['分級註記']!='普遍級' or r['資料類型'] not in ('圖書','數位平台電子書')):
            continue
        isbn=re.sub(r'[-\s]','',r['ISBN'])
        issued=r['預訂出版日'][:7]
        if (not re.fullmatch(r'97[89]\d{10}',isbn)
                or not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])',issued)
                or not norm(r['申請書名'])):
            continue
        author=re.sub(r'(?:編著|編寫|編譯|主編|著|作|編|繪)$','',re.split('[;；]',r['作者'])[0].strip())
        form='电子书' if r['資料類型']=='數位平台電子書' else '纸书'
        d=entry('isbn',isbn,r['申請書名'],author,category,issued,publisher=r['出版機構'],forms=form)
        prev=merged.get(d['id'])
        if prev:
            d['forms']='、'.join(sorted(set(prev['forms'].split('、')) | {form}))
            d['keywords']+=prev['ref']
            if prev['issued']>issued:
                d.update(issued=prev['issued'],publisher=prev['publisher'],ref=prev['ref'])
        merged[d['id']]=d
    return list(merged.values())


def borrowed(raw,provider,year):
    listing=[]
    for r in rows(raw):
        if not r['項目'].isdecimal():
            continue
        ref=r['館藏編目號碼']
        if not ref.isdecimal():
            continue
        author=re.sub(r'\s+约?\d{4}[-–].*$','',r['著者'])
        category='小说' if provider=='novels' else '非小说'
        listing.append(entry(provider,ref,r['書名'].split(' = ')[0],author,category,year,
                             place=int(r['項目']),loans=int(r[year+' 年借閱量'].replace(',',''))))
    return listing


def additions(raw):
    listing=[]
    for node in ET.fromstring(raw).findall('./channel/item'):
        match=re.fullmatch(re.escape(CHAMO)+r'(\d+)(?:&theme=WEB)?',node.findtext('link',''))
        title=node.findtext('title','').split(' / ')[0].split(' = ')[0]
        if not match or not norm(title):
            continue
        issued=parsedate_to_datetime(node.findtext('pubDate')).astimezone(store.TZ).date().isoformat()
        listing.append(entry('hk',match[1],title,node.findtext('description',''),'小说',issued))
    return listing


def latest_csv(raw):
    # Only the official dataset's typed file links. No arbitrary links in the feed.
    page=BeautifulSoup(raw,'html.parser',from_encoding='utf8')
    links=[a['href'] for a in page.select('a[href]') if ISBN_FILE.fullmatch(a['href'])]
    if not links:
        raise ValueError('No published ISBN file')
    return links[-1]


def latest_year(raw):
    found=re.findall(re.escape(BORROWED)+r'(20\d\d)/CALF\.csv',raw.decode('utf8'))
    if not found:
        raise ValueError('No borrowing report')
    return max(found)


def report(provider,year):
    # Prefer the original public CSV. DATA.GOV.HK also publishes archived
    # snapshots of these annual reports up to yesterday.
    url=BORROWED+year+'/'+TOP[provider]+'.csv'
    try:
        direct=borrowed(catalogue.fetch_index(url),provider,year)
        if len(direct)==100:
            return direct
    except (ValueError,KeyError,csv.Error,requests.RequestException):
        pass
    end=date.fromisoformat(store.today())-timedelta(days=1)
    query=urlencode(dict(url=url,start=str(int(year)+1)+'0101',end=end.strftime('%Y%m%d')))
    versions=json.loads(catalogue.fetch_index(ARCHIVE+'list-file-versions?'+query))
    stamp=max(versions['timestamps'])
    if not re.fullmatch(r'\d{8}-\d{4}',stamp):
        raise ValueError('Invalid publication time')
    request=ARCHIVE+'get-file?'+urlencode(dict(url=url,time=stamp))
    with requests.get(request,headers=catalogue.AGENT,allow_redirects=False,
                      timeout=(6,15),stream=True) as response:
        link=response.headers.get('Location','')
        if response.status_code!=302 or not STORED_FILE.fullmatch(link):
            raise ValueError('Invalid open-data download')
    return borrowed(catalogue.fetch_index(link),provider,year)


def install(provider,version,records):
    # Never replace the last usable copy with a block page or a broken CSV.
    minimum={'isbn':100,'novels':90,'nonfiction':90,'hk':1,'fudan':3,'writer':3,'scnu':1,'zsit':3,'fjnu':3}[provider]
    if records is not None:
        if len({r['id'] for r in records})<minimum or any(x['provider']!=provider for x in records):
            raise ValueError('Incomplete list')
        if provider in TOP and (len({r['id'] for r in records})!=len(records) or
                                sorted(r['place'] for r in records)!=list(range(1,101))):
            raise ValueError('Incomplete chart')
    with catalogue.database() as c:
        c.execute('BEGIN IMMEDIATE')
        if records is None and not c.execute(
                'SELECT 1 FROM notices JOIN lists USING(provider) WHERE provider=? AND version=?',
                (provider,version)).fetchone():
            raise ValueError('Missing cached list')
        if records is not None:
            if provider in TOP:
                c.execute("""DELETE FROM notices WHERE provider=? AND id NOT IN
                            (SELECT value FROM json_each(?))""",
                          (provider,json.dumps([r['id'] for r in records])))
            c.executemany("""INSERT INTO notices VALUES(
                :id,:provider,:kind,:title,:author,:category,:issued,:ref,
                :publisher,:place,:loans,:forms,:keywords,:exact,:first_seen)
                ON CONFLICT(id) DO UPDATE SET issued=excluded.issued,ref=excluded.ref,
                publisher=excluded.publisher,forms=excluded.forms,keywords=excluded.keywords,
                category=excluded.category,place=excluded.place,loans=excluded.loans
                WHERE excluded.issued>=notices.issued""",records)
            c.execute('INSERT OR REPLACE INTO lists VALUES(?,?)',(provider,version))
        c.execute('INSERT OR REPLACE INTO updated VALUES(?,?)',(provider,int(time.time())))


def refresh_groups():
    # One check of each index. Unchanged monthly and annual files need no transfer.
    with catalogue.database() as c:
        versions=dict(c.execute('''SELECT provider,version FROM lists
                                   WHERE EXISTS (SELECT 1 FROM notices WHERE notices.provider=lists.provider)'''))
    def monthly():
        link=latest_csv(catalogue.fetch_index(NCL))
        version=link.rsplit('/',1)[-1]
        records=None if versions.get('isbn')==version else announcements(catalogue.fetch_index(link))
        install('isbn',version,records)
    def library():
        install('hk','rss',additions(catalogue.fetch_index(FICTION)))
    year=None
    def top(provider):
        nonlocal year
        if year is None:
            year=latest_year(catalogue.fetch_index(HK+'top100'))
        if year<versions.get(provider,''):
            raise ValueError('Older list')
        install(provider,year,None if versions.get(provider)==year else report(provider,year))
    def bulletins():
        for provider in book_news.BULLETINS:
            catalogue.check_source(provider,lambda:book_news.update(provider,versions.get(provider,'')))
    def hk():
        catalogue.check_source('hk',library)
        for provider in TOP:
            catalogue.check_source(provider,lambda:top(provider))
    return [lambda:catalogue.check_source('isbn',monthly),hk,bulletins]


def overview():
    if not (store.root()/'public-catalogue.sqlite').is_file():
        return {}
    with catalogue.database() as c:
        counts=dict(c.execute('SELECT provider,count(*) FROM notices GROUP BY provider'))
        stamps=dict(c.execute('SELECT * FROM updated'))
        versions=dict(c.execute('SELECT provider,version FROM lists'))
        checks={r['origin']:dict(r) for r in c.execute('SELECT * FROM checks')}
    return {key:dict(name=name,url=url,total=counts.get(key,0),updated=stamps.get(key),
                     checked=checks.get(key,{}).get('checked'),
                     year=versions.get(key,'') if key in TOP else '',
                     failed=bool(checks.get(key,{}).get('failed')))
            for key,(name,url) in PROVIDERS.items()}


def public(row):
    provider=row['provider']
    name,url=PROVIDERS[provider]
    if provider in ('writer','scnu'):
        url=(book_news.WRITER if provider=='writer' else book_news.SCNU)+row['ref']
    elif provider in book_news.ACCESSIONS:
        url=book_news.ACCESSIONS[provider]+row['ref'].partition('#')[0]
    elif provider in TOP or provider=='hk':
        url=CHAMO+row['ref']
    return {k:row[k] for k in ('id','title','kind','author','category','provider','issued',
                              'publisher','place','loans','forms')} | dict(
        source=name,url=url,notice=True,fmt='wanted',language='中文',firstSeen=row['first_seen'],
        isbn=row['ref'] if provider in ('isbn','fudan') else '')


def get(key):
    with catalogue.database() as c:
        row=c.execute('SELECT * FROM notices WHERE id=?',(key,)).fetchone()
    return public(row) if row else None


def find(query='',view='',kind='',offset=0,limit=18,category='',exclude=()):
    where=[]
    args=[]
    if kind:
        where.append('kind=?')
        args.append(kind)
    if view=='mainland':
        where.append("provider IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(list(book_news.BULLETINS)))
    elif view:
        where.append('provider=?')
        args.append(view)
    if view in ('isbn','mainland') and category:
        where.append('category=?')
        args.append(category)
    if exclude and not query:
        where.append('id NOT IN (SELECT value FROM json_each(?))')
        args.append(json.dumps(list(exclude)))
    q=normalized(simplified_text(query))
    if q:
        where.append('instr(keywords,?)>0')
        args.append(q)
    elif query or not view:
        return []
    sql='SELECT * FROM notices WHERE ' + ' AND '.join(where)
    if q:
        order='(exact=?) DESC, instr(exact,?)=1 DESC,'
        args.extend([q,q])
    else:
        order=''
    if view in TOP:
        order+='place,id'
    elif view=='isbn':
        # Current month first, upcoming titles after it, then older lists.
        order+="""(issued<?),abs((substr(issued,1,4)-?)*12+substr(issued,6,2)-?),
                  (title GLOB '*第[2-9]册*' OR title GLOB '*第[0-9][0-9]*册*'),
                  category NOT IN ('小说','文学','社会'),id"""
        month=store.today()[:7]
        args.extend([month,int(month[:4]),int(month[5:])])
    else:
        order+='issued DESC,id'
    with catalogue.database() as c:
        return [public(r) for r in c.execute(sql+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,limit,offset))]
