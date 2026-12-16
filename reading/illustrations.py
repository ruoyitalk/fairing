"""Public article illustrations, independent of text, annotations and translation offsets.

Only the existing collection job (or an explicit backfill) contacts publishers.
The reader can only ask for a locally re-encoded image belonging to this text.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from difflib import SequenceMatcher
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageOps
import requests

from . import sources, store

# Image hosts are scoped per publication, including every redirect.
CDN = {
    **{name: {'imgpai.thepaper.cn', 'image.thepaper.cn'} for name in sources.CHANNELS},
    '少数派': {'cdnfile.sspai.com', 'cdn.sspai.com'},
    '豆瓣书评': {f'img{n}.doubanio.com' for n in (1, 2, 3, 9)},
    'Aeon': {'images.aeonmedia.co'}, 'Psyche': {'images.aeonmedia.co'},
    'One Useful Thing': {'substackcdn.com'}, 'Matt Stoller (BIG)': {'substackcdn.com'},
    '钛媒体': {'images.tmtpost.com'},
}
MAX_COUNT = 32
MAX_ITEM = 620 * 1024
MAX_ARTICLE = 8 * 1024**2
MAX_CACHE = 192 * 1024**2
NOISE = re.compile(
    r'avatar|portrait__|headshot|author|comment|advert|social|sponsor|subscribe|newsletter|banner|'
    r'promo|recommend|related|post-card|profile|tease|videos?-|user__card|share|footer|after-episode|group/card|'
    r'二维码|扫码|公众号|^(?:logo|icon)$|(?:^|[-_\s])(?:ad|ads|sidebar|logo|icon|byline|card)(?:$|[-_\s/])',
    re.I)


def display_copy(original, src, link):
    """Prefer the publisher's resize of the same asset over a large camera original."""
    if original.netloc not in CDN['少数派'] or original.query:
        return original
    if not src or len(src)>3000 or any(c in src for c in ('\\','\r','\n')):
        return original
    try:
        small=urlsplit(urljoin(link,src))
    except ValueError:
        return original
    if (small.scheme in ('http','https') and small.netloc==original.netloc and small.path==original.path
            and re.search(r'imageView|imageMogr|resize|thumbnail',small.query)):
        return small
    return original


def image_url(node, link, hosts):
    for attr in ('data-original', 'data-src', 'data-lazy-src', 'data-actualsrc', 'data-lazy', 'src'):
        val = node.get(attr, '').strip()
        if not val or len(val)>3000 or any(c in val for c in ('\\','\r','\n')):
            continue
        try:
            url = urlsplit(urljoin(link, val))
        except ValueError:
            continue
        if url.scheme in ('https','http') and url.netloc in hosts and url.path not in ('','/'):
            if not re.search(r'(?:\.svg$|/avatars?/|/(?:pixel|spacer|loading|blank)\.)',url.path,re.I):
                if attr=='data-original':
                    url=display_copy(url,node.get('src','').strip(),link)
                return url._replace(scheme='https',fragment='').geturl()
    return ''


def in_story(node, area):
    if NOISE.search(node.get('alt','')):
        return False
    figure = node.find_parent('figure')
    slide = node.has_attr('data-lazy') and node.find_parent('div',class_='slide__inner')
    for p in (node, *node.parents):
        if p is area:
            break
        label = ' '.join([p.get('id',''), *p.get('class',[])])
        if p.name in ('aside','nav','header','footer','button') or p.has_attr('hidden') or NOISE.search(label):
            return False
        if not figure and not slide and (p.name == 'a' or 'pencraft' in label):
            # Linked teasers and profile pictures in the footer are not article illustrations.
            href = p.get('href', '')
            if href and not re.search(r'\.(?:webp|jpe?g|png|gif|avif)(?:[?#]|$)', href, re.I):
                return False
            if 'pencraft' in label:
                return False
    return True


def candidates(raw, row, hosts):
    """Locate figures at paragraph boundaries. Never replace a stored paragraph."""
    tags=[]
    fresh = sources.extract(raw, urlsplit(row['url']).netloc, layout=tags)
    if not fresh or not tags:
        return None
    area=tags.pop()
    old, new = row['body'].split('\n\n'), fresh.split('\n\n')
    if len(tags)!=len(new) or len(new)>12000:
        return None
    # A heading/counter can change on a live page. Match exact neighbouring
    # paragraphs in order and skip unstable gaps instead of guessing an offset.
    if new == old:
        same = dict(enumerate(range(len(new))))
    else:
        matcher = SequenceMatcher(None, new, old)
        if matcher.ratio() < .90:
            return None
        same = {a+i:b+i for a,b,n in matcher.get_matching_blocks() for i in range(n)}
    offsets=[0]
    for line in old:
        offsets.append(offsets[-1]+len(line)+2)
    offsets[-1]=len(row['body'])
    indices={id(t):i for i,t in enumerate(tags)}
    seen=set()
    output=[]
    # A topic on the outer article (e.g. social history) can match a
    # sharing widget. Restrict image checks to the actual story body.
    story=area.select_one('.entry-content') or area
    gap=0
    for node in area.find_all(True):
        if id(node) in indices:
            gap=indices[id(node)]+1
        if node.name!='img' or (story is not area and not any(p is story for p in node.parents)):
            continue
        if not in_story(node,story):
            continue
        before=same.get(gap-1) if gap else -1
        after=same.get(gap) if gap<len(new) else len(old)
        if before is None or after is None or before+1!=after:
            continue
        url=image_url(node,row['url'],hosts)
        if not url or url in seen:
            continue
        figure=node.find_parent('figure')
        cap=figure.find('figcaption') if figure else None
        caption=sources.clean(cap.get_text(' ',strip=True))[:240] if cap else ''
        if caption in old:
            caption=''
        alt=sources.clean(node.get('alt',''))[:160]
        if NOISE.search(caption):
            continue
        if re.search(r'https?://|\.(?:jpg|webp|png)$',alt,re.I):
            alt=''
        output.append((url,offsets[after],caption,alt))
        seen.add(url)
        if len(output)>=MAX_COUNT:
            break
    return output


def raster(data):
    """Drop scripts, tracking pixels, EXIF and embedded thumbnails; keep one bounded frame."""
    allowed=set(Image.registered_extensions().values()) & {'JPEG','PNG','WEBP','GIF','AVIF'}
    with Image.open(BytesIO(data), formats=tuple(allowed)) as im:
        if min(im.size)<90 or max(im.size)<230 or im.width*im.height>20_000_000:
            return None
        im.thumbnail((1440,2160),Image.Resampling.LANCZOS)
        pic=ImageOps.exif_transpose(im)
        if pic.mode in ('P','RGBA','LA') or 'transparency' in pic.info:
            rgba=pic.convert('RGBA')
            pic=Image.new('RGB',rgba.size,'white')
            pic.paste(rgba,mask=rgba.getchannel('A'))
        else:
            pic=pic.convert('RGB')
        pic.info.clear()
        for quality in (84,70,55):
            buf=BytesIO()
            pic.save(buf,'JPEG',quality=quality)
            if buf.tell()<=MAX_ITEM:
                return pic.width,pic.height,buf.getvalue()
    return None


def cache_path() -> Path:
    return store.root()/'article-pictures.sqlite3'


def lookup(row, figure=None):
    path=cache_path()
    if row['kind']!='article' or not path.is_file() or path.is_symlink():
        return [] if figure is None else None
    identity=(row['id'],store.uid(row['body']))
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.row_factory=sqlite3.Row
            if figure is not None:
                result=db.execute('SELECT jpeg FROM pictures WHERE work=? AND digest=? AND id=?',
                                  (*identity,figure)).fetchone()
                return result[0] if result else None
            images=db.execute("""SELECT id,at,width,height,caption,alt FROM pictures
                                 WHERE work=? AND digest=? ORDER BY seq""",identity)
            return [dict(i) for i in images]
    except sqlite3.Error:
        # A cache miss must not block access to the text.
        return [] if figure is None else None


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS checked(
          work TEXT PRIMARY KEY, digest TEXT, again INTEGER, touched INTEGER);
        CREATE TABLE IF NOT EXISTS pictures(
          work TEXT, digest TEXT, id TEXT, seq INTEGER, at INTEGER, width INTEGER, height INTEGER,
          caption TEXT, alt TEXT, jpeg BLOB, PRIMARY KEY(work,id));
    """)


def put(db, row, pictures, retry):
    now=int(time.time())
    key=row['id']
    digest=store.uid(row['body'])
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT OR REPLACE INTO checked VALUES(?,?,?,?)',
                   (key,digest,now+86400 if retry else 0,now))
        if not pictures and retry:
            return
        db.execute('DELETE FROM pictures WHERE work=?',(key,))
        for i,(at,caption,alt,w,h,data) in enumerate(pictures):
            ident=store.uid(f'{i}/{at}/'+hashlib.sha256(data).hexdigest())
            db.execute('INSERT INTO pictures VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (key,digest,ident,i,at,w,h,caption,alt,data))
        total=db.execute('SELECT coalesce(sum(length(jpeg)),0) FROM pictures').fetchone()[0]
        while total>MAX_CACHE:
            first=db.execute("""SELECT p.work,sum(length(p.jpeg)) FROM pictures p
                          JOIN checked c USING(work) GROUP BY p.work ORDER BY c.touched,p.work LIMIT 1""").fetchone()
            if first is None:
                break
            db.execute('DELETE FROM pictures WHERE work=?',(first[0],))
            total-=first[1]


def refresh(limit=12, seconds=90, *, recheck=()):
    """A bounded pass for new articles; failures are independent of the regular index."""
    deadline=time.monotonic()+seconds
    stats=dict(checked=0,illustrated=0,empty=0,unmatched=0,retry=0)
    path=cache_path()
    if path.is_symlink():
        raise OSError('Invalid illustration cache')
    with closing(sqlite3.connect(path,timeout=10)) as db:
        setup(db)
        with store.db() as main:
            rows=main.execute("""SELECT id,url,source,body FROM works WHERE active=1
                                AND kind='article' AND fmt='text' AND body!=''
                                ORDER BY added DESC,id""").fetchall()
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row in rows:
                if stats['checked']>=limit or time.monotonic()>=deadline:
                    break
                if recheck and row['source'] not in recheck:
                    continue
                publishers=sources.PUBLISHERS.get(row['source'])
                if not publishers or store.uid(row['url'])!=row['id'] or urlsplit(row['url']).netloc not in publishers:
                    continue
                old=db.execute('SELECT digest,again FROM checked WHERE work=?',(row['id'],)).fetchone()
                if not recheck and old and old[0]==store.uid(row['body']) and (not old[1] or old[1]>time.time()):
                    continue
                stats['checked']+=1
                hosts=publishers | CDN.get(row['source'],set())
                try:
                    raw=sources.fetch(row['url'],publishers)
                    choices=candidates(raw,row,hosts)
                except (ValueError,requests.RequestException):
                    choices=None
                if choices is None:
                    stats['unmatched']+=1
                    put(db,row,[],True)
                    continue

                def download(choice):
                    url,at,caption,alt=choice
                    if time.monotonic()>=deadline:
                        return False
                    try:
                        options={}
                        if row['source'] in ('少数派','豆瓣书评') and urlsplit(url).netloc not in publishers:
                            options['publisher']=urlsplit(row['url']).netloc
                        pic=raster(sources.fetch(url,hosts,illustration=True,**options))
                    except sources.ResponseTooLarge:
                        return None
                    except (ValueError,OSError,requests.RequestException,Image.DecompressionBombError):
                        return False
                    return (at,caption,alt,*pic) if pic else None

                pictures=[]
                size=0
                retry=False
                for candidate in pool.map(download,choices):
                    if candidate is False:
                        retry=True
                    if not candidate or size+len(candidate[-1])>MAX_ARTICLE:
                        continue
                    pictures.append(candidate)
                    size+=len(candidate[-1])
                # A retry never replaces a more complete set for the same text.
                if retry and len(pictures)<db.execute(
                        'SELECT count(*) FROM pictures WHERE work=? AND digest=?',
                        (row['id'],store.uid(row['body']))).fetchone()[0]:
                    pictures=[]
                put(db,row,pictures,retry)
                stats['retry']+=int(retry)
                stats['illustrated' if pictures else 'empty']+=1
        stats['articles'],stats['photos'],stats['bytes']=db.execute(
            'SELECT count(DISTINCT work),count(*),coalesce(sum(length(jpeg)),0) FROM pictures').fetchone()
    return stats


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Fill the private public-article illustration cache')
    parser.add_argument('--limit',type=int,default=12)
    parser.add_argument('--seconds',type=int,default=90)
    parser.add_argument('--recheck-source',action='append',choices=sorted(sources.PUBLISHERS),default=[])
    args=parser.parse_args()
    print(json.dumps(refresh(limit=args.limit,seconds=args.seconds,recheck=args.recheck_source)))
