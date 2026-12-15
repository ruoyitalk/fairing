"""Acquisition service tests use only generated documents and private temporary data."""
import io
from pathlib import Path
import threading
import time
from zipfile import ZipFile
from PIL import Image
import pytest

from reading import catalogue, orders, download, store
from tests.test_reading import instance, browser


def populate(*rows):
    with catalogue.database() as c:
        c.executemany('INSERT OR REPLACE INTO editions VALUES(:id,:origin,:ref,:title,:author,:language,:kind,:rank,:exact,:alias,:keywords)',rows)


def epub(path,ref='23950'):
    with ZipFile(path,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        z.writestr('book.opf',f"""<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>
        <dc:identifier>http://www.gutenberg.org/{ref}</dc:identifier><dc:rights>Public domain in the USA.</dc:rights>
        </metadata><manifest><item id="chapter" href="c.html"/></manifest>
        <spine><itemref idref="chapter"/></spine></package>""")
        z.writestr('c.html','<html><body>'+('<p>他走进了一家小旅店。</p>'*56)+'</body></html>')


@pytest.fixture
def queue(instance,monkeypatch):
    monkeypatch.setattr(catalogue,'SEED',Path('/nonexistent-test-catalogue'))
    orders.setup()
    rows=[catalogue.item('pg','23950','三國志演義','Luo, Guanzhong, 1330?','中文',0),
          catalogue.item('pepper','ep01_Potion-of-Flight','小辣椒与萝卜头 · 第1集：飞行魔药','David Revoy','中文',1)]
    populate(*rows)
    return browser(instance),rows


def test_queue_e2e_matching_dedup_and_cancel(queue,monkeypatch):
    a,rows=queue
    lookup=a.post('/api/v1/catalogue',json={'q':'三国演义'}).json()['results']
    assert len(lookup)==1 and lookup[0]['author']=='罗贯中'
    assert a.post('/api/v1/requests',json={'edition':'0'*32}).status_code==404
    assert a.post('/api/v1/requests',json={'title':'其他','edition':rows[0]['id']}).status_code==400
    def send(url,hosts,out,check,report=None):
        assert url.startswith('https://gutenberg.pglaf.org/')
        epub(out)
    monkeypatch.setattr(download,'transfer',send)
    for _ in range(2):
        assert a.post('/api/v1/requests',json={'edition':rows[0]['id']}).status_code==202
    assert len(orders.active())==1
    assert orders.process_one(threading.Event())
    key=orders.active()[0]['work']
    assert orders.active()[0]['status']=='ready'
    content=a.get('/api/v1/works/'+key+'/read').json()
    assert '小旅店' in content['text'] and 'publicRevision' in content
    assert a.post('/api/v1/requests',json={'title':'三国演义'}).status_code==202
    assert orders.process_one(threading.Event())
    assert len(list(store.imports().iterdir()))==1
    assert all(o['work']==key for o in orders.active())
    assert a.post('/api/v1/requests/'+rows[0]['id']+'/cancel').status_code==409
    assert store.path_for(store.one(key)).exists()


def test_comic_page_checks_and_later_availability(queue,monkeypatch):
    a,rows=queue
    target=rows[1]
    job=orders.submit(orders.wanted('另一部漫画','comic'))
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='waiting'
    assert orders.active()[0]['due']>time.time()+86000
    assert a.post('/api/v1/requests/'+job['id']+'/cancel').status_code==200
    assert not orders.active()
    orders.submit(target)
    pages=[1,3]
    def small(url,*args):
        if url.endswith('.html'):
            return ''.join(f'<img src="/0_sources/ep01_Potion-of-Flight/low-res/cn_Test_E01P{i:02d}.jpg">' for i in pages).encode()
        f=io.BytesIO()
        Image.new('RGB',(102,105),'blue').save(f,'JPEG')
        return f.getvalue()
    monkeypatch.setattr(download,'small',small)
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='waiting'
    assert not list(store.imports().iterdir())
    pages.insert(1,2)
    orders.change(target['id'],'retry')
    orders.process_one(threading.Event())
    work=orders.active()[0]['work']
    assert store.one(work)['units']==3
    assert a.get('/api/v1/works/'+work+'/image?page=2').status_code==200
    assert not list(store.root().glob('incoming-*'))


def test_interrupt_and_cancel_during_download(queue,monkeypatch):
    _,rows=queue
    orders.submit(rows[0])
    orders.claim()
    assert orders.active()[0]['status']=='working'
    def cancel(row,path,check,report=None):
        epub(path)
        orders.change(row['id'],'cancel')
        return ''
    monkeypatch.setattr(download,'fetch',cancel)
    with orders.running():
        for _ in range(100):
            if not orders.active():
                break
            time.sleep(.02)
    assert not orders.active()
    assert not list(store.imports().iterdir())
    assert not list(store.root().glob('incoming-*'))


def test_wrong_version_and_unknown_url_are_not_imported(queue,monkeypatch):
    _,rows=queue
    def wrong(url,hosts,out,check,report=None):
        epub(out,'1234')
    with pytest.raises(download.Unavailable):
        download.transfer('https://invalid.example/1',{'archive.org'},io.BytesIO(),lambda:None)
    monkeypatch.setattr(download,'transfer',wrong)
    orders.submit(rows[0])
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='retry'
    assert not list(store.imports().iterdir())
    assert not list(store.root().glob('incoming-*'))


def test_ambiguous_editions_require_user_selection(queue):
    client,rows=queue
    populate(catalogue.item('pg','132','三國志演義','不同作者','中文',2))
    orders.submit(orders.wanted('三国演义','book'))
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='choose'
    assert not list(store.imports().iterdir())
    prior=orders.active()[0]['id']
    with pytest.raises(KeyError):
        orders.submit(rows[1],prior)
    assert orders.active()[0]['status']=='choose'
    matches=client.post('/api/v1/catalogue',json={'q':'三国演义','exact':True}).json()['results']
    assert len(matches)==2
    response=client.post('/api/v1/requests',json={'edition':rows[0]['id'],'resolves':prior})
    assert response.status_code==202
    assert [(o['id'],o['status']) for o in orders.active()]==[(rows[0]['id'],'queued')]



@pytest.mark.parametrize("sizes,accepted",[
    ([(1200,1400),(1200,1660),(1200,24)],True),
    ([(1200,1400),(1200,24),(1200,1660)],False),
    ([(1200,1400),(1200,1660),(600,24)],False),
    ([(1200,1400),(1200,1660),(1200,1)],False),
])
def test_numbered_final_strip_only(queue,monkeypatch,tmp_path,sizes,accepted):
    _,rows=queue
    def img(index,*a):
        buf=io.BytesIO()
        Image.new('RGB',sizes[index],'white').save(buf,'JPEG')
        return buf.getvalue()
    monkeypatch.setattr(download,'small',img)
    monkeypatch.setattr(download,'comic_pages',lambda *args: (list(range(3)), ''))
    path=tmp_path/'comic.cbz'
    if not accepted:
        with pytest.raises(ValueError,match='Invalid page'):
            download.comic(rows[1],path,lambda:None)
        return
    download.comic(rows[1],path,lambda:None)
    with ZipFile(path) as z:
        assert Image.open(io.BytesIO(z.read('003.jpg'))).size==(1200,24)
