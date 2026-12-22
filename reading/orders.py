"""One durable acquisition queue in the household database, served by one local worker."""
from contextlib import contextmanager
import fcntl
import json
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import uuid

from . import catalogue, download, store, sources
from .library import describe, file_id

wake=threading.Event()
DDL="""CREATE TABLE IF NOT EXISTS reading_requests(
    id TEXT PRIMARY KEY, selection TEXT NOT NULL, status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL, updated INTEGER NOT NULL,
    note TEXT DEFAULT '', token TEXT DEFAULT '', work TEXT REFERENCES works(id))"""


def setup():
    catalogue.ensure()
    with store.db() as c:
        c.execute(DDL)


def as_client(row):
    selected=json.loads(row['selection'])
    result={k:row[k] for k in ('id','status','attempts','due','updated','note','work')}
    if result['status']=='working' and result['note'].startswith('{'):
        result['progress']=json.loads(result['note'])
        result['note']='正在下载'
    status=result['status']
    result['group']='ready' if status=='ready' else 'active' if status in ('working','queued','waiting','retry') else 'waiting'
    result['actions']={'choose':['choose','cancel'],'ready':['open'],'waiting':['retry','cancel'],
                       'retry':['retry','cancel']}.get(status,['cancel'])
    progress=result.get('progress',{})
    if (progress.get('total') or 0)>0:
        result['fraction']=min(1,max(0,progress.get('current',0)/progress['total']))
    return result | {
        'title':selected['title'],'kind':selected['kind'],'author':selected.get('author',''),
        'source':catalogue.public(selected)['source'] if selected.get('origin') else selected.get('source','按标题查找')}


def active():
    with store.db() as c:
        return [as_client(r) for r in c.execute(
            "SELECT * FROM reading_requests WHERE status!='cancelled' ORDER BY updated DESC,id")]


def wanted(title,kind,author='',work=''):
    title=' '.join(title.split())
    if not catalogue.normalized(title):
        raise ValueError('请输入书名或漫画名')
    return dict(id=store.uid('requested:'+kind+':'+catalogue.normalized(title)+':'+catalogue.normalized(author)),
                title=title,author=author,kind=kind,work=work)


def submit(selected,replace=''):
    key=selected['id']
    now=int(time.time())
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if replace:
            prior=c.execute("SELECT selection FROM reading_requests WHERE id=? AND status='choose'",
                            (replace,)).fetchone()
            if not prior or not selected.get('origin'):
                raise KeyError()
            wanted=json.loads(prior[0])
            if (selected['kind']!=wanted['kind'] or
                    not catalogue.exact_title(selected,wanted['title'])):
                raise KeyError()
            c.execute("UPDATE reading_requests SET status='cancelled',updated=? WHERE id=?",(now,replace))
            selected=dict(selected,work=wanted.get('work',''))
        old=c.execute('SELECT * FROM reading_requests WHERE id=?',(key,)).fetchone()
        if old and old['status']!='cancelled':
            return as_client(old)
        if selected.get('origin')=='wiki':
            # Keep queued requests usable by the previous reader on rollback.
            # Materialize a single listing only after its explicit selection.
            listing=sources.wiki_item(selected['title'],selected['ref'])
            if listing['id']!=key:
                raise KeyError()
            listing['author']=selected['author']
            if not c.execute('SELECT 1 FROM works WHERE id=?',(key,)).fetchone():
                store.upsert(c,listing)
            selected=dict(listing,work=selected.get('work',''))
        c.execute("""INSERT OR REPLACE INTO reading_requests(id,selection,status,due,updated)
            VALUES(?,?,'queued',?,?)""",(key,json.dumps(selected,ensure_ascii=False),now,now))
        result=as_client(c.execute('SELECT * FROM reading_requests WHERE id=?',(key,)).fetchone())
    wake.set()
    return result


def change(key,action):
    with store.db() as c:
        now=int(time.time())
        if action=='cancel':
            changed=c.execute("""UPDATE reading_requests SET status='cancelled',note='',token='',updated=?
                 WHERE id=? AND status NOT IN ('ready','cancelled')""",(now,key))
        elif action=='retry':
            changed=c.execute("""UPDATE reading_requests SET status='queued',note='',token='',due=?,updated=?
                 WHERE id=? AND status IN ('waiting','retry','choose')""",(now,now,key))
        else:
            raise ValueError()
        if not changed.rowcount:
            raise KeyError()
    wake.set()


def claim():
    now=int(time.time())
    token=uuid.uuid4().hex
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        job=c.execute("""SELECT * FROM reading_requests
            WHERE status IN ('queued','waiting','retry') AND due<=?
            ORDER BY due,updated LIMIT 1""",(now,)).fetchone()
        if not job:
            return
        c.execute("""UPDATE reading_requests SET status='working',attempts=attempts+1,
            updated=?,note='正在查找版本',token=? WHERE id=?""",(now,token,job['id']))
        return dict(job) | {'token':token}


def update(job,status,note,delay=0):
    now=int(time.time())
    with store.db() as c:
        changed=c.execute("""UPDATE reading_requests SET status=?,note=?,due=?,updated=?
            WHERE id=? AND token=? AND status='working'""",
            (status,note,now+delay,now,job['id'],job['token']))
        if not changed.rowcount:
            raise download.Cancelled()


def check_job(c,job):
    if not c.execute("SELECT 1 FROM reading_requests WHERE id=? AND token=? AND status='working'",
                     (job['id'],job['token'])).fetchone():
        raise download.Cancelled()


def finish(c,job,key):
    c.execute("""UPDATE reading_requests SET status='ready',work=?,note='已入库',updated=?,due=0,
        token='' WHERE id=?""",(key,int(time.time()),job['id']))
    requested=json.loads(job['selection'])
    if key in (requested.get('id'),requested.get('work')):
        c.execute('UPDATE state SET want=0 WHERE work=?',(key,))
    # A saved catalogue listing and the actual file have different identities.
    # Carry explicit intent forward only when it refers to this exact choice.
    for ref in {requested.get('work'),requested.get('id')} - {key,None,''}:
        saved=c.execute("""SELECT s.favorite,s.want,s.feedback FROM state s JOIN works w ON w.id=s.work
            WHERE w.id=? AND w.fmt IN ('listing','wanted')""",(ref,)).fetchone()
        if saved and (saved['favorite'] or saved['feedback'] in ('收获','喜欢')):
            c.execute("INSERT OR IGNORE INTO state(work) VALUES(?)",(key,))
            c.execute("""UPDATE state SET favorite=max(favorite,?),feedback=CASE
                WHEN feedback='' THEN ? ELSE feedback END WHERE work=?""",
                (saved['favorite'],saved['feedback'] if saved['feedback'] in ('喜欢','收获') else '',key))
        if saved:
            c.execute("UPDATE state SET want=0,favorite=0,feedback=CASE WHEN feedback IN ('喜欢','收获') THEN '' ELSE feedback END WHERE work=?",(ref,))


def same_author(row,wanted):
    name=catalogue.normalized(wanted.get('author',''))
    return not name or (name==catalogue.normalized(row.get('author','')))


def resolve(job,requested):
    if requested.get('origin'):
        return requested
    if requested.get('source')=='维基文库':
        return requested
    # Never choose a different volume or author based on partial text similarity.
    title=catalogue.normalized(requested['title'])
    with store.db() as c:
        rows=c.execute("""SELECT id,title,author,source,fmt FROM works
                     WHERE active=1 AND kind=? AND fmt!='wanted' AND source!='家庭藏书'""",(requested['kind'],)).fetchall()
    matches=[dict(x) for x in rows if catalogue.normalized(x['title'])==title and same_author(dict(x),requested)]
    local=[x for x in matches if x['fmt']!='listing'
           and (x['source']!='维基文库' or x['id']==requested.get('work'))]
    if len(local)==1:
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            check_job(c,job)
            finish(c,job,local[0]['id'])
        return
    versions=catalogue.find(requested['title'],requested['kind'],exact=True,limit=24)
    eligible=[x for x in versions if same_author(x,requested)]
    if len(eligible)==1:
        if eligible[0]['origin']=='wiki' and requested.get('work')!=eligible[0]['id']:
            update(job,'choose','只找到同名单篇，请确认是否要读这一篇')
            return
        return eligible[0]
    wiki=[x for x in matches if x['source']=='维基文库' and x['fmt']=='listing'
          and x['id']==requested.get('work')]
    if not eligible and len(wiki)==1:
        return wiki[0]
    if len(eligible)>1 or versions or len(local)>1:
        update(job,'choose','发现同名或不同作者的版本，请选定具体版本')
    else:
        update(job,'waiting','当前来源还没有匹配的版本，每天自动再查',86400)


def progress_writer(job):
    # Write only while the same worker still owns the job. The normal status
    # transition clears byte counters on cancellation, retry or verification.
    previous=None
    def report(current,total,unit):
        nonlocal previous
        now=time.monotonic()
        if previous is not None and now-previous<.6 and current!=total:
            return
        previous=now
        update(job,'working',json.dumps(dict(current=current,total=total,unit=unit)))
    return report


def process(job,stop):
    requested=json.loads(job['selection'])
    last=0
    def check():
        nonlocal last
        if stop.is_set():
            raise download.Cancelled()
        if time.monotonic()-last>.35:
            with store.db() as c:
                check_job(c,job)
            last=time.monotonic()
    check()
    row=resolve(job,requested)
    if not row:
        return
    if row.get('source')=='维基文库' or row.get('origin')=='wiki':
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            check_job(c,job)
            if c.execute("""SELECT 1 FROM works WHERE id=? AND source='维基文库'
                        AND active=1 AND fmt='text' AND length(body)>0""",(row['id'],)).fetchone():
                finish(c,job,row['id'])
                return
        update(job,'working','正在获取正文')
        if row.get('origin')=='wiki':
            known=sources.wiki_item(row['title'],row['ref'])
            if known['id']!=row['id']:
                raise ValueError('Mismatched text')
            known['author']=row['author']
        else:
            known=store.one(row['id'])
        text=sources.extract(sources.fetch(known['url'],{sources.WIKI}),sources.WIKI)
        if not text:
            raise download.Unavailable('暂时没有可读正文')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            check_job(c,job)
            if not c.execute("SELECT 1 FROM works WHERE id=?",(row['id'],)).fetchone():
                store.upsert(c,known)
            c.execute("""UPDATE works SET fmt='text',body=?,excerpt=?,day=?
                         WHERE id=? AND fmt='listing'""",(text,text[:1500],store.today(),row['id']))
            finish(c,job,row['id'])
        return
    info=catalogue.public(row)
    with store.db() as c:
        c.execute('BEGIN IMMEDIATE')
        check_job(c,job)
        existing=c.execute("SELECT id FROM works WHERE url=? AND fmt IN ('epub','pdf','cbz') AND active=1",
                           (info['url'],)).fetchone()
        if existing:
            finish(c,job,existing[0])
            return
    update(job,'working','正在下载'+info['format'])
    ext='.'+info['format'].lower()
    with tempfile.TemporaryDirectory(dir=store.root(),prefix='incoming-') as tmp:
        path=Path(tmp)/('edition'+ext)
        caption=download.fetch(row,path,check,report=progress_writer(job))
        check()
        update(job,'working','正在校验和入库')
        key=file_id(path)
        item=describe(path,key)
        if ext=='.epub' and not (item.get('excerpt') or item.get('body')):
            raise ValueError('No readable preview')
        dest=store.imports()/(key+ext)
        item.update(location=dest.name,source='自动获取',url=info['url'],kind=row['kind'],
                    title=row['title'],author=info['author'] or item['author'],day=store.today())
        if ext=='.cbz':
            item['excerpt']=caption or info['source']+' · '+str(item['units'])+' 页'
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            check_job(c,job)
            if not c.execute('SELECT 1 FROM works WHERE id=? AND active=1',(key,)).fetchone():
                if dest.exists():
                    if dest.is_symlink() or file_id(dest)!=key:
                        raise ValueError('File conflict')
                else:
                    os.link(path,dest)
                store.upsert(c,item)
            finish(c,job,key)


def process_one(stop):
    job=claim()
    if not job:
        return False
    try:
        try:
            process(job,stop)
        except download.Unavailable as exc:
            update(job,'waiting',str(exc)+'，每天自动再查',86400)
        except download.Cancelled:
            raise
        except Exception as exc:
            logging.warning('Acquisition will retry (%s)',type(exc).__name__)
            delay=(180,1800,10800,86400)[min(3,job['attempts'])]
            detail='文件校验未通过，未入库' if isinstance(exc,(ValueError,KeyError)) else '来源暂时不可用'
            update(job,'retry',detail+'，将自动重试',delay)
    except download.Cancelled:
        pass
    return True


def worker(stop):
    # Held for the worker's lifetime. Only its successor may reclaim interrupted jobs.
    with (store.root()/'acquisition.lock').open('a') as lease:
        while not stop.is_set():
            try:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                stop.wait(3)
        if stop.is_set():
            return
        with store.db() as c:
            c.execute("""UPDATE reading_requests SET status='queued',token='',due=0,
                      note='继续未完成的请求' WHERE status='working'""")
        # A power loss may have left an unpublished partial file in this private directory.
        for path in store.root().glob('incoming-????????'):
            if path.is_dir() and not path.is_symlink():
                for f in path.iterdir():
                    if f.name in ('edition.epub','edition.pdf','edition.cbz') and f.is_file():
                        f.unlink()
                if not any(path.iterdir()):
                    path.rmdir()
        while not stop.is_set():
            try:
                wake.clear()
                if process_one(stop):
                    continue
            except Exception as exc:
                logging.error('Acquisition queue unavailable (%s)',type(exc).__name__)
            wake.wait(6)


@contextmanager
def running():
    setup()
    stop=threading.Event()
    thread=threading.Thread(target=worker,args=(stop,),name='reading-download',daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        wake.set()
        thread.join(timeout=3)
