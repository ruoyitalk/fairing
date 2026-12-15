"""First-party, same-origin reading API. Legacy book clients have read-only access."""
from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Literal
from urllib.parse import urlsplit
from zipfile import ZipFile, BadZipFile
import tempfile

from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, Depends, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from fairing.web_auth import read_secret, parse_allowed_emails, homeserver_key_matches
from . import store, sources, orders, catalogue, translation, shelf, market, guide
from .library import Archive
from .library import describe, file_id, render_picture, EXT, norm
from .ranking import recommend, local_history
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
PAGES={name:(PUBLIC/name).read_text(encoding='utf-8').replace('/static/',ASSETS+'/')
       for name in ('index.html','login.html')}

AUTH = Path(os.environ['FAIRING_SECRET_DIR'])
REDIRECT = os.environ['FAIRING_OIDC_REDIRECT_URI']
ORIGIN = REDIRECT.split('/oauth2callback')[0]
COOKIE = 'fairing_read'
GOOGLE = OAuth()
GOOGLE.register('google',client_id=read_secret(AUTH/'google_client_id'),
                client_secret=read_secret(AUTH/'google_client_secret'),
                server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
                client_kwargs={'scope':'openid email profile','code_challenge_method':'S256'})
ALLOWED = parse_allowed_emails(read_secret(AUTH/'google_allowed_emails'))
KEY = read_secret(AUTH/'context_password')
SIGN = hmac.digest(read_secret(AUTH/'context_session_secret').encode(),b'fairing:reading:v1','sha256').hex()
LEGACY = os.getenv('LEGACY_KEY_DIGEST_FILE','')
LEGACY_HASH = read_secret(LEGACY) if LEGACY else ''
lock=threading.Lock()
fails={}
@asynccontextmanager
async def lifespan(_app):
    with orders.running():
        yield


app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.add_middleware(SessionMiddleware,secret_key=SIGN,session_cookie=COOKIE,same_site='lax',
                   max_age=30*86400,https_only=ORIGIN.startswith('https://'))


@app.middleware('http')
async def boundary(req:Request, call_next):
    path=req.url.path
    if req.method not in ('GET','HEAD') and (req.headers.get('origin')!=ORIGIN or
             req.headers.get('X-Reading')!='1'):
        return Response(status_code=403)
    if req.headers.get('host','').split(':')[0]=='book.'+urlsplit(ORIGIN).hostname and path not in ('/health','/books','/books/file'):
        return RedirectResponse(ORIGIN+'/',status_code=302)
    result=await call_next(req)
    result.headers['X-Content-Type-Options']='nosniff'
    result.headers['Referrer-Policy']='no-referrer'
    result.headers['Cache-Control']='private, no-store' if not path.startswith('/static/') else 'no-cache'
    result.headers['Content-Security-Policy']=(
      "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' blob:; "
      "frame-src 'self' blob:; img-src 'self' blob: data:; font-src 'self' blob: data:; worker-src 'self' blob:; "
      "frame-ancestors 'none'; form-action 'self'; object-src 'none'; base-uri 'self'")
    return result


def viewer(req:Request):
    if not req.session.get('reader'):
        raise HTTPException(401,'请登录阅读')


def book_client(req:Request):
    key=req.headers.get('X-API-Key','')
    if key and LEGACY_HASH and hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(),LEGACY_HASH):
        return
    viewer(req)


@app.get('/')
@app.get('/shelf')
@app.get('/articles')
@app.get('/search')
@app.get('/requests')
@app.get('/weekly')
@app.get('/weekly/films')
def home(req:Request):
    return HTMLResponse(PAGES['index.html' if req.session.get('reader') else 'login.html'])


@app.get('/login')
def login():
    return RedirectResponse('/')


@app.get('/health')
@app.get('/_stcore/health')
def health():
    with store.db() as c:
        n=c.execute("SELECT count(*) FROM files").fetchone()[0]
    return JSONResponse({'status':'ok' if n else 'empty','books':n},status_code=200 if n else 503)


class Login(BaseModel):
    password:str=Field(min_length=1,max_length=1024)


@app.post('/auth/local')
def local(req:Request,data:Login):
    key=req.client.host if req.client else 'unknown'
    with lock:
        now=time.monotonic()
        fails[key]=[t for t in fails.get(key,[]) if now-t<300]
        if len(fails[key])>=6:
            raise HTTPException(429,'请稍后再试')
        if not homeserver_key_matches(data.password,KEY):
            fails[key].append(now)
            raise HTTPException(403,'密钥不正确')
        fails.pop(key,None)
    req.session.clear()
    req.session['reader']=True
    return {'ok':True}


@app.get('/auth/google')
async def oidc(req:Request):
    return await GOOGLE.google.authorize_redirect(req,REDIRECT)


@app.get('/oauth2callback')
async def callback(req:Request):
    try:
        token=await GOOGLE.google.authorize_access_token(req)
        info=token['userinfo']
        if not info.get('email_verified') or info['email'].casefold() not in ALLOWED:
            raise ValueError()
    except Exception:
        req.session.clear()
        return RedirectResponse('/?login=failed',303)
    req.session.clear()
    req.session['reader']=True
    return RedirectResponse('/',303)


@app.post('/auth/logout')
def logout(req:Request):
    req.session.clear()
    return {'ok':True}


@app.get('/books',dependencies=[Depends(book_client)])
def compat():
    # Keep prior list payloads and saved /books/file links usable, including their
    # original container paths. Only exact current library members can be served.
    labels=('nan_huaijin','xingyun','wang_xiaobo','xiang_biao','jung','wu_xiaobo',
            'xu_xiaonian','karpathy','fowler')
    return [{'path':'/app/books/'+f.name,'display_title':re.sub('_+',' ',f.stem).strip(),
             'expert_id':next((key for key in labels if key in f.stem.lower()),'unknown'),
             'format':f.suffix.lower()[1:],'size_mb':round(f.stat().st_size/1048576,2)}
            for f in store.original_files()]


@app.get('/books/file',dependencies=[Depends(book_client)])
def compat_file(path:str):
    match=next((p for p in store.original_files() if path in (p.name,'/app/books/'+p.name)),None)
    if not match:
        raise HTTPException(404)
    media={'.pdf':'application/pdf','.epub':'application/epub+zip','.cbz':'application/zip'}
    return FileResponse(match,filename=match.name,content_disposition_type='inline',
                        media_type=media[match.suffix.lower()])


from fastapi import APIRouter
api=APIRouter(prefix='/api/v1',dependencies=[Depends(viewer)])


@api.get('/library')
def library():
    items=store.catalogue()
    day=store.today()
    order=[]
    offers=shelf.prepare(items)
    selected=recommend(items, day, reading_order=order, history=local_history(),offers=offers)
    shelf.match_notices([x for x in items if x.get('notice') and x['want'] and not x['dismissed']],items)
    with store.db() as c:
        feeds=[dict(x) for x in c.execute("SELECT * FROM sources ORDER BY source")]
    for item in items:
        item['excerpt']=item['excerpt'][:145]
    weekly=edition(day)
    weekly['seerr']='https://movie.'+urlsplit(ORIGIN).hostname
    return {'items':items,'offers':offers,'catalogue':catalogue.overview(),'market':market.overview(),
            'picks':selected,'readingOrder':order,'today':day,'sources':feeds,'weekly':weekly}


@api.get('/labs/{key}/download')
def download_lab(key:str):
    try:
        content=takeaway(key)
    except KeyError:
        raise HTTPException(404, '没有这个实验')
    return Response(content, media_type='text/html', headers={
        'Content-Disposition': f'attachment; filename="try-{key}.html"'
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
        skip=[r['id'] for r in items if r['feedback'] in ('没兴趣','太啰嗦','不喜欢文风')]
        rows=market.find(query.q,query.view,query.kind,query.offset,19,query.category,skip)
        shelf.match_notices(rows,items)
        return {'results':rows[:18],'more':len(rows)>18,'counts':catalogue.stats()}
    skip=() if query.q or query.exact else shelf.rejected_editions()
    editions=catalogue.find(query.q,query.kind,query.origin,query.offset,limit=19,
                            exact=query.exact,language=query.language,recent=query.view=='recent',exclude=skip)
    result={'results':[catalogue.public(row) for row in editions[:18]],
            'more':len(editions)>18,'counts':catalogue.stats()}
    if query.q and not (query.offset or query.view or query.exact or query.origin or query.language):
        extra=market.find(query.q,kind=query.kind,limit=6)
        if extra:
            shelf.match_notices(extra,shelf.notice_candidates())
        result['notices']=extra
    return result


class Selection(BaseModel):
    resolves:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    edition:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    work:str=Field(default='',pattern='^([a-f0-9]{32})?$')
    title:str=Field(default='',max_length=160)
    kind:Literal['book','comic']='book'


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
        return orders.submit(row,choice.resolves)
    except KeyError:
        raise HTTPException(409,'原请求或版本已变化，请重新选择')
    except ValueError:
        raise HTTPException(400,'请输入有效标题')


@api.get('/requests')
def request_list():
    return {'requests':orders.active()}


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


class Mark(BaseModel):
    favorite:bool|None=None
    want:bool|None=None
    finished:bool|None=None
    feedback:Literal['喜欢','收获','没兴趣','太啰嗦','不喜欢文风','']|None=None
    position:Position|None=None
    rev:int|None=Field(default=None,ge=0)


@api.post('/works/{key}/state')
def state(key:str,mark:Mark):
    try:
        rev=shelf.mark(key,mark.model_dump(exclude_none=True))
    except (KeyError,ValueError):
        raise HTTPException(400,'内容不存在或记录无效')
    if rev is None:
        raise HTTPException(409,'另一台设备已有更新，重新打开即可继续')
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
    if translation.public_text(row):
        content['publicRevision']=translation.digest(content['text'])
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
def image(key:str,page:int|None=None):
    row=work(key)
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
                     SET want=1,feedback=CASE WHEN feedback IN ('没兴趣','太啰嗦','不喜欢文风')
                     THEN '' ELSE feedback END""",(ident,))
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


app.include_router(api)
app.mount(ASSETS,StaticFiles(directory=PUBLIC),name='versioned-static')
app.mount('/static',StaticFiles(directory=PUBLIC),name='static')
