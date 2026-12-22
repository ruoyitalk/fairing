"""Local catalogue. State stays independent of a changing feed or file name."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from datetime import datetime, timezone, timedelta

from .library import EXT, describe, file_id, norm

TZ = timezone(timedelta(hours=8))


def today():
    return datetime.now(TZ).date().isoformat()


def uid(s):
    return sha256(s.encode()).hexdigest()[:32]


def root():
    return Path(os.environ['READING_DIR'])


def books():
    return Path(os.environ['BOOKS_DIR'])


def imports():
    return root()/'files'


@contextmanager
def db():
    conn = sqlite3.connect(root()/'reading.sqlite', timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def setup_ratings(c):
    c.execute("""CREATE TABLE IF NOT EXISTS book_ratings(
            work TEXT PRIMARY KEY REFERENCES works(id), stars INTEGER NOT NULL DEFAULT 0,
            review TEXT NOT NULL DEFAULT '', subject TEXT UNIQUE,
            reading INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0);""")


def setup():
    root().mkdir(parents=True, exist_ok=True)
    imports().mkdir(exist_ok=True)
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript("""
        CREATE TABLE IF NOT EXISTS works(
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, fmt TEXT NOT NULL, title TEXT NOT NULL,
          author TEXT DEFAULT '', source TEXT DEFAULT '', url TEXT DEFAULT '', day TEXT DEFAULT '',
          excerpt TEXT DEFAULT '', body TEXT DEFAULT '', preview INTEGER DEFAULT 0, units INTEGER DEFAULT 0,
          cover INTEGER DEFAULT 0, location TEXT DEFAULT '', added INTEGER NOT NULL, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS files(
          name TEXT PRIMARY KEY, size INTEGER, stamp INTEGER, work TEXT REFERENCES works(id));
        CREATE TABLE IF NOT EXISTS state(
          work TEXT PRIMARY KEY REFERENCES works(id), favorite INTEGER DEFAULT 0, want INTEGER DEFAULT 0,
          feedback TEXT DEFAULT '', finished INTEGER DEFAULT 0,
          position TEXT DEFAULT '', rev INTEGER DEFAULT 0, touched INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sources(
          source TEXT PRIMARY KEY, last_run TEXT, articles INTEGER, result TEXT);
        CREATE INDEX IF NOT EXISTS by_day ON works(day,added);
        """)
        setup_ratings(c)


def upsert(c,item):
    d = dict(item,added=int(time.time()),active=1)
    keys = ','.join(d)
    vals = ','.join(':'+k for k in d)
    update = ','.join(k+'=excluded.'+k for k in d if k not in ('id','added'))
    c.execute(f'INSERT INTO works ({keys}) VALUES ({vals}) ON CONFLICT(id) DO UPDATE SET {update}',d)


def original_files():
    for f in sorted(books().iterdir()):
        if f.is_file() and not f.is_symlink() and f.suffix.lower() in EXT:
            yield f


def path_for(row):
    if row['location'] != Path(row['location']).name or row['fmt'] not in ('epub','pdf','cbz'):
        raise ValueError('Invalid location')
    path = (imports() if row['source'] in ('手动导入','自动获取') else books()) / row['location']
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError()
    return path


def index():
    setup()
    paths = list(original_files())
    if not paths:
        raise ValueError("Original library is empty or not mounted")
    with db() as c:
        known = {f['name']:f for f in c.execute('SELECT * FROM files')}
    failures = []
    changed = []
    for path in paths:
        st = path.stat()
        old = known.get(path.name)
        if old and old['size']==st.st_size and old['stamp']==st.st_mtime_ns:
            continue
        try:
            row = describe(path,file_id(path))
            changed.append((row,st.st_size,st.st_mtime_ns))
        except Exception as e:
            failures.append(type(e).__name__)
    if failures:
        raise ValueError(f'{len(failures)} unreadable files: {sorted(set(failures))}')
    with db() as c:
        for row,size,stamp in changed:
            upsert(c,row)
            c.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?)",
                      (row['location'],size,stamp,row['id']))
        stale = set(known)-{p.name for p in paths}
        c.executemany("DELETE FROM files WHERE name=?",[(f,) for f in stale])
        c.execute("""UPDATE works SET active=0 WHERE source='家庭藏书'
                     AND NOT EXISTS (SELECT 1 FROM files WHERE work=works.id)""")
        c.execute("""UPDATE works SET location=(SELECT min(name) FROM files WHERE work=works.id)
                     WHERE source='家庭藏书' AND active=1""")
        return {'originals':len(paths),'parsed':len(changed),
                'unique':c.execute("SELECT count(DISTINCT work) FROM files").fetchone()[0]}


def one(key):
    with db() as c:
        row=c.execute('SELECT * FROM works WHERE id=? AND active=1',(key,)).fetchone()
        if row is None:
            raise KeyError()
        return dict(row)


def catalogue():
    with db() as c:
        rows=c.execute("""SELECT w.id,kind,fmt,title,author,source,url,day,excerpt,preview,units,cover,
            length(body) AS length,added,favorite,want,feedback,finished,position,rev,touched,
            COALESCE(b.stars,0) AS stars,COALESCE(b.subject,'') AS doubanSubject
            FROM works w LEFT JOIN state s ON s.work=w.id LEFT JOIN book_ratings b ON b.work=w.id WHERE active=1
            ORDER BY day DESC, added DESC,title""").fetchall()
        out=[]
        for row in rows:
            d=dict(row)
            d["image_pages"]=d["fmt"]=="epub" and bool(d["length"])
            d.update(position=json.loads(d['position'] or 'null'),rev=d['rev'] or 0)
            out.append(d)
        return out


def save(key, changes):
    permitted={'favorite','want','finished','feedback','position','rev'}
    if not changes or set(changes)-permitted or set(changes)=={'rev'}:
        raise ValueError()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM works WHERE id=? AND active=1",(key,)).fetchone():
            raise KeyError()
        c.execute("INSERT OR IGNORE INTO state(work) VALUES(?)",(key,))
        current=c.execute('SELECT rev FROM state WHERE work=?',(key,)).fetchone()[0]
        if 'position' in changes:
            if changes.pop('rev',None)!=current:
                return None
            changes.update(touched=int(time.time()*1000),rev=current+1,
                           position=json.dumps(changes['position'],ensure_ascii=False))
        else:
            changes.pop('rev',None)
        if changes.get('finished'):
            changes['want']=False
        if changes.get('want') and c.execute('SELECT finished FROM state WHERE work=?',(key,)).fetchone()[0]:
            raise ValueError('Already finished')
        fields=','.join(f'{k}=?' for k in changes)
        c.execute('UPDATE state SET '+fields+' WHERE work=?',(*changes.values(),key))
        return changes.get('rev',current)
