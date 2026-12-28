"""One bounded, authenticated-socket-only reading snapshot per library."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import threading
import time

from fastapi.responses import Response

from . import previews, store

_lock=threading.Lock()
_saved=None


def signature():
    root=store.root()
    # A commit may reside solely in the WAL while another client is connected.
    # Never attach a result to a revision changed during its computation.
    paths=[root/name for name in ('reading.sqlite','public-catalogue.sqlite','article-pictures.sqlite3')]
    paths+=[p.with_name(p.name+'-wal') for p in paths]
    if base:=os.environ.get('DATA_DIR'):
        paths.append(Path(base)/'data'/'feedback.jsonl')
    values=[]
    for path in paths:
        try:
            s=path.stat()
            values.append((s.st_ino,s.st_size,s.st_mtime_ns) if s.st_size else None)
        except FileNotFoundError:
            values.append(None)
    return root,store.today(),previews.revision(),tuple(values)


def encode(build):
    global _saved
    with _lock:
        fingerprint=signature()
        if _saved and _saved[0]==fingerprint and 0<=time.monotonic()-_saved[1]<60:
            return _saved[2]
        data=build()
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
        token=hashlib.sha256(raw).hexdigest()[:32]
        raw=b'{"snapshot":"'+token.encode()+b'",'+raw[1:]
        result=token,raw,gzip.compress(raw,compresslevel=3,mtime=0)
        if signature()==fingerprint:
            _saved=(fingerprint,time.monotonic(),result)
        else:
            _saved=None
        return result


def serve(build, since, compress):
    token,raw,packed=encode(build)
    headers={'Cache-Control':'private, no-store','Vary':'Accept-Encoding'}
    if since and since==token:
        raw=b'{"unchanged":true,"snapshot":"'+token.encode()+b'"}'
    elif compress:
        headers['Content-Encoding']='gzip'
        raw=packed
    return Response(raw,headers=headers,media_type='application/json')
