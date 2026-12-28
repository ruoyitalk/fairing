"""Fetch only configured public origins. Never forward login state to a source."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
from urllib.parse import urlparse, urljoin, quote, unquote
import unicodedata

from bs4 import BeautifulSoup
import feedparser
import requests

from fairing.config import Config
from . import store, catalogue
from .library import norm, HAN
from .previews import byline
from .ranking import BLOCK

PAPER = 'www.thepaper.cn'
WIKI = 'zh.wikisource.org'
CATALOG = 'openlibrary.org'
CHANNELS = {'澎湃人物':'25427', '镜相':'35570', '思想市场':'25483'}
# Titles with a known single-page text. Collections and tables of contents
# are never described as a complete, locally readable book.
SHORTS = {'狂人日记':'狂人日記','孔乙己':'孔乙己','一件小事':'一件小事','故乡':'故鄉',
          '明天':'明天','阿Q正传':'阿Q正傳','药':'藥','社戏':'社戲','祝福':'祝福'}
PUBLISHERS = {
    '少数派':{'sspai.com'},'触乐':{'www.chuapp.com','chuapp.com'},
    '钛媒体':{'www.tmtpost.com','tmtpost.com'},'豆瓣书评':{'book.douban.com','www.douban.com'},
    'Psyche':{'psyche.co'},'Aeon':{'aeon.co'},'The Marginalian':{'www.themarginalian.org'},
    'JSTOR Daily':{'daily.jstor.org'},'Literary Hub':{'lithub.com'},
    'Farnam Street':{'fs.blog'},'SAPIENS':{'www.sapiens.org','sapiens.org'},
    'Matt Stoller (BIG)':{'www.thebignewsletter.com','mattstoller.substack.com'},
    'One Useful Thing':{'www.oneusefulthing.org','oneusefulthing.substack.com'},
    'Longreads':{'longreads.com','www.longreads.com'}}
PUBLISHERS.update({k:{PAPER} for k in CHANNELS})


class ResponseTooLarge(ValueError):
    """A persistent size limit, distinct from network failure."""


def fetch(url, hosts, params=None, *, publisher=None, illustration=False):
    byte_limit=6_000_000 if illustration else 4_000_000
    headers={'User-Agent':'FairingHomeReader/1.0 (personal reading; https://github.com/ruoyitalk/fairing)'}
    if publisher is not None:
        # Public CDN subrequests can require the referring publisher origin.
        # Never include the article path, reader URL, cookies or query strings.
        if publisher not in hosts or not any(publisher in names for names in PUBLISHERS.values()):
            raise ValueError('Unapproved publisher')
        headers['Referer']='https://'+publisher+'/'
    for _ in range(3):
        u=urlparse(url)
        if u.scheme!='https' or u.netloc not in hosts:
            raise ValueError('Unapproved host')
        with requests.get(url,params=params,timeout=(4,9),allow_redirects=False,stream=True,
                          headers=headers) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location'])
                params=None
                continue
            r.raise_for_status()
            data=bytearray()
            for chunk in r.iter_content(32768):
                data.extend(chunk)
                if len(data)>byte_limit:
                    raise ResponseTooLarge('Response too large')
            return bytes(data)
    raise ValueError('Redirect loop')


def clean(s):
    return re.sub(r'\s+', ' ', s).strip()


def paper_entries(raw):
    soup=BeautifulSoup(raw,'html.parser',from_encoding='utf-8')
    found={}
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            data=json.loads(node.string or '')
        except ValueError:
            continue
        def visit(d):
            if isinstance(d,dict):
                url=d.get('url','')
                if isinstance(url,str) and re.fullmatch('https://www[.]thepaper[.]cn/newsDetail_forward_[0-9]+',url) and d.get('name'):
                    found[url]=(clean(d['name']),str(d.get('datePublished',''))[:10])
                for child in d.values():
                    visit(child)
            elif isinstance(d,list):
                for child in d:
                    visit(child)
        visit(data)
    for link in soup.select('a[href*="newsDetail_forward_"]'):
        u=urljoin('https://www.thepaper.cn/',link['href'])
        title=clean(link.get_text(' ',strip=True))
        if len(title)>=8 and urlparse(u).netloc==PAPER:
            found.setdefault(u,(title,''))
    return [(url,*val) for url,val in found.items()]


def credit(value, source=''):
    if isinstance(value,dict):
        if value.get('@type') not in (None,'Person'):
            return ''
        value=value.get('name')
    if isinstance(value,list):
        return '；'.join(dict.fromkeys(name for x in value[:4] if (name:=credit(x,source))))[:140]
    if not isinstance(value,str):
        return ''
    name=byline(re.sub(r'^(?:by\s+|作者[：: ]+|文[：:｜丨/ ]+)','',value.strip(),flags=re.I))
    if not name or norm(name)==norm(source) or re.search(r"^(?:editor|editors|staff|editorial team|the editors|编辑部|佚名|匿名)$",name,re.I):
        return ''
    return name


def attributed(front, source):
    for line in (front or '').splitlines()[:6]:
        m=re.fullmatch(r'(?:by\s+|作者[：: ]+|撰文[：:｜丨/ ]+|文[：:｜丨/ ]+)([^。！？!?<>]{2,50})',line.strip(),re.I)
        if not m:
            continue
        if line.strip().lower().startswith('by '):
            names=m[1].split()
            if not 1<len(names)<=6 or any(
                    not (part[:1].isupper() or part in ('de','van','von','and','del'))
                    or not re.fullmatch(r"[\w’'\-]+(?:\.)?",part)
                    for part in names) or len(names[-1])<2 or names[-1].endswith('.'):
                continue
        if name:=credit(m[1],source):
            return name
    return ''


def attribute(items):
    for x in items:
        if x.get('kind')=='article' and not x.get('author'):
            x['author']=attributed(x.get('excerpt'),x.get('source',''))


def article_author(soup,source):
    for script in soup.select('script[type="application/ld+json"]')[:8]:
        raw=script.string or ''
        if len(raw)>200_000:
            continue
        try:
            data=json.loads(raw)
        except (ValueError,RecursionError):
            continue
        entries=data if isinstance(data,list) else [data]
        if isinstance(data,dict) and isinstance(data.get('@graph'),list):
            entries=entries+data['@graph']
        for x in entries:
            if not isinstance(x,dict) or x.get('@type') not in ('Article','NewsArticle','BlogPosting','Report','ScholarlyArticle'):
                continue
            if name:=credit(x.get('author'),source):
                return name
    for node in soup.select('meta[name="author"],meta[property="article:author"],article [rel="author"],article [itemprop="author"]')[:6]:
        if name:=credit(node.get('content') or node.get_text(' ',strip=True),source):
            return name
    return ''


def extract(raw, host, *, layout=None, attribution=None, source=''):
    soup=BeautifulSoup(raw,'html.parser',from_encoding='utf-8')
    if attribution is not None:
        attribution.append(article_author(soup,source))
    for node in soup.select('script,style,nav,form,aside,footer,iframe,button,noscript,.mw-editsection,.noprint,.references,.sidebar,.copyright,.licenseContainer'):
        node.decompose()
    if host==WIKI:
        # The first parser output may be a hidden sister-project link.
        area=max(soup.select('.mw-parser-output'),key=lambda n:len(n.find_all('p')),default=None)
    elif host==PAPER:
        area=soup.select_one('[class*="cententWrap"],[class*="contentdetail"],[class*="newscontent"],[class*="index_centent"],[class*="news_content"]')
        if not area:
            ps=soup.find_all('p')
            area=max((p.parent for p in ps),key=lambda el:len(el.find_all('p')),default=None)
    else:
        # Payload's article-first selection, restricted to plain local text.
        area=soup.select_one('#link-report, .review-content, .article-content, .entry-content, .post-content, .article-body, .article_content, .post__content, article, main')
    if area is None:
        return ''
    lines=[]
    for tag in area.find_all(['p','h2','h3','blockquote']):
        if tag.find('p'):
            continue
        text=clean(tag.get_text('',strip=False))
        if text and not re.match('^(责任编辑|校对[：:]|未经授权|本文来自|原标题|版权声明|特别声明|订阅我们|举报|赞赏|参考资料)',text):
            lines.append(text)
            if layout is not None:
                layout.append(tag)
    body='\n\n'.join(lines)
    if re.search('付费阅读|购买后阅读|订阅后阅读|登录后查看全文|解锁全文|订阅解锁|仅对会员|本文为付费|Subscribe to keep reading',body,re.I):
        return ''
    if len(lines)<4 or len(body)<(450 if host==WIKI else 850):
        return ''
    if layout is not None:
        layout.append(area)
    return body[:380000] if len(body)<=380000 else ''


def entry_list(source, url):
    hosts=PUBLISHERS[source]
    raw=fetch(url,hosts)
    if source in CHANNELS:
        return paper_entries(raw)
    entries=[]
    for item in feedparser.parse(raw).entries:
        link=item.get('link','').replace('http://','https://',1).split('#')[0]
        if urlparse(link).netloc not in hosts:
            continue
        date=item.get('published_parsed') or item.get('updated_parsed')
        day=datetime(*date[:3]).date().isoformat() if date else ''
        entries.append((link,clean(item.get('title','')),day,credit(item.get('authors') or item.get('author'),source)))
    return entries


def collect(pair):
    source,url=pair
    n=0
    try:
        entries=entry_list(source,url)
        result='已检查' if entries else '暂无条目'
        checked=0
        for link,title,day,*authors in entries[:12]:
            if not title or BLOCK.search(title) or '/videos/' in link:
                continue
            ident=store.uid(link)
            with store.db() as c:
                if c.execute('SELECT 1 FROM works WHERE id=?',(ident,)).fetchone():
                    continue
            if checked>=(5 if source in CHANNELS else 2):
                break
            checked+=1
            if source=='Longreads':
                # Many of these posts are referral blurbs with no original text.
                continue
            try:
                meta=[]
                body=extract(fetch(link,PUBLISHERS[source]),urlparse(link).netloc,attribution=meta,source=source)
            except (ValueError,requests.RequestException):
                continue
            if not body:
                continue
            with store.db() as c:
                store.upsert(c,dict(id=ident,title=title[:145],kind='article',fmt='text',
                         author=next((a for a in meta+authors if a),None) or attributed(body,source),
                         day=day or store.today(),source=source,url=link,body=body,excerpt=body[:1500]))
            n+=1
    except Exception as exc:
        result='稍后重试'
    with store.db() as c:
        c.execute('INSERT OR REPLACE INTO sources VALUES(?,?,?,?)',(source,store.today(),n,result))
    return n


def sync():
    sources=[(k,'https://www.thepaper.cn/list_'+num) for k,num in CHANNELS.items()]
    sources+=[(s.name,s.url) for s in Config().rss_sources if s.enabled and s.name in PUBLISHERS
              and s.information_class=='public' and s.digest_tier and s.name!='Longreads']
    with ThreadPoolExecutor(max_workers=4) as pool:
        return sum(pool.map(collect,sources))


def wiki_item(title,slug):
    url='https://'+WIKI+'/zh-hans/'+quote(slug,safe='')
    return dict(id=store.uid('wikisource:'+norm(slug)),source='维基文库',kind='book',fmt='listing',
                author='鲁迅' if slug in SHORTS.values() else '',title=title,url=url)


COLLECTIONS={'吶喊':'鲁迅','彷徨':'鲁迅','朝花夕拾':'鲁迅','背影_(散文集)':'朱自清',
             '商市街':'萧红','Author:郁達夫':'郁达夫','Author:夏丏尊':'夏丏尊'}
SECTIONS={'Author:郁達夫':{'小说','散文'},'Author:夏丏尊':{'文'}}


def short_entries(raw,volume):
    author=COLLECTIONS[volume]
    soup=BeautifulSoup(raw,'html.parser',from_encoding='utf8')
    lists=soup.select('.mw-parser-output ul')
    name=volume.split('_')[0].removeprefix('Author:')
    if not lists or not soup.title or catalogue.normalized(name) not in catalogue.normalized(soup.title.get_text()):
        raise ValueError('Missing contents')
    selector='li > a[href^="/wiki/"]'
    if volume in SECTIONS or volume=='商市街':
        # The author pages also link to translations, verse and other writers.
        contents=[]
        for node in lists:
            h=node.find_previous(['h2','h3'])
            if not h or node.find_parent('ul'):
                continue
            heading=catalogue.simplify(h.get('id',''))
            if (volume=='商市街' and re.fullmatch(r'第[一二三四五六七八九十至]+篇',heading)
                    or heading in SECTIONS.get(volume,())):
                contents.extend(node.select(selector))
    else:
        contents=max((n.select(selector) for n in lists),key=len)
    result=[]
    for link in contents:
        slug=unquote(link['href'][6:]).replace('_',' ')
        title=catalogue.simplify(link.get_text(strip=True))
        if (len(slug)>80 or re.search(r'[/#?:\\\x00-\x1f]',slug)
                or title in ('后记','小引','自序') or title.endswith(('》序','》后记'))
                or not title or catalogue.normalized(slug.split(' (')[0])!=norm(title)):
            continue
        d=catalogue.item('wiki',slug,title,author,'中文',30+len(result),name+' 短篇')
        d['id']=wiki_item(title,slug)['id']
        result.append(d)
    minimum={'商市街':35,'Author:郁達夫':12,'Author:夏丏尊':4}.get(volume,5)
    if not minimum<=len(result)<=65:
        raise ValueError('Invalid contents')
    return result


def refresh_shorts():
    # Index tables of contents only. Fetch and verify text after a request.
    import time
    editions=[]
    missed=[]
    for volume in COLLECTIONS:
        try:
            raw=fetch('https://'+WIKI+'/wiki/'+quote(volume,safe=''),{WIKI})
            editions.extend(short_entries(raw,volume))
        except (requests.RequestException,ValueError):
            missed.append(volume)
    with catalogue.database() as c:
        # Older reader versions only understand four edition origins.
        # A failed contents page must not remove last week's entries.
        if not missed:
            c.execute("DELETE FROM short_editions")
        c.executemany("""INSERT OR REPLACE INTO short_editions VALUES(
            :id,:origin,:ref,:title,:author,:language,:kind,:rank,:exact,:alias,:keywords)""",editions)
        if not missed:
            c.execute("INSERT OR REPLACE INTO updated VALUES('wiki',?)",(int(time.time()),))
    if missed:
        raise ValueError('Incomplete short story catalogue')


def seed():
    with store.db() as c:
        for title,slug in SHORTS.items():
            item=wiki_item(title,slug)
            if not c.execute('SELECT 1 FROM works WHERE id=?',(item['id'],)).fetchone():
                store.upsert(c,item)


def acquire(key):
    row=store.one(key)
    if row['fmt']=='text':
        return True
    if row['source']!='维基文库' or row['fmt']!='listing':
        return False
    body=extract(fetch(row['url'],{WIKI}),WIKI)
    if not body:
        return False
    with store.db() as c:
        c.execute("UPDATE works SET fmt='text',body=?,excerpt=?,day=? WHERE id=?",
                  (body,body[:1500],store.today(),key))
        c.execute("UPDATE state SET want=0 WHERE work=?",(key,))
    return True


def lookup(q):
    """Public title lookup is explicit. Personal state is never part of the query."""
    def wiki():
        raw=json.loads(fetch('https://'+WIKI+'/w/api.php',{WIKI},
            dict(action='query',format='json',list='search',srsearch=q,srlimit=12,srnamespace=0)))
        return [wiki_item(x['title'],x['title']) for x in raw['query']['search']
                if not re.search(r'[/#:]|目录|全集|作品列表',x['title'])][:6]
    def catalog():
        raw=json.loads(fetch('https://'+CATALOG+'/search.json',{CATALOG},
                      dict(title=q,limit=8,fields='key,title,author_name')))
        out=[]
        for doc in raw['docs']:
            if norm(q) not in norm(doc['title']) or not re.fullmatch('/works/OL[0-9]+W',doc['key']):
                continue
            out.append(dict(id=store.uid(doc['key']),kind='book',fmt='wanted',source='Open Library',
                            title=doc['title'][:130],author=', '.join(doc.get('author_name',[]))[:70],
                            url='https://openlibrary.org'+doc['key']))
        return out
    items=[]
    failures=0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for task in [pool.submit(wiki),pool.submit(catalog)]:
            try:
                items+=task.result()
            except (requests.RequestException,ValueError,KeyError,TypeError):
                failures+=1
    with store.db() as c:
        for item in items:
            if not c.execute("SELECT 1 FROM works WHERE id=?",(item['id'],)).fetchone():
                store.upsert(c,item)
    return {'ids':[i['id'] for i in items],'failed':failures}
