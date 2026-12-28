"""Read-only, process-local enrichment of private originals and imports."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import threading
from zipfile import ZipFile

from . import store
from .library import Archive, render_picture

_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="local-preview")
_pending = set()
_cache = OrderedDict()
_revision = 0
_enabled = False


def revision():
    with _lock:
        return _revision


def byline(name):
    """Discard application names, URLs, generic accounts and publishing credits."""
    name=' '.join((name or '').split()).strip(' ·|,，;；')
    if (not 2<=len(name)<=80 or not re.search(r'[^\W\d_]',name)
            or re.search(r'[\x00-\x1f<>/@\\:=#\[\]]|https?|www\.|\.com\b|软件|制作|工作室|出版社|扫描|'
                         r'adobe|microsoft|acrobat|calibre|office|administrator|macbook|'
                         r'^(?:pc|admin|author|lenovo|owner|user\d*|default|unknown|untitled|system|'
                         r'windows?|anonymous|用户名|用户|佚名|未知|作者|个人|无)$',name,re.I)):
        return ''
    return name


def front_author(front):
    for line in front.splitlines()[:45]:
        m=re.fullmatch(r'(?:(?:by|written by)\s+|(?:作\s*者|著者|原著)\s*[:：]\s*)(.{2,60})',line,re.I)
        if m and (author:=byline(m[1])) and not re.search('[。,，!?！？]',author):
            return author
        m=re.fullmatch(r'(?:[（(【][^()（）【】]{1,8}[）)】]\s*)?([\u3400-\u9fff·]{2,10})\s*(?:编著|著)',line)
        if m:
            return byline(m[1])
    return ''


def pdf(path):
    # No file paths in argv, no application secrets or credentials in the
    # environment. Never load PDFium concurrently in the web process.
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return {}
        proc=subprocess.run([sys.executable,'-IB',str(Path(__file__).with_name('pdf_preview.py')),str(fd)],
                            pass_fds=(fd,),env={'LANG':'C.UTF-8'},stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=9)
    finally:
        os.close(fd)
    if proc.returncode or len(proc.stdout)>700_000:
        return {}
    data=json.loads(proc.stdout)
    front=data['front']
    author=front_author(front) or byline(data.get('author'))
    lines=[s for s in front.splitlines() if len(s)>6 and not re.search(
        r'(?:copyright|版权所有|电子书|网址|ISBN|@|www\.|https?://|图书在版编目|印刷|出版社|印次|书号|定价|责任编辑|\.{5})',s,re.I)]
    excerpt=' '.join(dict.fromkeys(lines))
    return {'image':b64decode(data.get('image',''),validate=True),'author':author,
            'excerpt':excerpt[:600] if len(excerpt)>=55 else '', 'pages':data.get('pages',0)}


def epub(path):
    with ZipFile(path) as z:
        book=Archive(z)
        front='\n'.join(book.text(i)[:1500] for i in range(min(3,len(book.docs)))
                        if z.getinfo(book.docs[i]).file_size<150_000)
        result={'author':byline(book.author) or front_author(front),
                'excerpt':' '.join(front.split())[:600] if len(front.strip())>=80 else ''}
        if book.cover:
            result['image']=render_picture(path)
        return result


def identify(row):
    path=store.path_for(row)
    st=path.stat()
    return (str(store.root()),row['id'],path,st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)


def generate(key,fmt):
    global _revision
    try:
        facts=pdf(key[2]) if fmt=='pdf' else epub(key[2])
    except Exception:
        # Invalid, locked, missing or unsupported files keep their text cover.
        facts={}
    with _lock:
        _pending.discard(key)
        _cache[key]=facts
        if len(_cache)>512:
            _cache.popitem(last=False)
        if facts:
            _revision+=1


def lookup(row, schedule=False):
    try:
        key=identify(row)
    except (KeyError,ValueError,OSError):
        return {}
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        if schedule and _enabled and key not in _pending and len(_pending)<128:
            _pending.add(key)
            _pool.submit(generate,key,row['fmt'])
    return {}


def enrich(items):
    targets={t['id']:t for t in items if t.get('fmt')=='pdf' or (t.get('fmt')=='epub' and
             not all(t.get(k) for k in ('author','excerpt','cover')))}
    if not targets:
        return
    with store.db() as db:
        rows=db.execute("SELECT id,fmt,source,location FROM works WHERE active=1 AND fmt IN ('pdf','epub')").fetchall()
    for row in rows:
        item=targets.get(row['id'])
        if not item:
            continue
        facts=lookup(row,True)
        if facts.get('image'):
            item['cover']=1
        for field in ('author','excerpt','pages'):
            if facts.get(field) and not item.get(field):
                item[field]=facts[field]


def start():
    global _enabled
    _enabled=True
    try:
        enrich(store.catalogue())
    except (OSError, KeyError, ValueError, sqlite3.Error):
        # First-run databases may be created by a separate index job.
        return
