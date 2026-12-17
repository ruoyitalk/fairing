"""Library, download and archive tests only use disposable records."""
import io
import threading
from zipfile import ZipFile

import pytest
from PIL import Image

from reading import catalogue, orders, download, store
from reading.ranking import recommend
from tests.test_orders import populate, epub, queue
from tests.test_reading import instance


def test_reference_books_and_sample_do_not_shape_home(queue):
    a,rows=queue
    data=a.get('/api/v1/library').json()
    archive=[x for x in data['items'] if x['source']=='家庭藏书']
    assert archive and all(x['archive']=='旧资料' and not x['suggestible'] for x in archive)
    assert not set(data['readingOrder'])&{x['id'] for x in archive}
    assert all(not x['ready'] and x['edition'] for x in data['offers'])
    assert {x['id'] for x in data['offers']}=={d['id'] for d in rows}
    with store.db() as c:
        assert c.execute("SELECT count(*) FROM works WHERE source='古腾堡计划'").fetchone()[0]==0
    x=archive[0]
    assert a.post('/api/v1/works/'+x['id']+'/state',json={'favorite':True}).status_code==200
    assert x['id'] not in a.get('/api/v1/library').json()['readingOrder']
    for size,category in [(20,'验收样例'),(25,'')]:
        image=io.BytesIO()
        Image.new('RGB',(size,size),'white').save(image,'PNG')
        buf=io.BytesIO()
        with ZipFile(buf,'w') as z:
            for i in range(3):
                z.writestr(str(i)+'.png',image.getvalue())
        ident=a.post('/api/v1/import',files={'file':('小故事.cbz',buf.getvalue())}).json()['id']
        data=a.get('/api/v1/library').json()
        item=next(x for x in data['items'] if x['id']==ident)
        assert item['archive']==category and item['suggestible']==(not category)


def test_archive_not_a_preference_even_on_repeat_titles():
    common=dict(kind='book',fmt='text',title='老街的故事',author='王小波')
    old=dict(common,source='家庭藏书',archive='旧资料',feedback='没兴趣',id='1')
    fresh=dict(common,source='手动导入',id='2')
    assert recommend([old,fresh])==['2']
    assert not old['suggestible'] and fresh['suggestible']


def test_market_feedback_and_transfer_to_shelf(queue,monkeypatch):
    a,rows=queue
    d=rows[0]
    mark='/api/v1/works/'+d['id']+'/state'
    assert a.post(mark,json={'finished':True}).status_code==400
    assert a.post(mark,json={'feedback':'没兴趣'}).status_code==200
    data=a.get('/api/v1/library').json()
    assert data['offers'][-1]['id']==d['id'] and data['offers'][-1]['feedback']=='没兴趣'
    assert store.one(d['id'])['fmt']=='listing'
    assert a.post(mark,json={'feedback':'','favorite':True,'want':True}).status_code==200
    assert d['id'] in {x['id'] for x in a.get('/api/v1/library').json()['offers']}
    assert a.post('/api/v1/requests',json={'edition':d['id']}).status_code==202
    def transfer(url,hosts,out,check,report):
        report(10,20,'bytes')
        current=a.get('/api/v1/requests').json()['requests'][0]
        assert current['progress']==dict(current=10,total=20,unit='bytes')
        epub(out)
    monkeypatch.setattr(download,'transfer',transfer)
    assert orders.process_one(threading.Event())
    result=orders.active()[0]
    assert result['status']=='ready' and 'progress' not in result
    data=a.get('/api/v1/library').json()
    assert d['id'] not in {x['id'] for x in data['offers']}
    saved=next(x for x in data['items'] if x['id']==result['work'])
    assert saved['ready'] and saved['favorite']
    assert not any(x['want'] or x['favorite'] for x in data['items'] if x['id']==d['id'])


def test_language_counts_and_alias_lookup(queue):
    a,rows=queue
    novel=catalogue.item('pg','514','Little Women','Louisa May Alcott','en',100000)
    populate(novel)
    def search(**kw):
        return a.post('/api/v1/catalogue',json=kw).json()['results']
    assert [x['id'] for x in search(q='小妇人')]==[novel['id']]
    assert search(q='小妇人',language='中文')==[]
    assert search(language='英文')[0]['title']=='Little Women'
    assert search(language='中文',kind='comic')[0]['id']==rows[1]['id']
    stats=a.get('/api/v1/library').json()['catalogue']
    assert stats['pg']['zh']==1 and stats['pg']['total']==2


def test_cancel_clears_progress_and_prevents_stale_write(queue):
    _,rows=queue
    orders.submit(rows[1])
    job=orders.claim()
    report=orders.progress_writer(job)
    report(2,7,'pages')
    assert orders.active()[0]['progress']==dict(current=2,total=7,unit='pages')
    orders.change(job['id'],'cancel')
    with pytest.raises(download.Cancelled):
        report(7,7,'pages')
    assert not orders.active()


@pytest.mark.parametrize('headers,total',[({},0),({'Content-Length':'5'},5),
    ({'Content-Length':'2','Content-Encoding':'gzip'},0)])
def test_transfer_reports_only_known_totals(monkeypatch,headers,total):
    class Answer:
        status_code=200
        is_redirect=False
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def raise_for_status(self):pass
        def iter_content(self,n):yield b'hello'
    reply=Answer()
    reply.headers=headers
    monkeypatch.setattr(download.requests,'get',lambda *a,**kw:reply)
    reports=[]
    assert download.transfer('https://example.org/book',{'example.org'},io.BytesIO(),lambda:None,
        report=lambda *args:reports.append(args))==5
    assert reports==[(5,total,'bytes')]


def test_home_recall_is_read_only_and_stops_at_position(monkeypatch):
    from reading import content
    text='上周她骑着车穿过雨里的长街，回头看见一盏灯。'*8+'后续情节'
    monkeypatch.setattr(content.store,'one',lambda key:{})
    monkeypatch.setattr(content,'text_unit',lambda row,n:dict(text=text,toc=['一','二']))
    position=dict(mode='text',unit=1,offset=.5)
    item=dict(id='a',fmt='epub',position=position.copy())
    content.add_context(item)
    assert item['chapterName']=='二' and 15<=len(item['recall'])<=94
    assert text[:len(text)//2].endswith(item['recall'])
    assert item['position']==position
    comic=dict(id='b',fmt='epub',position=position,image_pages=True)
    content.add_context(comic)
    assert 'recall' not in comic
