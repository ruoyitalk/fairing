"""Fetch only configured public origins. Never forward login state to a source."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
from urllib.parse import urlparse, urljoin, quote
import unicodedata

from bs4 import BeautifulSoup
import feedparser
import requests

from fairing.config import Config
from . import store
from .library import norm, HAN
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


def fetch(url, hosts, params=None):
    for _ in range(3):
        u=urlparse(url)
        if u.scheme!='https' or u.netloc not in hosts:
            raise ValueError('Unapproved host')
        with requests.get(url,params=params,timeout=(4,9),allow_redirects=False,stream=True,
                          headers={'User-Agent':'FairingHomeReader/1.0 (personal reading; https://github.com/ruoyitalk/fairing)'}) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location'])
                params=None
                continue
            r.raise_for_status()
            data=bytearray()
            for chunk in r.iter_content(32768):
                data.extend(chunk)
                if len(data)>4_000_000:
                    raise ValueError('Response too large')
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


def extract(raw, host):
    soup=BeautifulSoup(raw,'html.parser',from_encoding='utf-8')
    for node in soup.select('script,style,nav,form,aside,footer,iframe,button,noscript,.mw-editsection,.noprint,.references,.sidebar,.copyright,.licenseContainer'):
        node.decompose()
    if host==WIKI:
        area=soup.select_one('.mw-parser-output')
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
    body='\n\n'.join(lines)
    if re.search('付费阅读|购买后阅读|订阅后阅读|登录后查看全文|解锁全文|订阅解锁|仅对会员|本文为付费|Subscribe to keep reading',body,re.I):
        return ''
    if len(lines)<4 or len(body)<(450 if host==WIKI else 850):
        return ''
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
        entries.append((link,clean(item.get('title','')),day))
    return entries


def collect(pair):
    source,url=pair
    n=0
    try:
        entries=entry_list(source,url)
        result='已检查' if entries else '暂无条目'
        checked=0
        for link,title,day in entries[:12]:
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
                body=extract(fetch(link,PUBLISHERS[source]),urlparse(link).netloc)
            except (ValueError,requests.RequestException):
                continue
            if not body:
                continue
            with store.db() as c:
                store.upsert(c,dict(id=ident,title=title[:145],kind='article',fmt='text',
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
