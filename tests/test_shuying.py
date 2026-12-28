"""Exercise the same private transport and public listener used by Shuying."""
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_reading import instance


def test_only_private_transport_can_serve_books(instance):
    from reading import content, engine
    with TemporaryDirectory(prefix="shuying-",dir="/tmp") as directory:
        socket = Path(directory)/"reader.sock"
        service = engine.public_app(socket, "https://movie.test")
        with TestClient(service, follow_redirects=False) as public:
            assert public.get('/health').status_code == 200
            assert public.get('/shelf?old_session=never').headers['location'] == 'https://movie.test/cinema/reading/shelf'
            assert public.get('/requests').headers['location'] == 'https://movie.test/cinema/requests?scope=books'
            for url in ['/api/v1/library','/static/home.js','/books','/api/v1/requests','/openapi.json']:
                assert public.get(url).status_code == 404
            assert public.post('/auth/local',json={}).status_code == 404
            assert socket.is_socket() and socket.stat().st_mode & 0o777 == 0o660
            with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket)),base_url="http://reader.local") as local:
                page=local.get('/')
                assert page.status_code==200 and '若呓书影' in page.text
                assert '/cinema/reading'+content.ASSETS+'/home.js' in page.text
                assert 'href="/cinema/requests"' in page.text and 'href="/cinema/mine"' in page.text
                assert 'data-do="logout"' not in page.text
                assert local.get(content.ASSETS+'/home.js').status_code==200
                assert local.get('/login').status_code == local.get('/auth/google').status_code == 404
                assert local.get('/requests').status_code == 404
                assert local.get('/api/v1/requests').json()['requests'] == []
                data=local.get('/api/v1/library')
                assert data.status_code==200 and 'Set-Cookie' not in data.headers
                assert any('小城故事' in i['title'] for i in data.json()['items'])
        assert not socket.exists()


def test_bookmarks_preserve_progress_and_do_not_leak_between_works(instance):
    from reading import store
    with TestClient(instance) as client:
        books=store.catalogue()
        story=next(b for b in books if b['title']=='小城故事')
        comic=next(b for b in books if b['fmt']=='cbz')
        path='/api/v1/works/'+story['id']
        other='/api/v1/works/'+comic['id']
        assert client.get(path+'/place').json()==dict(position=None,rev=0,finished=False,touched=0,bookmarks=[])
        position=dict(mode='text',unit=0,offset=.15,percent=7.5,cfi='')
        assert client.post(path+'/state',json=dict(rev=0,position=position)).json()=={'rev':1}
        def patch(payload,url=path,code=200):
            response=client.post(url+'/bookmarks',json=payload)
            assert response.status_code==code
            return response.json()
        later=dict(id='b'*32,action='add',position=dict(position,unit=1,percent=57.5))
        first=dict(id='a'*32,action='add',position=position)
        assert len(patch(later)['bookmarks'])==1
        assert len(patch(later)['bookmarks'])==1
        assert [b['id'] for b in patch(first)['bookmarks']]==['a'*32,'b'*32]
        assert patch(dict(id=first['id'],action='remove'))['rev']==1
        assert len(patch(first)['bookmarks'])==1
        now=client.get(path+'/place').json()
        assert now['rev']==1 and now['position']==position and now['bookmarks'][0]['position']['unit']==1
        assert client.get(other+'/place').json()['bookmarks']==[]
        patch(first,url=other,code=400)
        patch(dict(first,id='../../'),code=422)
        patch(dict(first,position=dict(position,unit=2)),code=400)
        patch(dict(first,position=dict(position,offset=1.1)),code=422)
        patch(dict(first,action='remove'),code=400)
        patch(dict(first,position=None),code=400)
        assert client.get('/api/v1/works/missing/place').status_code==404
        assert client.post(path+'/state',json=dict(rev=1,position=later['position'])).json()=={'rev':2}
        from reading import bookmarks
        bookmarks.setup()
        assert len(client.get(path+'/place').json()['bookmarks'])==1


def test_startup_preserves_unexpected_files(instance):
    from reading.engine import public_app
    with TemporaryDirectory(prefix="shuying-",dir="/tmp") as directory:
        path=Path(directory)/"occupied"
        path.write_bytes(b'unchanged')
        with pytest.raises(RuntimeError,match='Unexpected socket path'):
            with TestClient(public_app(path, "https://movie.test")):
                pass
        assert path.read_bytes() == b'unchanged'
        for origin in ['http://movie.test', 'https://movie.test/other', 'https://user@movie.test',
                       'https://@movie.test','https://movie.test?', 'https://movie..test',
                       'https://movie.test:1234', 'https://movie.test#', 'https://-movie.test']:
            with pytest.raises(RuntimeError):
                public_app(path,origin)


def test_continue_keeps_deliberately_opened_archives_after_feedback(instance):
    from reading import store
    from tests.test_reading import browser
    client=browser(instance)
    key=next(x['id'] for x in store.catalogue() if x['fmt']=='epub')
    assert client.get('/api/v1/continue').json()=={'item':None}
    store.save(key,{'position':{'mode':'epub','unit':0,'offset':.5,'percent':50},'rev':0})
    assert client.get('/api/v1/continue').json()['item']['id']==key
    store.save(key,{'favorite':True})
    assert client.get('/api/v1/continue').json()=={'item':{'id':key,'title':'小城故事','percent':50}}
    store.save(key,{'feedback':'没兴趣'})
    assert client.get('/api/v1/continue').json()['item']['id']==key
    store.save(key,{'feedback':'', 'finished':True})
    assert client.get('/api/v1/continue').json()=={'item':None}


def test_hide_continue_is_scoped_to_position_and_keeps_pins(instance):
    from reading import store
    from tests.test_reading import browser
    client=browser(instance)
    key=next(x['id'] for x in store.catalogue() if x['fmt']=='epub')
    path='/api/v1/works/'+key
    def change(**fields):
        return client.post(path+'/state',json=fields)
    def resume():
        return client.get('/api/v1/continue').json()['item']
    def library_row():
        return next(x for x in client.get('/api/v1/library').json()['items'] if x['id']==key)
    assert change(action='hideResume',rev=0).status_code==400
    position=dict(mode='text',unit=0,offset=.25,percent=12.5,cfi='')
    assert change(rev=0,position=position).json()=={'rev':1}
    assert change(feedback='没兴趣').status_code==200
    assert resume()['id']==key
    assert client.post(path+'/bookmarks',json=dict(action='add',id='c'*32,position=position)).status_code==200
    before=client.get(path+'/place').json()
    assert before['bookmarks']
    assert change(action='hideResume',rev=1).json()=={'rev':1}
    assert change(action='hideResume',rev=1).status_code==200
    assert client.get(path+'/place').json()==dict(before,resumeHidden=True)
    assert resume() is None
    hidden=library_row()
    assert hidden['resumeHidden'] and not hidden['finished'] and hidden['feedback']=='没兴趣'
    assert change(action='showResume',rev=1).status_code==200
    assert resume()['id']==key
    assert change(action='hideResume',rev=1).status_code==200
    assert change(rev=1,position=dict(position,offset=.75,percent=37.5)).json()=={'rev':2}
    assert change(action='hideResume',rev=1).status_code==409
    assert resume()['id']==key and not library_row().get('resumeHidden')
    assert change(rev=2,position=dict(position,unit=1,offset=1,percent=100)).status_code==200
    assert resume() is None
    assert not library_row()['finished']
    assert change(action='finish',rev=3).status_code==200
    assert library_row()['finished']
    assert client.get(path+'/place').json()['bookmarks']==before['bookmarks']


def test_only_explicit_book_edits_enqueue_the_observed_value(instance):
    from reading import store
    with TestClient(instance) as client:
        key=next(b['id'] for b in store.catalogue() if b['fmt']=='epub')
        article=store.uid('sample article')
        with store.db() as conn:
            store.upsert(conn,dict(id=article,kind='article',fmt='text',title='Test',body='Sample'))
        root='/api/v1/works/'
        reply=client.post(root+article+'/state',json={'want':True})
        assert reply.status_code==200 and 'X-Reading-Change' not in reply.headers
        path=root+key
        reply=client.post(path+'/state',json={'want':True})
        assert reply.headers['X-Reading-Signal']=='wish:0'
        reply=client.post(path+'/state',json={'action':'finish','rev':reply.json()['rev']})
        assert reply.headers['X-Reading-Signal']=='collect:0'
        stamp=client.get(path+'/rating').json()['stamp']
        reply=client.post(path+'/rating',json=dict(stamp=stamp,stars=4,review='private'))
        assert reply.headers['X-Reading-Signal']=='collect:4'
        reply=client.post(path+'/rating',json=dict(stamp=reply.json()['stamp'],stars=0,review='private'))
        assert reply.headers['X-Reading-Change']=='clear' and 'X-Reading-Signal' not in reply.headers


def test_book_rating_and_sync_are_atomic(instance):
    from reading import store
    with TestClient(instance) as client:
        books = [b for b in store.catalogue() if b['kind'] in ('book','comic')]
        key = next(b['id'] for b in books if b['fmt']=='epub')
        other = next(b['id'] for b in books if b['id']!=key)
        path = '/api/v1/works/'+key
        record = path+'/rating'
        start = client.get(record).json()
        assert not start['subject'] and not start['local']['stars']
        point = dict(mode='text',unit=1,offset=.25,percent=63)
        store.save(key,dict(position=point,rev=0,favorite=True,feedback='喜欢'))
        before = client.get(record).json()
        data = dict(stamp=start['stamp'],stars=4,review='保留')
        assert client.post(record,json=data).status_code==409
        data['stamp']=before['stamp']
        assert client.post(record,json=dict(data,subject='12345')).status_code==422
        reply=client.post(record,json=data)
        assert 'X-Reading-Change' not in reply.headers
        rated=reply.json()
        assert not rated['local']['seen'] and rated['local']['watching'] and rated['local']['stars']==4
        assert next(x for x in client.get('/api/v1/library').json()['items'] if x['id']==key)['stars']==4
        incoming=dict(stamp=rated['stamp'],stars=0,review='保留',subject='12345',status='collect',bindOnly=False)
        assert client.post(path+'/douban',json=incoming).status_code==409
        incoming['stars']=5
        saved=client.post(path+'/douban',json=incoming).json()
        assert saved['subject']=='12345' and saved['local']['stars']==5
        listing=client.get('/api/v1/douban-items').json()
        item=next(i for i in listing if i['key']=='book:'+key)
        assert item['linked'] and 'review' not in item and 'position' not in item
        assert client.post(path+'/douban',json=incoming).status_code==409
        assert client.get('/api/v1/works/'+other+'/rating?subject=12345').status_code==409
        row=next(x for x in store.catalogue() if x['id']==key)
        assert row['position']==point and row['favorite'] and row['feedback']=='喜欢' and row['finished']
        assert client.post(record,json=dict(stamp=saved['stamp'],stars=0,review='保留')).json()['local']['seen']
        assert client.get('/api/v1/works/missing/rating').status_code==404


def test_stars_are_one_preference_even_for_a_finished_favourite():
    from reading.ranking import preference
    work=dict(favorite=True,finished=True,feedback='喜欢')
    assert [preference(dict(work,stars=n)) for n in range(1,6)]==[-4,-2,0,2,4]
    assert preference(dict(work,feedback='没兴趣',stars=5))<0
    assert preference(work)>0
    assert preference(dict(kind='article',feedback='收获'))>0
