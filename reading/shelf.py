"""Separate the read-only reference library, personal reading and orderable books."""
from functools import lru_cache
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from PIL import Image

from . import catalogue, store
from .selection import SELECTION, APPROACHABLE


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


def mark(key,changes):
    # Viewing the catalogue never writes 82,000 book records into the library.
    try:
        return store.save(key,dict(changes))
    except KeyError:
        if not (store.root()/'public-catalogue.sqlite').is_file() or changes.keys()-{'feedback','favorite','want'}:
            raise
        edition=catalogue.get(key)
        if not edition:
            raise
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM works WHERE id=?',(key,)).fetchone():
                store.upsert(c,listing(edition))
        return store.save(key,changes)


def prepare(items):
    known={x['id']:x for x in items}
    owned=set()
    for row in items:
        row['archive']=archive_label(row)
        if row['fmt'] not in ('listing','wanted') and row.get('url'):
            owned.add(row['url'])
        if row['fmt']=='listing' and row['source']!='维基文库':
            row['edition']=True
        if row.get('url','').startswith('https://www.gutenberg.org/ebooks/'):
            selected=SELECTION.get(row['url'].rsplit('/',1)[-1])
            if selected:
                row['shortTitle'],row['subject'],row['intro']=selected
    path=store.root()/'public-catalogue.sqlite'
    if not path.is_file():
        return []
    ids=[store.uid('pg:'+ref) for ref in SELECTION]
    with catalogue.database() as c:
        choices=list(c.execute('SELECT * FROM editions WHERE id IN ('+','.join('?' for _ in ids)+')',ids))
        choices+=list(c.execute("SELECT * FROM editions WHERE origin='pepper' ORDER BY rank LIMIT 3"))
    candidates=[]
    for edition in choices:
        key=edition['id']
        option=listing(edition)
        if option['url'] in owned:
            continue
        if key in known:
            option=known[key]
        option.update(edition=True,language=edition['language'],format=catalogue.public(edition)['format'])
        if edition['origin']=='pg':
            title,topic,note=SELECTION[edition['ref']]
            option.update(shortTitle=title,subject=topic,intro=note,approachable=edition['ref'] in APPROACHABLE)
        else:
            option.update(subject='漫画',intro='年轻女巫和她的猫，每集一个独立小故事。')
        candidates.append(option)
    return candidates
