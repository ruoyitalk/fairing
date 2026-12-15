"""Local search over public catalogues. Search terms never go to a provider here."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
from functools import lru_cache
import gzip
from hashlib import sha256
import io
import json
import logging
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from urllib.parse import quote, urlencode, urlsplit, urljoin

from bs4 import BeautifulSoup
from opencc import OpenCC
import requests

from . import store
from .selection import SELECTION, STORIES
from .library import HAN, norm

PG = 'gutenberg.pglaf.org'
PC = 'www.peppercarrot.com'
IA = 'archive.org'
FEATURED = ['23950','23863','24032','23850','24138','27166','51828','24264','23962','25128']
ALIASES = {'三国志演义':'三国演义', '水浒传':'水浒', '红楼梦':'石头记'}
AUTHORS = {'Luo, Guanzhong':'罗贯中','Shi, Nai\'an':'施耐庵','Wu, Jingzi':'吴敬梓',
           'Zhang, Yingyu':'张应俞','Liu, Yiqing':'刘义庆','Wu, Jianren':'吴趼人',
           'Shen, Fu':'沈复','Yuan, Mei':'袁枚','Mu, Shiying':'穆时英','Ye, Zi':'叶紫',
           'Cao, Xueqin':'曹雪芹','Lu, Xun':'鲁迅','Pu, Songling':'蒲松龄',
           'Wu, Cheng\'en':'吴承恩','Li, Boyuan':'李伯元','Liu, E':'刘鹗','Zeng, Pu':'曾朴',
           'Zhu, Ziqing':'朱自清','Su, Manshu':'苏曼殊','Wang, Guowei':'王国维'}
LICENSE = re.compile(r'https?://creativecommons\.org/publicdomain/(?:zero|mark)/1\.0/?')
SOURCES = {
    'pg': ('books.csv.gz','https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz'),
    'pepper': ('pepper.html',f'https://{PC}/cn/webcomics/peppercarrot.html'),
    'xkcd': ('xkcd.html','https://xkcd.com/archive/'),
    'ia': ('comics.json','https://archive.org/advancedsearch.php?'+urlencode({
        'q':'collection:comics AND mediatype:texts AND licenseurl:*publicdomain* AND format:"Text PDF" AND year:[1800 TO 1930] AND NOT access-restricted-item:true',
        'rows':3000,'fl[]':['identifier','title','licenseurl','creator','language','downloads','year'],
        'sort[]':'downloads desc','output':'json'},doseq=True))
}
AGENT={'User-Agent':'FairingHomeReader/1.0 (personal reading; https://github.com/ruoyitalk/fairing)'}
SEED=Path(__file__).resolve().parents[1]/'public-reading.sqlite'
converter=OpenCC('t2s')

# A release on Gutenberg is the date of this digital edition, not the first
# publication of the work. Use its subjects without sending titles to a model.
SHELVES = [
    ('反转推理', r'detective|mystery|investigation|crime fiction|murder|suspense'),
    ('群像人生', r'families|family life|villages?|village life|social life and customs.*fiction|brothers and sisters|domestic fiction'),
    ('人物纪实', r'biograph|personal narratives|memoirs|diaries|oral history'),
    ('行业现场', r'working class|labor movement|factories|occupations'),
    ('商业兴衰', r'commerce|economics|business|capitalism'),
    ('科学与社会实验', r'science fiction|utopias|social psychology|popular science'),
    ('文学故事', r'short stories|adventure stories|humorous stories|satire|novels|fiction'),
    ('历史社会', r'history|social conditions|civilization')
]
SUBJECTS = [(label,re.compile(pattern,re.I)) for label,pattern in SHELVES]
SHORT = re.compile(r'short stories|anecdotes|humorous stories|短篇',re.I)


def simplify(s):
    return converter.convert(s) if HAN.search(s) else s


@lru_cache(maxsize=1)
def _tw_converter():
    return OpenCC('tw2s')


def simplified_text(text):
    """Use phrase context for traditional spellings in prose and announcements."""
    return _tw_converter().convert(text) if HAN.search(text) else text


def normalized(s):
    return norm(simplify(s))


def author_name(author):
    return next((v for k,v in AUTHORS.items() if author==k or author.startswith(k+',')),author)


def item(origin,ref,title,author,language,rank,extra=''):
    title=' '.join(str(title).split())[:168]
    author=' '.join(str(author).split())[:120]
    simple=simplify(title)
    if origin=='pg':
        author=author_name(author)
    ident=store.uid(origin+':'+ref)
    alias=ALIASES.get(simple,'')
    return dict(id=ident,origin=origin,ref=ref,title=simple,author=author,language=language,
                kind='book' if origin in ('pg','wiki') else 'comic',rank=rank,exact=norm(simple),
                alias=norm(alias),keywords=normalized(' '.join((simple,author,alias,extra))))


def public(row):
    ref=row['ref']
    origin=row['origin']
    names={'pg':('古腾堡计划','EPUB','https://www.gutenberg.org/ebooks/'+ref),
           'wiki':('维基文库','短篇','https://zh.wikisource.org/zh-hans/'+quote(ref,safe='')),
           'ia':('Internet Archive','PDF','https://archive.org/details/'+ref),
           'pepper':('小辣椒与萝卜头 · CC BY 4.0','CBZ',f'https://{PC}/cn/webcomic/{ref}.html'),
           'xkcd':('xkcd · CC BY-NC 2.5','CBZ','https://xkcd.com/'+ref+'/')}
    source,fmt,url=names[origin]
    details={k:row[k] for k in ('issued','subject','short') if k in row.keys() and row[k]}
    if origin=='pg' and ref in SELECTION:
        details['shortTitle'],details['subject'],details['intro']=SELECTION[ref]
    if origin=='wiki' and row['title'] in STORIES:
        details['subject'],details['intro']=STORIES[row['title']]
    if origin=='pg':
        details['author']=author_name(row['author'])
    return {k:row[k] for k in ('id','kind','title','author','language','origin')} | dict(
        source=source,format=fmt,url=url,shortTitle='') | details


def parse(origin,raw):
    if origin=='pg':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
            csv_data=f.read(45_000_001)
        if len(csv_data)>45_000_000:
            raise ValueError('Oversize catalogue')
        for row in csv.DictReader(io.StringIO(csv_data.decode('utf-8-sig'))):
            ref=row['Text#']
            if row['Type']!='Text' or not ref.isdecimal() or not row['Title']:
                continue
            zh='zh' in row['Language'].split('; ')
            score=100+int(ref) if zh else 200000+int(ref)
            if ref in FEATURED:
                score=FEATURED.index(ref)*3
            entry=item(origin,ref,row['Title'],row['Authors'],'中文' if zh else row['Language'][:16],score)
            issued=row.get('Issued','')
            entry['issued']=issued if re.fullmatch(r'\d{4}-\d\d-\d\d',issued) else ''
            if zh or entry['language']=='en':
                # A broad shelf label such as Biographies should not override
                # a specific subject such as Qing dynasty history.
                tags=row.get('Subjects','')[:1600]
                topic=next((name for name,rx in SUBJECTS if rx.search(tags)), '')
                if not topic:
                    shelves=row.get('Bookshelves','')[:1600]
                    topic=next((name for name,rx in SUBJECTS if rx.search(shelves)), '')
                entry['subject']=SELECTION[ref][1] if ref in SELECTION else topic
                entry['short']=int(bool(SHORT.search(tags)))
                entry['keywords']+=norm(entry['subject']+('短篇' if entry['short'] else ''))
            yield entry
    elif origin=='ia':
        for i,x in enumerate(json.loads(raw)['response']['docs']):
            ref=x['identifier']
            if (not re.fullmatch('[a-zA-Z0-9_.-]{2,120}',ref) or ref.startswith('.') or
                not LICENSE.fullmatch(str(x.get('licenseurl'))) or
                not re.fullmatch(r'18\d\d|19[0-2]\d|1930',str(x.get('year')))):
                continue
            yield item(origin,ref,x['title'],x.get('creator',''),str(x.get('language') or '')[:24],400+i)
    else:
        soup=BeautifulSoup(raw,'html.parser',from_encoding='utf8')
        for a in soup.select('a[href]'):
            title=a.get_text(' ',strip=True)
            if not title:
                continue
            if origin=='pepper':
                m=re.fullmatch(r'https://www\.peppercarrot\.com/cn/webcomic/(ep(\d+)_[-\w]+)\.html',urljoin(SOURCES[origin][1],a['href']))
                if m and re.match('第[0-9]+集',title):
                    yield item(origin,m[1],'小辣椒与萝卜头 · '+title,'David Revoy','中文',
                               int(m[2])*3-2,'peppercarrot 胡椒与胡萝卜')
            elif origin=='xkcd' and re.fullmatch(r'/[0-9]+/',a['href']):
                ref=a['href'][1:-1]
                yield item(origin,ref,'xkcd #'+ref+' · '+title,'Randall Munroe','英文',100000-int(ref))


def ensure():
    store.root().mkdir(parents=True,exist_ok=True)
    path=store.root()/'public-catalogue.sqlite'
    if not path.is_file() and SEED.is_file():
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=store.root(),delete=False) as out:
            with SEED.open('rb') as src:
                shutil.copyfileobj(src,out)
        Path(out.name).replace(path)
    with database(path) as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS editions(id TEXT PRIMARY KEY,origin TEXT,ref TEXT,
                title TEXT,author TEXT,language TEXT,kind TEXT,rank INTEGER,
                exact TEXT,alias TEXT,keywords TEXT);
            CREATE INDEX IF NOT EXISTS market_rank ON editions(rank);
            CREATE INDEX IF NOT EXISTS market_exact ON editions(exact);
            CREATE INDEX IF NOT EXISTS market_alias ON editions(alias);
            CREATE INDEX IF NOT EXISTS market_language ON editions(language,origin,id);
            CREATE TABLE IF NOT EXISTS short_editions AS SELECT * FROM editions WHERE 0;
            CREATE UNIQUE INDEX IF NOT EXISTS short_id ON short_editions(id);
            CREATE VIEW IF NOT EXISTS available_editions AS
                SELECT * FROM editions UNION ALL SELECT * FROM short_editions;
            CREATE TABLE IF NOT EXISTS index_revisions(origin TEXT PRIMARY KEY,digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS updated(origin TEXT PRIMARY KEY,stamp INTEGER);
            CREATE TABLE IF NOT EXISTS book_hints(
                id TEXT PRIMARY KEY,issued TEXT NOT NULL,subject TEXT NOT NULL,short INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS hints_issued ON book_hints(issued DESC,id);
            CREATE INDEX IF NOT EXISTS hints_subject ON book_hints(subject,id);
            CREATE TABLE IF NOT EXISTS checks(
                origin TEXT PRIMARY KEY,checked INTEGER NOT NULL,failed INTEGER NOT NULL);
        """)
        from . import market
        market.setup(c)


@contextmanager
def database(path=None):
    c=sqlite3.connect(path or store.root()/'public-catalogue.sqlite',timeout=25)
    c.row_factory=sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def _hints_ready(c,books=None):
    # A previous reader may have checked the catalogue earlier today without
    # storing the digital release dates and subjects required by this reader.
    if books is None:
        books=c.execute("SELECT count(*) FROM editions WHERE origin='pg'").fetchone()[0]
    return books>0 and books==c.execute('SELECT count(*) FROM book_hints').fetchone()[0]


def install(c,origin,raw):
    # The daily job checks the source even when the publisher updates only weekly.
    # Avoid rebuilding 78k entries when the provider file has not changed.
    digest=sha256(b'topics-v2'+raw).hexdigest()
    current=c.execute('SELECT digest FROM index_revisions WHERE origin=?',(origin,)).fetchone()
    old=c.execute('SELECT count(*) FROM editions WHERE origin=?',(origin,)).fetchone()[0]
    if current and current[0]==digest and old and (origin!='pg' or _hints_ready(c,old)):
        c.execute('INSERT OR REPLACE INTO updated VALUES(?,?)',(origin,int(time.time())))
        return old
    rows=list(parse(origin,raw))
    if len(rows)<max(old*.9,{'pg':5000,'pepper':10,'xkcd':50,'ia':1}[origin]):
        raise ValueError('Incomplete public index')
    if origin=='pg':
        last=c.execute('SELECT max(issued) FROM book_hints').fetchone()[0]
        if last and max(x['issued'] for x in rows)<last:
            raise ValueError('Older public index')
        c.execute('DELETE FROM book_hints')
        c.executemany('INSERT INTO book_hints VALUES(?,?,?,?)',
                      ((r['id'],r['issued'],r.get('subject',''),r.get('short',0)) for r in rows))
    c.execute('DELETE FROM editions WHERE origin=?',(origin,))
    c.executemany('INSERT OR REPLACE INTO editions VALUES(:id,:origin,:ref,:title,:author,:language,:kind,:rank,:exact,:alias,:keywords)',rows)
    c.execute('INSERT OR REPLACE INTO index_revisions VALUES(?,?)',(origin,digest))
    c.execute('INSERT OR REPLACE INTO updated VALUES(?,?)',(origin,int(time.time())))
    return len(rows)


def fetch_index(url):
    raw=bytearray()
    start=time.monotonic()
    # The monthly file can arrive very slowly. A larger wall-clock budget here
    # does not hold up the other feeds or lengthen the per-read timeout.
    limit=300 if url.startswith('https://www.ncl.edu.tw/OpenDataFile/') else 150
    with requests.get(url,stream=True,timeout=(9,35),headers=AGENT,allow_redirects=False) as r:
        if r.status_code!=200:
            raise ValueError('Public catalogue not available')
        for chunk in r.iter_content(16384):
            raw.extend(chunk)
            if len(raw)>15_000_000 or time.monotonic()-start>limit:
                raise ValueError('Oversize or slow index')
    return bytes(raw)


def source_bytes(origin,url):
    try:
        return fetch_index(url)
    except (requests.RequestException,ValueError):
        if origin!='pg':
            raise
        return fetch_index(f'https://{PG}/cache/epub/feeds/pg_catalog.csv.gz')


def prepare(dest):
    """Prepare an offline bundle of public metadata before building an image."""
    from tempfile import TemporaryDirectory
    dest.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest) as temp:
        inputs=Path(temp)
        for origin,(name,url) in SOURCES.items():
            (inputs/name).write_bytes(source_bytes(origin,url))
        build(inputs,inputs/'checked.sqlite')
        for name,_ in SOURCES.values():
            (inputs/name).replace(dest/name)


def checked_today(stamp):
    return bool(stamp and datetime.fromtimestamp(stamp,store.TZ).date().isoformat()==store.today())


def check_source(origin,update):
    """One successful refresh per local day, independent of yesterday's end time."""
    with database() as c:
        row=c.execute('SELECT stamp FROM updated WHERE origin=?',(origin,)).fetchone()
        if row and checked_today(row[0]) and (origin!='pg' or _hints_ready(c)):
            return
    failed=False
    try:
        update()
    except Exception as exc:
        failed=True
        logging.warning('Retained previous %s catalogue (%s)',origin,type(exc).__name__)
    with database() as c:
        c.execute('INSERT OR REPLACE INTO checks VALUES(?,?,?)',(origin,int(time.time()),int(failed)))


def refresh():
    from . import market, sources
    ensure()
    def update(origin,url):
        raw=source_bytes(origin,url)
        with database() as c:
            install(c,origin,raw)
    def files():
        for origin,(_,url) in SOURCES.items():
            check_source(origin,lambda: update(origin,url))
    # One request at a time to each provider group. Each worker uses its own
    # SQLite connection, and only opens a write transaction after parsing.
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks=[pool.submit(files)]
        tasks.append(pool.submit(check_source,'wiki',sources.refresh_shorts))
        tasks.extend(pool.submit(group) for group in market.refresh_groups())
        for task in tasks:
            task.result()


def get(key):
    with database() as c:
        r=c.execute('SELECT * FROM available_editions WHERE id=?',(key,)).fetchone()
    return dict(r) if r else None


def exact_title(row,title):
    key=normalized(title)
    return bool(key) and (key in (row['exact'],row['alias']) or
            row['origin']=='pg' and row['ref'] in SELECTION and normalized(SELECTION[row['ref']][0])==key)


def find(query='',kind='',origin='',offset=0,limit=18,exact=False,language='',recent=False,exclude=()):
    s=normalized(query)
    where=[]
    args=[]
    for col,arg in [('kind',kind),('origin',origin)]:
        if arg:
            where.append(col+'=?')
            args.append(arg)
    if language=='中文':
        where.append("language='中文'")
    elif language=='英文':
        where.append("language IN ('en','eng','英文')")
    if s:
        aliases=[store.uid('pg:'+key) for key,(name,_,_) in SELECTION.items()
                 if (normalized(name)==s if exact else s in normalized(name))]
        if exact:
            where.append('(exact=? OR alias=?)')
            args.extend([s,s])
        else:
            where.append('instr(keywords,?)>0')
            args.append(s)
        if aliases:
            where[-1]='('+where[-1]+' OR id IN ('+','.join('?' for _ in aliases)+'))'
            args.extend(aliases)
    elif query or exact:
        return []
    if recent:
        where.append("issued<>''")
    if exclude and not s:
        where.append('id NOT IN (SELECT value FROM json_each(?))')
        args.append(json.dumps(list(exclude)))
    sql='SELECT * FROM available_editions LEFT JOIN book_hints USING(id)'+(' WHERE '+' AND '.join(where) if where else '')
    if s:
        sql+=' ORDER BY (exact=? OR alias=?) DESC, instr(exact,?)=1 DESC,rank,id'
        args.extend([s,s,s])
    elif recent:
        sql+=' ORDER BY issued DESC,id'
    else:
        sql+=' ORDER BY rank,id'
    with database() as c:
        return [dict(r) for r in c.execute(sql+' LIMIT ? OFFSET ?',(*args,limit,offset))]


def stats():
    return {k:r['total'] for k,r in overview().items() if r['total']}


def overview():
    path=store.root()/'public-catalogue.sqlite'
    if not path.exists():
        return {}
    return _overview(path,path.stat().st_mtime_ns)


@lru_cache(maxsize=4)
def _overview(path,stamp):
    with database(path) as c:
        rows=c.execute("""SELECT e.origin,count(*) AS total,sum(e.language='中文') AS zh,
                      u.stamp FROM available_editions e LEFT JOIN updated u ON u.origin=e.origin
                      GROUP BY e.origin,u.stamp""")
        data={r['origin']:dict(total=r['total'],zh=r['zh'],updated=r['stamp']) for r in rows}
        if 'pg' in data:
            data['pg']['latest']=c.execute('SELECT max(issued) FROM book_hints').fetchone()[0]
        for r in c.execute('SELECT * FROM checks'):
            if r['origin'] in SOURCES or r['origin']=='wiki':
                data.setdefault(r['origin'],dict(total=0,zh=0,updated=0)).update(
                    checked=r['checked'],failed=bool(r['failed']))
        return data


def build(inputs,output):
    import os
    os.environ['READING_DIR']=str(inputs)
    ensure()
    for origin,(name,_) in SOURCES.items():
        with database() as c:
            print(origin,install(c,origin,(inputs/name).read_bytes()))
    (inputs/'public-catalogue.sqlite').replace(output)


if __name__=='__main__':
    if sys.argv[1]=='--prepare':
        prepare(Path(sys.argv[2]))
    else:
        build(Path(sys.argv[1]),Path(sys.argv[2]))
