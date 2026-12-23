import json
from reading import catalogue, discovery
from tests.test_reading import instance
from tests.test_orders import populate, queue


def test_browse_and_series(queue):
    client,rows=queue
    populate(catalogue.item('pg','43','Jekyll','Stevenson, Robert Louis, 1850-1894','en',10),
             catalogue.item('pepper','ep02','小辣椒与萝卜头 · 第2集','David Revoy','中文',2))
    books=client.post('/api/v1/catalogue',json={}).json()['results']
    assert [x['versionLabel'] for x in books]==['中文','英文版','中文']
    assert books[0]['intro'] and books[1]['shortTitle']=='化身博士'
    assert books[2]['series']==discovery.PEPPER
    facts=client.get('/api/v1/works/'+rows[1]['id']+'/about').json()
    assert facts['summary'] and len(facts['chapters'])==2 and 'score' not in facts
    assert len(client.post('/api/v1/catalogue',json={'q':'小萝卜头'}).json()['results'])==2
    assert len(client.post('/api/v1/catalogue',json={'language':'英文'}).json()['results'])==1
    who=client.get('/api/v1/creator',params={'key':facts['people'][0]['key']}).json()
    assert who['name']=='David Revoy' and who['about'] and len(who['works'])==1
    assert not {'url','review','position'} & who['works'][0]['book'].keys()
    assert client.get('/api/v1/creator',params={'key':'author:???'}).status_code==404


def test_author_identity_and_edition_score(monkeypatch):
    x,y=discovery.credits('Author, A, 1880-1945; Author, A, 1900-1960','book')
    assert x['name']==y['name'] and x['key']!=y['key']
    assert not discovery.credits('佚名','book')
    def meta(url):
        return json.dumps({'items':[{'volumeInfo':dict(industryIdentifiers=[dict(identifier='9780000000002')],
                       description='<p>简介</p>',averageRating=4.2,ratingsCount=123)}]})
    monkeypatch.setattr(discovery,'fetch',meta)
    assert discovery.metadata('9780000000001',1)=={}
    assert discovery.metadata('9780000000002',1)==dict(summary='简介',score=4.2,scale=5,provider='Google Books',count=123)
    monkeypatch.setattr(discovery,'fetch',lambda url: json.dumps({'summary':{'average':4.23,'count':14}}))
    assert discovery.metadata('',1,'23950')['score']==4.2
    assert discovery.metadata('',1,'UNKNOWN')=={}
    assert 'score' not in discovery.pack('','source',4,0,5)


def test_creator_prefers_annotated_edition_without_repeating_original(queue,monkeypatch):
    monkeypatch.setattr(discovery,"fetch",lambda url:b"{}")
    client,_=queue
    by='Stevenson, Robert Louis, 1850-1894'
    populate(catalogue.item('pg','9990','Jekyll',by,'en',1),
             catalogue.item('pg','43','Jekyll',by,'en',3),
             catalogue.item('pg','120','Treasure Island',by,'en',4))
    key=discovery.credits(catalogue.author_name(by),'book')[0]['key']
    rows=client.get('/api/v1/creator',params={'key':key}).json()['works']
    photo=rows[0]['book']['people'][0]['photo']
    assert client.get(photo.removeprefix('/cinema/reading')).headers['content-type']=='image/jpeg'
    assert client.get('/api/v1/portraits/missing.jpg').status_code==404
    assert 'photo' not in discovery.credits('Stevenson, Robert Louis, 1920-2001','book')[0]
    info=client.get('/api/v1/works/'+rows[0]['book']['id']+'/about').json()
    assert [b['motif'] for b in info['otherWorks']]==['treasure']
    assert [w['book']['shortTitle'] for w in rows]==['化身博士','金银岛']
    assert len(client.post('/api/v1/catalogue',json={'q':'Jekyll'}).json()['results'])==2


def test_full_author_index_includes_late_entries_and_version_identity(queue,monkeypatch):
    client,_=queue
    monkeypatch.setattr(discovery,'fetch',lambda url:b'{}')
    by='Stevenson, Robert Louis, 1850-1894'
    populate(*(catalogue.item('pg',str(70000+n),'Volume '+str(n),by,'en',n) for n in range(110)),
             catalogue.item('pg','43','Volume 2',by,'en',500))
    key=discovery.credits(by,'book')[0]['key']
    rows=client.get('/api/v1/creator',params={'key':key,'full':True,'scores':True}).json()['works']
    assert len(rows)==111 and len({r['group'] for r in rows})==110
    assert len({r['group'] for r in rows if r['book']['title']=='Volume 2'})==1
    assert any(r['book']['title']=='Volume 109' for r in rows)
    assert not any({'position','url','review','stars','doubanSubject'} & r['book'].keys() for r in rows)
