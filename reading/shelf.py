"""Separate the read-only reference library, personal reading and orderable books."""
from functools import lru_cache
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZipFile

from PIL import Image

from . import catalogue, market, store
from .library import norm
from .selection import SELECTION, APPROACHABLE, CLASSICAL, STORIES


@lru_cache(maxsize=256)
def _generated_cover(path,stamp,ref):
    """Gutenberg's numbered, generated cover is a placeholder. Keep real artwork."""
    with ZipFile(path) as archive:
        return any(re.fullmatch(r'OEBPS/\d+_'+re.escape(ref)+r'-cover\.png',name)
                   for name in archive.namelist())


def has_placeholder(row,ref):
    if (row.get('source')!='自动获取' or row['fmt']!='epub' or not row.get('cover')
            or row.get('image_pages') or not re.fullmatch('[a-f0-9]{32}',row['id'])):
        return False
    file=store.imports()/(row['id']+'.epub')
    try:
        if file.is_symlink():
            return False
        info=file.stat()
        return _generated_cover(file,(info.st_size,info.st_mtime_ns),ref)
    except (OSError,ValueError,BadZipFile):
        return False


@lru_cache(maxsize=8)
def _old_test_book(path, stamp):
    # The old smoke test uploaded precisely three identical, white 20px PNGs.
    # Do not hide real short comics or guess from a filename alone.
    if stamp[0] > 4096:
        return False
    with ZipFile(path) as archive:
        if archive.namelist()!=['0.png','1.png','2.png']:
            return False
        for entry in archive.infolist():
            if entry.file_size>512:
                return False
            with Image.open(BytesIO(archive.read(entry))) as page:
                if page.size!=(20,20) or page.mode!='RGB' or page.getextrema()!=((255,255),)*3:
                    return False
    return True


def archive_label(row):
    if row['source']=='家庭藏书':
        return '旧资料'
    if row['source']=='手动导入' and row['fmt']=='cbz' and row['units']==3:
        try:
            path=store.path_for(store.one(row['id']))
            info=path.stat()
            if _old_test_book(path,(info.st_size,info.st_mtime_ns)):
                return '验收样例'
        except (KeyError,ValueError,OSError,BadZipFile):
            pass
    return ''


def listing(edition):
    data=catalogue.public(edition)
    return dict(id=data['id'],kind=data['kind'],fmt='listing',source=data['source'],
                url=data['url'],title=data['title'],author=data['author'])


def reading_action(key, action, revision):
    """Complete, undo or restart with the same concurrency token as a page turn.

    Finishing preserves the last real place for undo. Restarting moves to the
    beginning. Neither operation changes the files, annotations or preferences.
    """
    from .bookmarks import place

    if action not in ('finish','undo','restart','unread') or revision is None:
        raise ValueError('Invalid reading action')
    current=place(key)
    if current['rev']!=revision:
        return None
    position=current['position']
    if action=='undo' and not current['finished']:
        raise ValueError('Not finished')
    if action=='restart':
        row=store.one(key)
        mode='comic' if row['fmt']=='cbz' or (row['fmt']=='epub' and row['body']) else (
            'pdf' if row['fmt']=='pdf' else 'text')
        position=dict(mode=mode,unit=0,offset=0,percent=0,cfi='')
    elif action=='unread':
        position=None
    # save() compares the revision again inside BEGIN IMMEDIATE.
    changes=dict(finished=action=='finish',position=position,rev=revision)
    if action=='finish':
        changes['want']=False
    return store.save(key,changes)


def mark(key,changes):
    # Viewing the catalogue never writes 82,000 book records into the library.
    try:
        return store.save(key,dict(changes))
    except KeyError:
        if not (store.root()/'public-catalogue.sqlite').is_file() or changes.keys()-{'feedback','favorite','want'}:
            raise
        edition=catalogue.get(key)
        if edition:
            item=listing(edition)
        else:
            notice=market.get(key)
            if not notice:
                raise
            item={k:notice[k] for k in ('id','kind','fmt','source','url','title','author')}
            item.update(day=notice['issued'],excerpt=notice['category'])
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM works WHERE id=?',(key,)).fetchone():
                store.upsert(c,item)
        return store.save(key,changes)


def public_choices(c,day):
    # Each Chinese work can be considered. Sample the much larger English
    # catalogue by topic using the stable, uniformly distributed edition IDs.
    # An older offline index may not have subject metadata until its next sync.
    picks={}
    def add(sql,args=()):
        for row in c.execute(sql,args):
            picks[row['id']]=row
    select='SELECT * FROM editions LEFT JOIN book_hints USING(id) WHERE '
    add(select+"language='中文' AND origin='pg'")
    add('SELECT * FROM short_editions')
    curated=[store.uid('pg:'+ref) for ref in SELECTION]
    add(select+'editions.id IN ('+','.join('?' for _ in curated)+')',curated)
    for topic,_ in catalogue.SHELVES:
        pivot=store.uid(day+topic)
        add("""SELECT * FROM book_hints JOIN editions USING(id)
               WHERE subject=? AND book_hints.id>=? AND language='en'
               ORDER BY book_hints.id LIMIT 10""",(topic,pivot))
    add("""SELECT * FROM book_hints JOIN editions USING(id)
           WHERE language='en' AND subject<>'' ORDER BY issued DESC,id LIMIT 12""")
    add(select+"origin='pepper' ORDER BY rank")
    return picks.values()


def identity(row):
    return row['kind'],catalogue.normalized(row['title']),catalogue.normalized(row.get('author',''))


def notice_candidates():
    """Searching announcements does not need articles, book text or reading positions."""
    with store.db() as c:
        rows=c.execute("""SELECT w.id,w.kind,w.title,w.author,w.fmt,w.source,w.url,w.units,s.feedback
                       FROM works w LEFT JOIN state s ON s.work=w.id
                       WHERE w.active=1 AND w.kind!='article' AND w.source!='家庭藏书'
                       AND w.fmt NOT IN ('listing','wanted')""").fetchall()
    items=[]
    for row in rows:
        item=dict(row)
        if archive_label(item):
            continue
        if item['url'].startswith('https://www.gutenberg.org/ebooks/'):
            item['author']=catalogue.author_name(item['author'])
        items.append(item)
    return items


def match_notices(notices,items):
    """An arrival is a title+author match, never an automatic order or ISBN claim."""
    if not notices:
        return
    readable={}
    for row in items:
        if row['kind']=='article' or row.get('archive') or row['source']=='家庭藏书':
            continue
        if row['fmt'] in ('listing','wanted'):
            continue
        readable.setdefault(identity(row)[:2],[]).append(row)
    with catalogue.database() as c:
        for notice in notices:
            kind,title,author=identity(notice)
            local=[r for r in readable.get((kind,title),[])
                   if not author or not r['author'] or identity(r)[2]==author]
            books=[r for r in local if r['source']!='维基文库']
            if len(books)==1 and author and books[0]['author']:
                notice['readable']=books[0]['id']
                continue
            matches=[dict(id=r['id'],title=r['title'],author=r['author'],
                          source=r['source'],format=r['fmt'].upper(),readable=True)
                     for r in books]
            # A single essay may share its title and author with an anthology.
            # Offer it separately, without satisfying an arrival for a book.
            shorts=[dict(id=r['id'],title=r['title'],author=r['author'],
                         source=r['source'],format='短篇',readable=True)
                    for r in local if r['source']=='维基文库']
            owned={r.get('url') for r in local}
            for r in c.execute("""SELECT * FROM available_editions WHERE kind=? AND language='中文'
                                   AND (exact=? OR alias=?) ORDER BY rank,id""",(kind,title,title)):
                version=catalogue.public(r)
                if version['url'] in owned:
                    continue
                if author and version['author'] and catalogue.normalized(version['author'])!=author:
                    continue
                (shorts if r['origin']=='wiki' else matches).append(version)
            if shorts:
                notice['shorts']=shorts[:6]
            if matches:
                notice['available']=matches[0]
                if books or len(matches)>1 or not (author and matches[0]['author']):
                    notice['options']=matches[:12]


def prepare(items):
    known={x['id']:x for x in items}
    owned=set()
    titles=set()
    for row in items:
        row['archive']=archive_label(row)
        if row['source']=='我的书单' and row['fmt']=='wanted':
            row.update(notice=True,requestable=True)
        if row['source'] in market.ANNOUNCEMENTS:
            row['notice']=True
            row['category']=row['excerpt']
        if row['fmt'] not in ('listing','wanted'):
            if row.get('url'):
                owned.add(row['url'])
            if row['kind']!='article':
                titles.add(catalogue.normalized(row['title']))
        if row['fmt']=='listing' and row['source']!='维基文库':
            row['edition']=True
        if row['source']=='维基文库' and row['title'] in STORIES:
            row['subject'],row['intro']=STORIES[row['title']]
        if row.get('url','').startswith('https://www.gutenberg.org/ebooks/'):
            row['author']=catalogue.author_name(row['author'])
            ref=row['url'].rsplit('/',1)[-1]
            if has_placeholder(row,ref):
                row['cover']=False
            selected=SELECTION.get(ref)
            if selected:
                row['shortTitle'],row['subject'],row['intro']=selected
    path=store.root()/'public-catalogue.sqlite'
    if not path.is_file():
        return []
    candidates=[]
    with catalogue.database() as c:
        choices=public_choices(c,store.today())
        saved=[x['id'] for x in items if x.get('notice')]
        for r in c.execute("""SELECT * FROM notices WHERE id IN
                              (SELECT value FROM json_each(?))""",(json.dumps(saved),)):
            known[r['id']].update(market.public(r))
    for edition in choices:
        key=edition['id']
        info=catalogue.public(edition)
        if (info['url'] in owned or edition['exact'] in titles
                or (info['shortTitle'] and norm(info['shortTitle']) in titles)):
            continue
        # Apply feedback to precisely the edition the reader saw.
        option=known.get(key) or listing(edition)
        option.update(edition=True,origin=edition['origin'],language=info['language'],format=info['format'])
        if edition['origin']=='pg':
            ref=edition['ref']
            if ref in SELECTION:
                title,topic,note=SELECTION[ref]
                option.update(shortTitle=title,subject=topic,intro=note,approachable=ref in APPROACHABLE,
                              earlyAuthor=ref in CLASSICAL)
            else:
                topic=info.get('subject','')
                if not topic and not (edition['language']=='中文' and len(edition['title'])<24):
                    continue
                if topic:
                    option.update(subject=topic,intro=' · '.join(filter(None,[topic,'短篇' if info.get('short') else ''])))
                # Old catalogue records frequently describe classical anecdotes
                # as short stories. Their length alone is not evidence of easy prose.
                if edition['language']=='中文' and (edition['author'] in {'刘义庆','袁枚','蒲松龄'} or
                        re.search(r'\b(?:\d{3}|1[0-7]\d\d|BCE)\b|, -\d+|\b\d{1,2}(th|nd|rd|st) century',edition['author'])):
                    option['earlyAuthor']=True
                option.update(short=bool(info.get('short')),unlisted=True)
        elif edition['origin']=='wiki':
            option.update(subject=info.get('subject','文学故事'),intro=info.get('intro','中文短篇'),
                          approachable=True,short=True,unlisted=True)
        else:
            option.update(subject='漫画',intro='年轻女巫和她的猫，每集一个独立小故事。')
        candidates.append(option)
    return candidates
