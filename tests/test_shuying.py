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
