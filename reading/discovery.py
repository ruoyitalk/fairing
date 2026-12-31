"""One reader projection for discovery, person credits, editions and series."""
import base64
import json
from functools import lru_cache
import re
import time

from fastapi import HTTPException
import requests
from bs4 import BeautifulSoup

from . import catalogue, market, store, ratings
from .selection import SELECTION

# Public Gutenberg editions -> verified Open Library works. Fetch the changing
# work average on demand. Never present these as an edition's own votes.
OPEN_WORKS = {
    '43':'OL24156W', '120':'OL24034W', '1342':'OL66554W', '84':'OL450063W',
    '23950':'OL1961811W', '11':'OL138052W', '1661':'OL262421W', '514':'OL29983W',
    '24264':'OL11675949W', '23962':'OL3593545W', '863':'OL472715W', '45':'OL77746W',
    '74':'OL53919W', '1952':'OL2772007W', '2852':'OL262454W', '730':'OL8193478W',
    '1184':'OL36287W', '103':'OL1100007W', '23863':'OL8599313W',
}

PEPPER = '小辣椒与萝卜头'
PITCH = '小女巫小辣椒和猫咪萝卜头带你闯进魔法世界。一次普通的配药实验，常会变成一场意外的冒险。'
NAMES = {
    'Stevenson, Robert Louis': '罗伯特·路易斯·史蒂文森',
    'Austen, Jane': '简·奥斯汀', 'Doyle, Arthur Conan': '阿瑟·柯南·道尔',
    'Christie, Agatha':'阿加莎·克里斯蒂', 'Gilman, Charlotte Perkins':'夏洛特·珀金斯·吉尔曼',
    'Twain, Mark':'马克·吐温', 'Alcott, Louisa May':'路易莎·梅·奥尔科特',
}
# Match the actual byline (including dates), never a fuzzy display name.
PORTRAITS = {
    'Stevenson, Robert Louis, 1850-1894':'stevenson.jpg',
    'Doyle, Arthur Conan, 1859-1930':'doyle.png',
    'Twain, Mark, 1835-1910':'twain.jpg',
    'Austen, Jane, 1775-1817':'austen.jpg',
    '鲁迅':'luxun.jpg',
}
MOTIFS = {store.uid('pg:'+ref):slug for ref,slug in
          [('43','jekyll'),('120','treasure'),('421','kidnap')]}
BIOS = {
    'David Revoy':'法国漫画家、插画师。《小辣椒与萝卜头》的作者和绘者，作品有多种语言版本。',
    '罗贯中':'元末明初小说家。《三国演义》将三国历史、传说和民间故事写成章回小说。',
    '吴晓波':'财经作家，长期关注中国经济改革、企业史和企业家的选择。',
    '罗伯特·路易斯·史蒂文森':'苏格兰小说家。冒险小说《金银岛》和哥特小说《化身博士》都出自他笔下。',
    '鲁迅':'作家、翻译家。代表作有小说集《呐喊》《彷徨》和散文集《朝花夕拾》。',
    '简·奥斯汀':'英国小说家，擅长从家庭、婚姻和财产关系写出人与人之间的微妙差别。',
}

def credits(byline,kind):
    """Keep date qualifiers in identities. Commas in library names are not separators."""
    people=[]
    for part in re.split('[;；、]',byline or ''):
        part=' '.join(part.split())
        who=re.sub(r'(?:编著|主编|著|编|译|绘)$','',part).strip() if re.search(r'[一-龥]',part) else part
        if not who or who in ('未知','佚名','匿名','Various','Anonymous','不详') or len(who)>120:
            continue
        role='译者' if part.endswith('译') else '绘者' if part.endswith('绘') else (
            '编者' if part.endswith('编') else '作者 / 绘者' if kind=='comic' else '作者')
        key='author:'+base64.urlsafe_b64encode(who.encode()).decode().rstrip('=')
        label=re.sub(r', (?:active )?-?[0-9]{3,4}.*$','',who)
        person=dict(key=key,name=NAMES.get(label,label),role=role)
        if who in PORTRAITS:
            person['photo']='/cinema/reading/api/v1/portraits/'+PORTRAITS[who]
        people.append(person)
    return list({x['key']:x for x in people}.values())[:8]

def decorate(item):
    if item.get('kind')=='article' and item.get('author'):
        item['people']=credits(item['author'],'article')
    if item.get('kind') not in ('book','comic'):
        return item
    item['people']=credits(item.get('author'),item['kind'])
    if item.get('id') in MOTIFS:
        item['motif']=MOTIFS[item['id']]
    lang=item.get('language','')
    if lang in ('eng','en','英文'):
        item['versionLabel']='英文版'
    elif lang=='中文':
        item['versionLabel']='中文'
    elif lang:
        item['versionLabel']=lang
    if item.get('origin')=='pepper' or item.get('title','').startswith(PEPPER+' · 第'):
        item.update(series=PEPPER,subject='奇幻漫画',intro=PITCH)
    if item.get('origin')=='xkcd':
        item.update(series='xkcd',subject='漫画',intro='Randall Munroe 用简笔画讲科学、编程和日常生活中的冷幽默。')
    return item

def public(row):
    return decorate(dict(catalogue.public(row),edition=True,fmt='listing'))

def browse(query):
    # A series occupies one discovery slot. Exact lookup and the explicit
    # series/source browser keep every edition accessible for ordering.
    with catalogue.database() as db:
        ids=[store.uid('pg:'+ref) for ref in SELECTION]
        rows=db.execute('SELECT * FROM available_editions WHERE id IN ('+','.join('?' for _ in ids)+')',ids)
        found={r['id']:r for r in rows}
        featured=[found[i] for i in ids if i in found]
        zh=[x for x in featured if x['language']=='中文']
        en=[x for x in featured if x['language']=='en']
        series=list(db.execute("SELECT * FROM available_editions WHERE origin in ('pepper','xkcd') ORDER BY rank"))
    if series:
        for src,bucket in [('pepper',zh),('xkcd',en)]:
            starter=next((r for r in series if r['origin']==src),None)
            if starter: bucket.insert(1,starter)
    ordered=[]
    for i in range(max(len(zh),len(en))):
        if query.language!='英文': ordered+=zh[i:i+1]
        if query.language!='中文': ordered+=en[i:i+1]
    skip={r['id'] for r in series+ordered}
    page=ordered[query.offset:query.offset+19]
    if len(page)<19:
        page+=catalogue.find(language=query.language,offset=max(0,query.offset-len(ordered)),
                            limit=19-len(page),exclude=sorted(skip))
    return page

def prepare(items,offers):
    for x in items+offers:
        decorate(x)
    # Preserve the existing ranking within a language. Only use a useful
    # synopsis in the editorial slots. Keep other works searchable.
    selected=[]
    seen=set()
    for x in offers:
        key=x.get('series') or x['id']
        if key in seen or len(x.get('intro') or '')<12 or x.get('feedback')=='没兴趣':
            continue
        selected.append(x)
        seen.add(key)
    zh=[x for x in selected if x.get('versionLabel')=='中文']
    other=[x for x in selected if x not in zh]
    return [x['id'] for i in range(max(len(zh),len(other))) for x in zh[i:i+1]+other[i:i+1]]

def local_books():
    from . import sources, previews
    items=store.catalogue()
    previews.enrich(items)
    sources.attribute(items)
    items=[x for x in items if x['kind'] in ('book','comic') or x['kind']=='article' and x.get('author')]
    ratings.enrich(items)
    for x in items:
        x['ready']=x['fmt'] not in ('listing','wanted')
        if x['fmt']=='listing': x['edition']=True
        if x['fmt']=='wanted': x['notice']=True
    return items

def exists():
    return (store.root()/'public-catalogue.sqlite').is_file()

def work_card(x):
    return {k:x[k] for k in ('id','kind','fmt','title','shortTitle','series','intro','author','source',
            'language','format','origin','people','edition','ready','notice','versionLabel','issued','category',
            'subject','publisher','isbn','provider','cover','motif','day') if k in x}


def work_names(x):
    # An editorial alias and the original title identify the same work for
    # discovery. The catalogue still exposes each edition for explicit lookup.
    return {catalogue.normalized(t) for t in (x.get('series'),x.get('shortTitle'),x['title']) if t}


def author(key,books=None,*,full=False,scores=False):
    try:
        if not re.fullmatch('author:[A-Za-z0-9_-]{2,480}',key): raise ValueError()
        by=base64.urlsafe_b64decode(key[7:]+'===').decode()
        if not by or len(by)>120: raise ValueError()
    except ValueError:
        raise HTTPException(404,'没有找到这位作者')
    if books is None: books=local_books()
    candidates=[x for x in books if by in (x.get('author') or '') and x['ready']]
    if exists():
        with catalogue.database() as db:
            editions=db.execute("""SELECT e.*,h.issued,h.subject,h.short FROM available_editions e
                                 LEFT JOIN book_hints h ON e.id=h.id WHERE instr(e.author,?)>0
                                 ORDER BY e.author=? DESC,e.rank,e.id""",(by,by))
            for row in editions:
                item=public(row)
                if row['origin']=='pg' and row['ref'] in OPEN_WORKS:
                    item['_ref']=row['ref']
                candidates.append(item)
            notices=db.execute('SELECT * FROM notices WHERE instr(author,?)>0 ORDER BY issued DESC,id',(by,))
            candidates.extend(market.public(x) for x in notices)
    from .ranking import preference
    # Scope historical signals to the exact contributor. Do not suppress an
    # unrelated book with the same name, or return any private rating or note.
    read=set()
    ignored=set()
    weights={}
    for x in books:
        if not any(p['key']==key for p in decorate(x)['people']): continue
        names=work_names(x)
        if x.get('position') or x.get('finished') or x.get('stars'):
            read.update(names)
        if x.get('feedback')=='没兴趣': ignored.update(names)
        for feature in (x.get('language'),x.get('subject'),x.get('kind')):
            if feature: weights[feature]=weights.get(feature,0)+preference(x)
    candidates.sort(key=lambda x: (not x.get('ready'),bool(x.get('notice')),not x.get('intro')))
    result=[]
    who=None
    groups={}
    ids=set()
    series=set()
    for x in candidates:
        person=next((p for p in decorate(x)['people'] if p['key']==key),None)
        if not person or x['id'] in ids: continue
        ids.add(x['id'])
        who=who or person
        if x.get('series'):
            if x['series'] in series: continue
            series.add(x['series'])
        names=work_names(x)
        # IDs remain edition-specific. Share the preferred edition key across
        # matching titles, keeping shorts distinct from their parent volume.
        category='article' if x.get('kind')=='article' else 'comic' if x.get('kind')=='comic' else 'short' if x.get('short') or x.get('origin')=='wiki' or x.get('source')=='维基文库' else 'book'
        aliases=[(category,n) for n in sorted(names) if n]
        group=next((groups[a] for a in aliases if a in groups),x['id'])
        for alias in aliases: groups.setdefault(alias,group)
        if not full and group!=x['id']: continue
        display=work_card(x)
        consumed=not names.isdisjoint(read)
        work=dict(book=display,role=person['role'],recommend=not x.get('notice') and not consumed and names.isdisjoint(ignored))
        if full:
            match=sum(weights.get(x.get(k),0) for k in ('language','subject','kind'))
            work.update(group=group,category=category,consumed=consumed,affinity=max(-5,min(5,match)),
                        alias=catalogue.ALIASES.get(x['title'],''),published=str(x.get('issued') or x.get('day') or ''))
            if scores and x.get('_ref'):
                score=metadata('',int(time.time()//1800),x['_ref'])
                if score.get('score') and score.get('count'):
                    work.update(quality=score['score']/score['scale']*10)
        result.append(work)
    if not who: raise HTTPException(404,'尚未收录这位作者的作品')
    return dict(**who,about=BIOS.get(who['name'],''),works=result)

def fetch(url):
    with requests.get(url,allow_redirects=False,timeout=(2,3),stream=True,
                      headers={'User-Agent':'ShuyingReader/1.0 (book metadata)'}) as r:
        if r.status_code!=200: return b''
        buf=bytearray()
        for chunk in r.iter_content(16384):
            if len(buf)+len(chunk)>1200000: return b''
            buf.extend(chunk)
        return bytes(buf)

def pack(intro,provider,value,count,scale):
    out={'summary':intro[:400],'provider':provider}
    if value and count and 0<float(value)<=scale and 0<int(count)<=10**9:
        out.update(score=round(float(value),1),count=int(count),scale=scale)
    return out

@lru_cache(maxsize=384)
def metadata(isbn,period,ref=None):
    # Only an already linked subject or a published ISBN, never a private
    # title, query, review, credential, file, bookmark or reading position.
    try:
        if ref in OPEN_WORKS:
            raw=fetch('https://openlibrary.org/works/'+OPEN_WORKS[ref]+'/ratings.json')
            stats=json.loads(raw or b'{}').get('summary',{})
            return pack('','Open Library 作品评分',stats.get('average'),stats.get('count'),5)
        if re.fullmatch('97[89][0-9]{10}',isbn):
            raw=fetch('https://www.googleapis.com/books/v1/volumes?q=isbn:'+isbn)
            for entry in json.loads(raw or b'{}').get('items',[]):
                v=entry['volumeInfo']
                if any(i.get('identifier')==isbn for i in v.get('industryIdentifiers',[])):
                    return pack(BeautifulSoup(v.get('description',''),'html.parser').get_text(' ',strip=True),
                                'Google Books',v.get('averageRating'),v.get('ratingsCount'),5)
    except (requests.RequestException,ValueError,TypeError,AttributeError,KeyError):
        pass
    return {}

def about(key):
    if not re.fullmatch('[a-zA-Z0-9_-]{1,100}',key): raise HTTPException(404)
    row=catalogue.get(key) if exists() else None
    notice=market.get(key) if not row and exists() else None
    books=local_books()
    owned=next((x for x in books if x['id']==key),None)
    if not (row or notice or owned): raise HTTPException(404,'未找到作品')
    x=decorate(public(row) if row else notice or owned)
    ref=row['ref'] if row and row['origin']=='pg' else None
    if owned and not row:
        match=re.fullmatch(r'https://www\.gutenberg\.org/ebooks/(\d+)',owned.get('url') or '')
        if match:
            ref=match[1]
    isbn=(notice or {}).get('isbn','').replace('-','')
    info=metadata(isbn,int(time.time()//1800),ref) if (isbn or ref) and not (owned or {}).get('doubanSubject') else {}
    data=dict(info)
    # Never send a private import or a personal request to an external title search.
    if row or notice:
        data['publicTitle']=x.get('series') or x.get('shortTitle') or x['title']
    if ref and (row or (owned or {}).get('source')=='自动获取'):
        data['sourceEdition']=store.uid('pg:'+ref)
        if ref in SELECTION:
            data['publicTitle']=SELECTION[ref][0]
    if owned and owned.get('doubanSubject'):
        data['linkedSubject']=owned['doubanSubject']
    if notice:
        from .shelf import match_notices
        match_notices([x],books)
    if row or notice:
        data['edition']=x
    data['people']=x['people']
    # Keep the series picker and purchase controls independent of this optional shelf.
    creator=next((p for p in x['people'] if p['role'].startswith('作者')),None)
    if creator and not x.get('series'):
        try:
            works=author(creator['key'],books)['works']
        except HTTPException as exc:
            if exc.status_code!=404: raise
        else:
            names=work_names(x)
            data['otherWorks']=[w['book'] for w in works if w['book']['id']!=key
                                and names.isdisjoint(work_names(w['book']))][:3]
    if not data.get('summary'):
        hook=SELECTION[ref][2] if ref in SELECTION else ''
        data['summary']=x.get('intro') or hook or ((owned or {}).get('excerpt') or '')[:220]
    if x.get('series') in (PEPPER,'xkcd') and exists():
        with catalogue.database() as db:
            source='pepper' if x['series']==PEPPER else 'xkcd'
            data['chapters']=[public(r) for r in db.execute(
                "SELECT * FROM available_editions WHERE origin=? ORDER BY rank,id LIMIT 101",(source,))]
            if len(data['chapters'])>100:
                data['hasMoreChapters']=True
                data['chapters'].pop()
    return data
