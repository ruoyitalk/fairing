"""Book ratings live next to reading state, independently of files and bookmarks."""
import hashlib
import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from . import store

api = APIRouter(prefix='/works/{key}')


def setup():
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS book_ratings(
            work TEXT PRIMARY KEY REFERENCES works(id), stars INTEGER NOT NULL DEFAULT 0,
            review TEXT NOT NULL DEFAULT '', subject TEXT UNIQUE,
            reading INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0)""")


def enrich(items):
    """Read one snapshot of personal signals without sending notes to the catalogue."""
    with store.db() as db:
        values={r['work']:(r['stars'],r['subject']) for r in db.execute(
            'SELECT work,stars,subject FROM book_ratings WHERE stars>0 OR subject IS NOT NULL')}
    for item in items:
        if item['id'] in values:
            item['stars'],item['doubanSubject']=values[item['id']]


class Edit(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    stamp: str = Field(min_length=64, max_length=64)
    stars: int = Field(ge=0, le=5)
    review: str = Field(max_length=500)


class Import(Edit):
    subject: str = Field(pattern=r'^[0-9]{4,12}$')
    status: Literal['wish', 'do', 'collect', 'none']
    bindOnly: bool


def snapshot(db, key):
    r = db.execute("""SELECT w.title,w.author,s.position,s.want,s.finished,s.rev,
                      b.stars,b.review,b.subject,b.reading,b.version
                      FROM works w LEFT JOIN state s ON s.work=w.id
                      LEFT JOIN book_ratings b ON b.work=w.id
                      WHERE w.id=? AND w.active=1 AND w.kind IN ('book','comic')""",(key,)).fetchone()
    if r is None:
        raise HTTPException(404,'未找到书架上的这本书')
    seen = bool(r['finished'])
    saved = not seen and bool(r['want'])
    reading = not seen and not saved and bool(r['reading'] or r['position'] not in ('',None,'null'))
    local = dict(seen=seen, saved=saved, watching=reading, stars=r['stars'] or 0, review=r['review'] or '')
    stamp = hashlib.sha256(json.dumps([key,*r],ensure_ascii=False).encode()).hexdigest()
    return dict(title=r['title'], author=r['author'] or '', subject=r['subject'] or '',
                stamp=stamp, local=local)


def state_notice(key, rev, target, response):
    # The shared state endpoint also serves articles. Only an explicit, current
    # book edit may produce a signal for the private Douban reconciler.
    with store.db() as db:
        row=db.execute("""SELECT s.finished,s.want,b.stars FROM works w
                       JOIN state s ON s.work=w.id LEFT JOIN book_ratings b ON b.work=w.id
                       WHERE w.id=? AND w.kind IN ('book','comic') AND w.active=1 AND s.rev=?""",
                       (key,rev)).fetchone()
    if row is None:
        return
    if target=='clear':
        response.headers['X-Reading-Change']='clear'
    elif target==('collect' if row['finished'] else 'wish' if row['want'] else ''):
        response.headers['X-Reading-Change']='mark'
        response.headers['X-Reading-Signal']=f"{target}:{row['stars'] or 0}"


@api.get('/rating')
def rating(key: str, subject: str = ''):
    with store.db() as db:
        if subject and db.execute('SELECT 1 FROM book_ratings WHERE subject=? AND work<>?',(subject,key)).fetchone():
            raise HTTPException(409,'该豆瓣版本已关联另一本书')
        return snapshot(db,key)


def update(key, edit, sync, response=None):
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        current = snapshot(db,key)
        old = current['local']
        if edit.stamp != current['stamp']:
            raise HTTPException(409,'另一台设备已有更新，请重新打开')
        subject = current['subject'] or None
        status = None
        if sync:
            if subject and subject != edit.subject:
                raise HTTPException(409,'书籍版本已改变，请重新比对')
            subject = edit.subject
            if edit.bindOnly:
                if (edit.stars,edit.review) != (old['stars'],old['review']):
                    raise HTTPException(409,'本地评价已变化')
            else:
                status = edit.status
                if status == 'none' or (not edit.stars and old['stars']) or (edit.stars and status!='collect'):
                    raise HTTPException(409,'请保留已有评分')
        if status:
            # Never move a page or change a bookmark, favourite or feedback on sync.
            db.execute('INSERT OR IGNORE INTO state(work) VALUES(?)',(key,))
            db.execute("""UPDATE state SET finished=?,want=?,rev=rev+1 WHERE work=?""",
                       (status=='collect',status=='wish',key))
        try:
            db.execute("""INSERT INTO book_ratings(work,stars,review,subject,reading,version)
                          VALUES(?,?,?,?,?,1) ON CONFLICT(work) DO UPDATE SET
                          stars=excluded.stars,review=excluded.review,subject=excluded.subject,
                          reading=CASE WHEN ? THEN excluded.reading ELSE book_ratings.reading END,
                          version=book_ratings.version+1""",
                       (key,edit.stars,edit.review,subject,status=='do',status is not None))
        except sqlite3.IntegrityError:
            raise HTTPException(409,'该豆瓣版本已关联另一本书')
        if response is not None and old['seen'] and edit.stars!=old['stars']:
            response.headers['X-Reading-Change']='mark' if edit.stars else 'clear'
            if edit.stars:
                response.headers['X-Reading-Signal']=f'collect:{edit.stars}'
        return snapshot(db,key)


@api.post('/rating')
def save_rating(key: str, edit: Edit, response: Response):
    return update(key,edit,False,response)


# Private socket only. The household gateway never forwards this path.
@api.post('/douban')
def apply_douban(key: str, edit: Import):
    return update(key,edit,True)
