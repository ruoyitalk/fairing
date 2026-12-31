"""Reading operations mounted exclusively on the private content socket."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from typing import Literal
from zipfile import ZipFile, BadZipFile
from xml.etree.ElementTree import ParseError
import tempfile

from fastapi import APIRouter, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response

from pydantic import BaseModel, Field

from . import discovery, ratings, bookmarks, store, sources, orders, catalogue, translation, shelf, market, guide
from .library import Archive
from .library import describe, file_id, render_picture, EXT, norm
from .ranking import recommend, local_history
from . import illustrations, passages, previews, snapshot
from .weekly import edition, takeaway

PUBLIC = Path(__file__).parent/'web'

def asset_base(directory):
    # One path per release keeps the entire relative JS module graph together,
    # even when the edge caches unversioned scripts and CSS for several hours.
    version=hashlib.sha256()
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.suffix in {'.js','.css','.svg','.html'}:
            version.update(path.name.encode()+b'\0'+hashlib.sha256(path.read_bytes()).digest())
    return '/static/r-'+version.hexdigest()[:16]

ASSETS=asset_base(PUBLIC)
PAGE=(PUBLIC/'index.html').read_text(encoding='utf-8').replace('/static/',ASSETS+'/')

api=APIRouter(prefix='/api/v1')
api.include_router(ratings.api)

# Only the household gateway may enumerate editions for Settings. This
# internal route is not included in the public reader allowlist.
@api.get('/douban-items')
def douban_items():
    with store.db() as db:
        return [dict(key='book:'+r['id'],title=r['title'],detail=r['author'] or '',
                     linked=bool(r['subject']),recent=r['touched'] or 0)
                for r in db.execute("""SELECT w.id,w.title,w.author,b.subject,s.touched
                    FROM works w LEFT JOIN book_ratings b ON b.work=w.id
                    LEFT JOIN state s ON s.work=w.id
                    WHERE w.active=1 AND w.kind IN ('book','comic')
                    AND w.fmt NOT IN ('edition','wanted','listing') ORDER BY w.title,w.id""")]


@api.get('/clue-books')
def clue_books():
    # Socket only. Reuse discovery metadata without reading articles, positions,
    # book bodies or external detail pages. User descriptions stay at the gateway.
    books=shelf.notice_candidates()
    offers=shelf.prepare(books)
    for book in books:
        book['ready']=True
    return [discovery.work_card(discovery.decorate(x)) for x in books+offers if not x.get('archive')]


@api.get('/continue')
def continue_reading(detail:bool=False):
    # A small resume response for opening the latest book without fetching recommendations.
    with store.db() as db:
        rows=db.execute("""SELECT w.id, w.title, w.kind, w.source, w.fmt, w.excerpt, w.units,
                           w.author, w.day, w.preview, w.cover, length(w.body) AS length,
                           s.feedback, s.position, s.favorite, s.touched, s.rev
                           FROM state s JOIN works w ON w.id=s.work
                           WHERE w.active=1 AND s.finished=0 AND s.position != ''
                             AND NOT EXISTS(SELECT 1 FROM reading_resume_hidden h
                                            WHERE h.work=s.work AND h.rev=s.rev)
                             AND w.fmt IN ('epub','pdf','cbz','text')
                           ORDER BY s.touched DESC, w.id""")
        for row in rows:
            item=dict(row)
            if shelf.archive_label(item)=='验收样例':
                continue
            try:
                percent=json.loads(item['position'])['percent']
                if 0 <= percent < 100:
                    if detail:
                        item.update(position=json.loads(item['position']),ready=True,finished=False,
                                    image_pages=item['fmt']=='epub' and bool(item['length']))
                        item['excerpt']=item['excerpt'][:145]
                        previews.enrich([item])
                        sources.attribute([item])
                        discovery.decorate(item)
                        return {'item':item}
                    return {'item':{'id':item['id'],'title':item['title'],'percent':min(99,round(percent))}}
            except (ValueError, TypeError, KeyError):
                continue
    return {'item':None}


def add_context(item):
    """Short orientation cue, not a device-specific page number or a new position."""
    p=item['position']
    if p.get('mode')!='text' or item.get('image_pages') or item['fmt'] not in ('epub','text'):
        return
    try:
        unit=int(p.get('unit',0))
        row=store.one(item['id'])
        data=text_unit(row,unit)
        text=data['text']
        # Offsets are fractions of a reflowed chapter. Prefer words just
        # behind the reader, not a synopsis of what happens next.
        end=int(len(text)*max(0,min(1,float(p.get('offset') or 0))))
        line=' '.join(text[max(0,end-94):end].split())
        if len(data['toc'])>1:
            item['chapterName']=data['toc'][unit][:64]
        if len(line)<15 and unit>data.get('firstText',0):
            previous=text_unit(row,unit-1)['text'].rstrip()
            line=' '.join(previous[-94:].split())
        if len(line)>=15 and not guide._BOILER.search(line) and not passages._CREDITS.search(line):
            item['recall']=line
        if row.get('kind')=='article':
            image=passages.picture(row,end)
            if image:
                item['frontFigure']=image
    except (HTTPException,KeyError,ValueError,TypeError,IndexError,OverflowError,
            OSError,BadZipFile,RuntimeError,ParseError):
        # A missing volume must not prevent loading the rest of the shelf.
        return


@api.get('/portraits/{filename}')
def portrait(filename:str):
    if filename not in discovery.PORTRAITS.values():
        raise HTTPException(404)
    return FileResponse(Path(__file__).parent/'portraits'/filename)


@api.get('/creator')
def creator(key:str,full:bool=False,scores:bool=False):
    return discovery.author(key,full=full,scores=scores)

@api.get('/works/{key}/about')
def about(key:str):
    return discovery.about(key)

@api.get('/library')
def library(request:Request, since:str=''):
    compress='gzip' in [v.strip().lower() for v in request.headers.get('accept-encoding','').split(',')]
    return snapshot.serve(build_library,since,compress)


def build_library():
    items=store.catalogue()
    previews.enrich(items)
    sources.attribute(items)
    ratings.enrich(items)
    day=store.today()
    order=[]
    offers=shelf.prepare(items)
    selected=recommend(items, day, reading_order=order, history=local_history(),offers=offers)
    shelf.match_notices([x for x in items if x.get('notice') and x['want']],items)
    with store.db() as c:
        feeds=[dict(x) for x in c.execute("SELECT * FROM sources ORDER BY source")]
        hidden=dict(c.execute("SELECT work,rev FROM reading_resume_hidden"))
    for x in items:
        if x.get("id") in hidden and hidden[x["id"]]==x.get("rev"):
            x["resumeHidden"]=True
    # Keep orientation cues local and bounded to the visible resume strip.
    recent=sorted((x for x in items if x.get('ready') and x.get('position') and
                   not x.get('finished') and not x.get('resumeHidden') and
                   (x['position'].get('percent') or 0)<100 and x.get('archive')!='验收样例'),
                  key=lambda x:x.get('touched') or 0,reverse=True)
    for current in recent[:3]:
        add_context(current)
    passages.enrich(items,order)
    for item in items:
        item['excerpt']=item['excerpt'][:145]
    weekly=edition(day)
    discover=discovery.prepare(items,offers)
    return {'items':items,'offers':offers,'discover':discover,'catalogue':catalogue.overview(),'market':market.overview(),
            'picks':selected,'readingOrder':order,'today':day,'sources':feeds,'weekly':weekly}

@api.get('/labs/{key}/download')
def download_lab(key:str):
    try:
        content=takeaway(key)
    except KeyError:
        raise HTTPException(404, '没有这个实验')
    return Response(content, media_type='text/html', headers={
        'Cache-Control': 'private, no-store', 'Content-Disposition': f'attachment; filename="try-{key}.html"'
    })

class CatalogueQuery(BaseModel):
    view:Literal['','recent','mainland','isbn','hk','novels','nonfiction']=''
    category:Literal['','小说','漫画','文学','人文历史','商业','社会','科学','心理','纪实','人物','散文','书讯']=''
    exact:bool=False
    q:str=Field(default='',max_length=160)
    kind:Literal['','book','comic']=''
    origin:Literal['','pg','wiki','pepper','xkcd','ia']=''
    language:Literal['','中文','英文']=''
    offset:int=Field(default=0,ge=0,le=500000)

@api.post('/catalogue')
def catalogue_search(query:CatalogueQuery):
    # Only downloadable editions may resolve a request. A book announced by a
    # publisher or reported by a library is not a download provider.
    if (query.view in market.PROVIDERS or query.view=='mainland') and not query.exact:
        items=shelf.notice_candidates()
        rows=market.find(query.q,query.view,query.kind,query.offset,19,query.category)
        shelf.match_notices(rows,items)
        for row in rows: discovery.decorate(row)
        return {'results':rows[:18],'more':len(rows)>18,'counts':catalogue.stats()}
    if not (query.q or query.kind or query.origin or query.exact or query.view):
        editions=discovery.browse(query)
    else:
        term='小辣椒与萝卜头' if query.q=='小萝卜头' and not query.exact else query.q
        editions=catalogue.find(term,query.kind,query.origin,query.offset,limit=19,
                                exact=query.exact,language=query.language,recent=query.view=='recent')
    result={'results':[discovery.public(row) for row in editions[:18]],
            'more':len(editions)>18,'counts':catalogue.stats()}
    if query.q and not (query.offset or query.view or query.exact or query.origin or query.language):
        extra=market.find(query.q,kind=query.kind,limit=6)
        if extra:
            shelf.match_notices(extra,shelf.notice_candidates())
        result['notices']=[discovery.decorate(x) for x in extra]
    return result

class Selection(BaseModel):
    resolves:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    edition:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    work:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    title:str=Field(default='',max_length=160)
    kind:Literal['book','comic']='book'

def present_order(result):
    status=result['status']
    result['group']='ready' if status=='ready' else 'active' if status in ('working','queued','waiting','retry') else 'waiting'
    result['actions']={'choose':['choose','cancel'],'ready':['open'],'waiting':['retry','cancel'],
                       'retry':['retry','cancel']}.get(status,['cancel'])
    progress=result.get('progress',{})
    if (progress.get('total') or 0)>0:
        result['fraction']=min(1,max(0,progress.get('current',0)/progress['total']))
    return result


@api.post('/requests',status_code=202)
def request_work(choice:Selection):
    if sum(bool(value) for value in (choice.edition,choice.work,choice.title))!=1:
        raise HTTPException(400,'请选择一个版本或输入书名')
    try:
        if choice.edition:
            row=catalogue.get(choice.edition)
            if not row:
                raise HTTPException(404,'书目已更新，请重新选择')
        elif choice.work:
            source=work(choice.work)
            if source['fmt'] not in ('listing','wanted'):
                raise HTTPException(409,'已可直接阅读')
            if source['source'] in market.ANNOUNCEMENTS:
                raise HTTPException(409,'只有书目，请先选择可获取的版本')
            row=orders.wanted(source['title'],source['kind'],source['author'],source['id'])
        else:
            row=orders.wanted(choice.title,choice.kind)
        return present_order(orders.submit(row,choice.resolves))
    except KeyError:
        raise HTTPException(409,'原请求或版本已变化，请重新选择')
    except ValueError:
        raise HTTPException(400,'请输入有效标题')

@api.get('/requests')
def request_list():
    return {'requests':[present_order(row) for row in orders.active()]}

@api.post('/requests/{key}/{action}')
def update_request(key:str,action:Literal['cancel','retry']):
    try:
        orders.change(key,action)
    except KeyError:
        raise HTTPException(409,'请求状态已经变化，请刷新')
    return {'ok':True}

class Position(BaseModel):
    mode:Literal['text','pdf','epub','comic']
    unit:int=Field(ge=0,le=1000000)
    offset:float=Field(ge=0,le=1)
    percent:float=Field(ge=0,le=100)
    cfi:str=Field(default='',max_length=2000)

class BookmarkChange(BaseModel):
    id:str=Field(pattern=r'^[0-9a-f]{32}$')
    action:Literal['add','remove']
    position:Position|None=None


def reading_place(key,change=None):
    try:
        return bookmarks.place(key,change)
    except KeyError:
        raise HTTPException(404,'未找到可读的作品')
    except ValueError:
        raise HTTPException(400,'书签位置无效')


@api.get('/works/{key}/place')
def place(key:str):
    return reading_place(key)


@api.post('/works/{key}/bookmarks')
def bookmark(key:str,change:BookmarkChange):
    if (change.action=='add')!=(change.position is not None):
        raise HTTPException(400,'请核对书签操作')
    return reading_place(key,(change.id,change.position.model_dump() if change.position else None))


class Mark(BaseModel):
    action:Literal['finish','undo','restart','unread','hideResume','showResume']|None=None
    favorite:bool|None=None
    want:bool|None=None
    finished:bool|None=None
    feedback:Literal['喜欢','收获','没兴趣','太啰嗦','不喜欢文风','']|None=None
    position:Position|None=None
    rev:int|None=Field(default=None,ge=0)

@api.post('/works/{key}/state')
def state(key:str,mark:Mark,response:Response):
    try:
        fields=mark.model_dump(exclude_none=True)
        if mark.action is not None:
            if set(fields)!={'action','rev'}:
                raise ValueError()
            if mark.action in ('hideResume','showResume'):
                rev=bookmarks.resume_visibility(key,mark.rev,mark.action=='hideResume')
            else:
                rev=shelf.reading_action(key,mark.action,mark.rev)
        elif mark.finished is not None and 'position' in mark.model_fields_set:
            # A phone can finish (or restart) after turning pages offline.
            # Acknowledge the whole local state in one revision, including
            # an explicit null position when it was moved back to unread.
            if mark.model_fields_set!={'position','finished','rev'} or mark.rev is None:
                raise ValueError()
            current=bookmarks.place(key)
            rev=None if current['rev']!=mark.rev else store.save(key,{
                'position':fields.get('position'),'finished':mark.finished,'rev':mark.rev,
                **({'want':False} if mark.finished else {})})
        elif mark.finished is not None and set(fields)<={'finished','rev'}:
            # Older installed builds submit a bare Boolean.
            current=bookmarks.place(key)
            if mark.rev is not None and mark.rev!=current['rev']:
                rev=None
            elif current['finished']==mark.finished:
                rev=current['rev']
            else:
                rev=shelf.reading_action(key,'finish' if mark.finished else 'undo',current['rev'])
        elif mark.finished is not None:
            raise ValueError()
        else:
            if mark.want:
                with store.db() as db:
                    if db.execute('SELECT 1 FROM state WHERE work=? AND finished=1',(key,)).fetchone():
                        raise ValueError('Already finished')
            rev=shelf.mark(key,fields)
    except (KeyError,ValueError):
        raise HTTPException(400,'内容不存在或记录无效')
    if rev is None:
        raise HTTPException(409,'另一台设备已有更新，重新打开即可继续')
    completion_changed = mark.finished is not None and current['finished'] != mark.finished
    if mark.want is not None or mark.action in ('finish','undo','restart','unread') or completion_changed:
        target='collect' if mark.action=='finish' or mark.finished else 'wish' if mark.want else 'clear'
        ratings.state_notice(key,rev,target,response)
    return {'rev':rev}

def work(key):
    try:
        return store.one(key)
    except KeyError:
        raise HTTPException(404,'未找到作品')

def text_unit(row,unit):
    if unit<0 or unit>=max(row['units'],1):
        raise HTTPException(404,'未找到该章节')
    if row['fmt']=='epub' and not row['body']:
        with ZipFile(store.path_for(row)) as z:
            a=Archive(z)
            return {'toc':a.toc(),'text':a.text(unit),'firstText':a.first_text(row['preview'])}
    if row['fmt']=='text':
        return {'toc':[row['title']],'text':row['body']}
    raise HTTPException(409,'该版本还没有可读正文')

@api.get('/works/{key}/read')
def read(key:str,unit:int=0):
    row=work(key)
    content=text_unit(row,unit)
    if row['kind']=='article':
        content['figures']=illustrations.lookup(row)
    if translation.public_text(row):
        content['publicRevision']=translation.digest(content['text'])
        lines=translation.lines(content['text'])
        if lines:
            content['sentences']=lines
        if row['fmt']=='epub':
            simple=guide.simplified_edition(row['title'],content['text'])
            if simple:
                content['simplified']=simple
    return content

@api.post('/works/{key}/translation')
def translate_passage(key:str,request:translation.Passage):
    row=work(key)
    if not translation.public_text(row):
        raise HTTPException(403,'私人藏书仅使用设备翻译')
    content=text_unit(row,request.unit)
    return translation.translate(content['text'],request)

@api.post('/works/{key}/summary')
def summarize_article(key:str,request:translation.Revision):
    return translation.summarize(work(key),request)

@api.get('/works/{key}/image')
def image(key:str,page:int|None=None,figure:str|None=None):
    row=work(key)
    if figure is not None:
        if page is not None or not re.fullmatch('[0-9a-f]{32}',figure):
            raise HTTPException(404)
        data=illustrations.lookup(row,figure)
        if not data:
            raise HTTPException(404)
        return Response(data,media_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})
    if page is None and (row['fmt']=='pdf' or row['fmt']=='epub' and not row['cover']):
        image=previews.lookup(row,True).get('image')
        if not image:
            raise HTTPException(404)
        return Response(image,media_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})
    pages=json.loads(row['body']) if row['fmt']=='epub' and row['body'] else None
    if (page is None and not row['cover']) or (page is not None and
            ((row['fmt']!='cbz' and not pages) or not 0<=page<row['units'])):
        raise HTTPException(404)
    try:
        data=render_picture(store.path_for(row),page,pages)
    except (KeyError,ValueError,OSError,BadZipFile,IndexError):
        raise HTTPException(404)
    return Response(data,media_type='image/jpeg')

@api.get('/works/{key}/file')
def file(key:str):
    row=work(key)
    if row['fmt'] not in ('epub','pdf','cbz'):
        raise HTTPException(404)
    f=store.path_for(row)
    return FileResponse(f,filename=f.name,media_type={'pdf':'application/pdf','cbz':'application/zip',
                        'epub':'application/epub+zip'}[row['fmt']])

@api.post('/works/{key}/acquire')
def acquire(key:str):
    work(key)
    try:
        if sources.acquire(key):
            return {'ok':True}
    except Exception:
        pass
    raise HTTPException(409,'没有取得可靠正文。可先加入想读，或导入已有文件。')

class Query(BaseModel):
    q:str=Field(min_length=1,max_length=60)

@api.post('/lookup')
def lookup(query:Query):
    if not norm(query.q):
        raise HTTPException(400,'请输入书名')
    return sources.lookup(query.q.strip())

class Wish(Query):
    kind:Literal['book','comic']='book'

@api.post('/want')
def want(query:Wish):
    title=query.q.strip()
    if not norm(title):
        raise HTTPException(400,'请输入书名')
    prefix='want:' if query.kind=='book' else 'want-comic:'
    ident=store.uid(prefix+norm(title))
    with store.db() as c:
        store.upsert(c,dict(id=ident,title=title,kind=query.kind,fmt='wanted',source='我的书单'))
        c.execute("""INSERT INTO state(work,want) VALUES(?,1) ON CONFLICT(work) DO UPDATE
                     SET want=1""",(ident,))
    return {'id':ident}

@api.post('/import')
def upload(file:UploadFile):
    name=Path(file.filename or '').name
    ext=Path(name).suffix.lower()
    if ext not in EXT:
        raise HTTPException(400,'支持 EPUB、PDF、CBZ')
    with tempfile.NamedTemporaryFile(dir=store.imports(),suffix=ext,delete=False) as f:
        path=Path(f.name)
        try:
            while block:=file.file.read(1024*1024):
                if f.tell()+len(block)>180*1024*1024:
                    raise HTTPException(413,'文件超过 180 MB')
                f.write(block)
            f.close()
            ident=file_id(path)
            with store.db() as c:
                if c.execute('SELECT 1 FROM works WHERE id=? AND active=1',(ident,)).fetchone():
                    return {'id':ident,'duplicate':True}
            try:
                if ext=='.pdf':
                    with path.open('rb') as pdf:
                        if not pdf.read(5)==b'%PDF-':
                            raise ValueError()
                item=describe(path,ident)
            except Exception:
                raise HTTPException(422,'文件无法解析，请检查格式或加密状态')
            if item['title']==path.stem:
                item['title']=Path(name).stem[:140]
            target=store.imports()/(ident+ext)
            item.update(location=target.name,source='手动导入')
            # A shared title alone cannot clear another edition's reminder.
            # The next library response checks title, author and media type.
            with store.db() as c:
                os.replace(path,target)
                store.upsert(c,item)
            return {'id':ident,'duplicate':False}
        finally:
            path.unlink(missing_ok=True)
