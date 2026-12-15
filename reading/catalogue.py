"""Local search over public catalogues. Search terms never go to a provider here."""
from contextlib import contextmanager
import csv
import gzip
import io
import json
import logging
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from urllib.parse import urlencode, urlsplit, urljoin

from bs4 import BeautifulSoup
from opencc import OpenCC
import requests

from . import store
from .selection import SELECTION
from functools import lru_cache
from .library import HAN, norm

PG = 'gutenberg.pglaf.org'
PC = 'www.peppercarrot.com'
IA = 'archive.org'
FEATURED = ['23950','23863','24032','23850','24138','27166','51828','24264','23962','25128']
ALIASES = {'三国志演义':'三国演义', '水浒传':'水浒', '红楼梦':'石头记'}
AUTHORS = {'Luo, Guanzhong':'罗贯中','Shi, Nai\'an':'施耐庵','Wu, Jingzi':'吴敬梓',
           'Cao, Xueqin':'曹雪芹','Lu, Xun':'鲁迅','Pu, Songling':'蒲松龄',
           'Wu, Cheng\'en':'吴承恩','Li, Boyuan':'李伯元','Liu, E':'刘鹗','Zeng, Pu':'曾朴'}
LICENSE = re.compile(r'https?://creativecommons\.org/publicdomain/(?:zero|mark)/1\.0/?')
SOURCES = {
    'pg': ('books.csv.gz',f'https://{PG}/cache/epub/feeds/pg_catalog.csv.gz'),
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


def simplify(s):
    return converter.convert(s) if HAN.search(s) else s


def normalized(s):
    return norm(simplify(s))


def item(origin,ref,title,author,language,rank,extra=''):
    title=' '.join(str(title).split())[:168]
    author=' '.join(str(author).split())[:120]
    simple=simplify(title)
    if origin=='pg':
        author=next((v for k,v in AUTHORS.items() if author.startswith(k+',')),author)
    ident=store.uid(origin+':'+ref)
    alias=ALIASES.get(simple,'')
    return dict(id=ident,origin=origin,ref=ref,title=simple,author=author,language=language,
                kind='book' if origin=='pg' else 'comic',rank=rank,exact=norm(simple),
                alias=norm(alias),keywords=normalized(' '.join((simple,author,alias,extra))))


def public(row):
    ref=row['ref']
    origin=row['origin']
    names={'pg':('古腾堡计划','EPUB','https://www.gutenberg.org/ebooks/'+ref),
           'ia':('Internet Archive','PDF','https://archive.org/details/'+ref),
           'pepper':('小辣椒与萝卜头 · CC BY 4.0','CBZ',f'https://{PC}/cn/webcomic/{ref}.html'),
           'xkcd':('xkcd · CC BY-NC 2.5','CBZ','https://xkcd.com/'+ref+'/')}
    source,fmt,url=names[origin]
    return {k:row[k] for k in ('id','kind','title','author','language','origin')} | dict(source=source,format=fmt,url=url,
        shortTitle=SELECTION[ref][0] if origin=='pg' and ref in SELECTION else '')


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
            yield item(origin,ref,row['Title'],row['Authors'],'中文' if zh else row['Language'][:16],score)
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
            CREATE TABLE IF NOT EXISTS updated(origin TEXT PRIMARY KEY,stamp INTEGER);
        """)


@contextmanager
def database(path=None):
    c=sqlite3.connect(path or store.root()/'public-catalogue.sqlite',timeout=25)
    c.row_factory=sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def install(c,origin,raw):
    rows=list(parse(origin,raw))
    if len(rows)<{'pg':5000,'pepper':10,'xkcd':50,'ia':1}[origin]:
        raise ValueError('Incomplete public index')
    c.execute('DELETE FROM editions WHERE origin=?',(origin,))
    c.executemany('INSERT OR REPLACE INTO editions VALUES(:id,:origin,:ref,:title,:author,:language,:kind,:rank,:exact,:alias,:keywords)',rows)
    c.execute('INSERT OR REPLACE INTO updated VALUES(?,?)',(origin,int(time.time())))
    return len(rows)


def fetch_index(url):
    raw=bytearray()
    with requests.get(url,stream=True,timeout=(6,35),headers=AGENT,allow_redirects=False) as r:
        if r.status_code!=200:
            raise ValueError('Public catalogue not available')
        for chunk in r.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>15_000_000:
                raise ValueError('Oversize index')
    return bytes(raw)


def prepare(dest):
    """Prepare an offline bundle of public metadata before building an image."""
    from tempfile import TemporaryDirectory
    dest.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest) as temp:
        inputs=Path(temp)
        for name,url in SOURCES.values():
            (inputs/name).write_bytes(fetch_index(url))
        build(inputs,inputs/'checked.sqlite')
        for name,_ in SOURCES.values():
            (inputs/name).replace(dest/name)


def refresh():
    ensure()
    for origin,(_,url) in SOURCES.items():
        with database() as c:
            row=c.execute('SELECT stamp FROM updated WHERE origin=?',(origin,)).fetchone()
        if row and time.time()-row[0]<(7 if origin=='pg' else 1)*86400:
            continue
        try:
            raw=fetch_index(url)
            with database() as c:
                install(c,origin,raw)
        except Exception as exc:
            logging.warning('Retained previous %s catalogue (%s)',origin,type(exc).__name__)


def get(key):
    with database() as c:
        r=c.execute('SELECT * FROM editions WHERE id=?',(key,)).fetchone()
    return dict(r) if r else None


def find(query='',kind='',origin='',offset=0,limit=18,exact=False,language=''):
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
    sql='SELECT * FROM editions'+(' WHERE '+' AND '.join(where) if where else '')
    if s:
        sql+=' ORDER BY (exact=? OR alias=?) DESC, instr(exact,?)=1 DESC,rank,id'
        args.extend([s,s,s])
    else:
        sql+=' ORDER BY rank,id'
    with database() as c:
        return [dict(r) for r in c.execute(sql+' LIMIT ? OFFSET ?',(*args,limit,offset))]


def stats():
    with database() as c:
        return dict(c.execute('SELECT origin,count(*) FROM editions GROUP BY origin'))


def overview():
    path=store.root()/'public-catalogue.sqlite'
    if not path.exists():
        return {}
    return _overview(path,path.stat().st_mtime_ns)


@lru_cache(maxsize=4)
def _overview(path,stamp):
    with database(path) as c:
        rows=c.execute("""SELECT e.origin,count(*) AS total,sum(e.language='中文') AS zh,
                      u.stamp FROM editions e LEFT JOIN updated u ON u.origin=e.origin
                      GROUP BY e.origin,u.stamp""")
        return {r['origin']:dict(total=r['total'],zh=r['zh'],updated=r['stamp']) for r in rows}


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
