"""The network double only serves immutable public fixture bytes."""
from io import BytesIO

from PIL import Image
import pytest
import requests

from reading import illustrations as art, sources, store
from tests.test_reading import browser, instance


def public_story(slug='town', *, one='街角🌿'):
    link='https://sspai.com/post/'+slug
    lines=[f'{n} {one}。'+('一家人住在小城里，各有自己的故事。'*11) for n in range(9)]
    raw=('<article><div class="author"><img src="/person.jpg"></div>'
         '<img src="https://unlisted.test/pixel.jpg"><img src="data:image/gif;base64,xyz">'
         '<img src="https://cdnfile.sspai.com@other.test/no.jpg">'
         '<img src="https://cdnfile.sspai.com:3333/no.jpg">'
         '<img src="https://127.0.0.1/logo.png">'
         '<p>'+lines[0]+'</p><figure><img data-original="//cdnfile.sspai.com/one.jpg" '
         'src="/loading.gif" alt="一棵树"><figcaption>树下的小路</figcaption></figure>'
         +''.join('<p>'+s+'</p>' for s in lines[1:])+
         '<picture><img src="/two.png"></picture><img src="/two.png">'
         '<footer><img src="/outside.jpg"></footer></article>').encode()
    body='\n\n'.join(lines)
    assert sources.extract(raw,'sspai.com')==body
    item=dict(id=store.uid(link),kind='article',fmt='text',source='少数派',
              url=link,title='小城',body=body,excerpt=lines[0])
    with store.db() as c:
        store.upsert(c,item)
    return item,raw


def picture(color='teal',size=(640,360)):
    data=BytesIO()
    Image.new('RGB',size,color).save(data,'PNG')
    return data.getvalue()


def test_backfill_only_fetches_allowed_images_and_serves_same_origin(instance,monkeypatch):
    story,raw=public_story()
    key=story['id']
    client=browser(instance)
    path='/api/v1/works/'+key
    initial=client.get(path+'/read').json()
    visited=[]
    def get(url,hosts,**kwargs):
        assert kwargs.pop('illustration',False)==(url!=story['url'])
        assert kwargs==({'publisher':'sspai.com'} if 'cdnfile.' in url else {})
        visited.append(url)
        assert url.split('/')[2] in hosts
        return {story['url']:raw, 'https://cdnfile.sspai.com/one.jpg':picture(),
                'https://sspai.com/two.png':picture('blue')}[url]
    monkeypatch.setattr(sources,'fetch',get)
    assert art.refresh()['photos']==2
    assert len(visited)==3
    monkeypatch.setattr(sources,'fetch',lambda *a,**k:pytest.fail('no network on read or cache hit'))
    assert art.refresh()['checked']==0
    updated=client.get(path+'/read').json()
    images=updated['figures']
    assert len(images)==2 and [x['at'] for x in images]==[story['body'].index('1 街角'),len(story['body'])]
    assert images[0]['alt']=='一棵树' and images[0]['caption']=='树下的小路'
    assert updated['text']==initial['text']==story['body']
    assert updated['publicRevision']==initial['publicRevision']
    assert 'sspai.com' not in str(images)
    query='?figure='+images[0]['id']
    result=client.get(path+'/image'+query)
    assert result.headers['content-type']=='image/jpeg' and Image.open(BytesIO(result.content)).size==(640,360)
    other,_=public_story('book')
    assert client.get('/api/v1/works/'+other['id']+'/image'+query).status_code==404
    assert client.get(path+'/image'+query+'&page=0').status_code==404
    assert client.get(path+'/image?figure=https://other.test/').status_code==404
    with store.db() as c:
        c.execute("UPDATE works SET body='修订版' WHERE id=?",(key,))
    assert client.get(path+'/image'+query).status_code==404
    assert not client.get(path+'/read').json()['figures']


def test_backfill_skips_drift_and_isolates_private_books(instance,monkeypatch):
    story,raw=public_story()
    with store.db() as c:
        store.upsert(c,dict(story,id='d'*32,source='手动导入',url='https://unknown.test'))
    visits=[]
    def changed(url,hosts):
        visits.append(url)
        return raw.replace('树'.encode(),b'X').replace('街角'.encode(),b'Y')
    monkeypatch.setattr(sources,'fetch',changed)
    assert art.refresh()['unmatched']==1 and visits==[story['url']]
    assert not art.lookup(story)
    assert store.one(story['id'])['body']==story['body']


def test_bad_images_do_not_poison_text_or_cache(instance,monkeypatch):
    story,raw=public_story()
    def fetch(url,hosts,**kwargs):
        if url==story['url']:return raw
        if url.endswith('.jpg'):return b'<svg onload="alert(1)">'
        raise requests.Timeout()
    monkeypatch.setattr(sources,'fetch',fetch)
    assert art.refresh()['retry']==1 and art.lookup(story)==[]
    assert art.raster(picture(size=(1,1))) is None
    assert art.raster(picture(size=(2500,1600)))[0]==1440
    assert browser(instance).get('/api/v1/works/'+story['id']+'/read').json()['text']==story['body']


def test_eviction_only_touches_the_bounded_illustration_cache(instance,monkeypatch):
    a,raw=public_story()
    b,_=public_story('else')
    monkeypatch.setattr(sources,'fetch',lambda url,hosts,**kwargs:raw if url in (a['url'],b['url']) else picture())
    monkeypatch.setattr(art,'MAX_CACHE',len(art.raster(picture())[2])*2)
    assert art.refresh()['articles']==1
    assert len(art.lookup(a))+len(art.lookup(b))==2
    assert store.one(a['id'])['body']==store.one(b['id'])['body']


def test_publisher_body_excludes_end_cards_but_keeps_figures_and_gallery(instance):
    story,_=public_story()
    paragraphs=['<p>'+s+'</p>' for s in story['body'].split('\n\n')]
    html=('<main><article class="category-social-history"><div class="entry-content">'+paragraphs[0]+
          '<figure><a href="/citation"><img src="/photo.jpg"></a></figure>'
          '<div class="slide__inner"><a href="/citation"><img data-lazy="/gallery.jpg"></a></div>'+
          ''.join(paragraphs[1:])+'<article class="group/card"><img src="/next.jpg"></article>'
          '<div class="after-episode"><figure><img src="/product.jpg"></figure></div>'
          '</div></article><img src="/other.jpg"></main>')
    entries=art.candidates(html.encode(),story,{'sspai.com'})
    assert [u for u,*_ in entries]==['https://sspai.com/photo.jpg','https://sspai.com/gallery.jpg']
    assert entries[0][1]==entries[1][1]==story['body'].index('1 街角')


def test_image_subrequest_exposes_only_public_origin_and_respects_redirects(monkeypatch):
    hosts={'sspai.com','cdnfile.sspai.com'}
    replies=[]
    def read(url,**fields):
        replies.append((url,fields))
        result=requests.Response()
        result.status_code=302
        result.headers['Location']='https://invalid.example.test/document'
        result._content_consumed=True
        return result
    monkeypatch.setattr(sources.requests,'get',read)
    with pytest.raises(ValueError):
        sources.fetch('https://cdnfile.sspai.com/image',hosts,publisher='private.example.test')
    with pytest.raises(ValueError):
        sources.fetch('https://cdnfile.sspai.com/image',hosts,publisher='sspai.com')
    assert len(replies)==1
    assert replies[0][1]['headers']['Referer']=='https://sspai.com/'
    assert set(replies[0][1]['headers'])=={'Referer','User-Agent'}


def test_sspai_prefers_own_resize_but_never_another_path_or_host(instance):
    story,raw=public_story()
    hosts={'sspai.com','cdnfile.sspai.com','cdn.sspai.com'}
    original='https://cdnfile.sspai.com/one.jpg'
    small=original+'?imageMogr2/thumbnail/1120x'
    for src in (small,small.replace('one','other'),small.replace('cdnfile.','cdn.'),'https://[invalid',
                'https://elsewhere.test/one.jpg?resize','/blank.gif',original+'?extra=1'):
        edited=raw.replace(b'/loading.gif',src.encode())
        link=art.candidates(edited,story,hosts)[0][0]
        assert link==(small if src==small else original)


def test_stream_limits_are_distinct_and_bounded(monkeypatch):
    host='cdnfile.sspai.com'
    def reply(url,**kw):
        result=requests.Response()
        result.status_code=200
        result._content=b'x'*int(url.split('/')[-1])
        result._content_consumed=True
        return result
    monkeypatch.setattr(sources.requests,'get',reply)
    with pytest.raises(sources.ResponseTooLarge):
        sources.fetch('https://'+host+'/4000001',{host})
    assert len(sources.fetch('https://'+host+'/5400000',{host},illustration=True))==5400000
    with pytest.raises(sources.ResponseTooLarge):
        sources.fetch('https://'+host+'/6000001',{host},illustration=True)


def test_oversize_picture_does_not_requeue_the_entire_article(instance,monkeypatch):
    story,raw=public_story()
    def fetch(url,hosts,**kwargs):
        if url==story['url']:return raw
        if url.endswith('.jpg'):raise sources.ResponseTooLarge('Response too large')
        return picture()
    monkeypatch.setattr(sources,'fetch',fetch)
    result=art.refresh()
    assert result['retry']==0 and result['photos']==1
    assert art.refresh()['checked']==0


def test_refresh_can_revisit_exactly_one_publication(instance,monkeypatch):
    story,raw=public_story()
    monkeypatch.setattr(sources,'fetch',lambda url,hosts,**kw:raw if url==story['url'] else picture())
    assert art.refresh()['checked']==1
    assert art.refresh()['checked']==0
    assert art.refresh(recheck=['Aeon'])['checked']==0
    assert art.refresh(recheck=['少数派'])['checked']==1
    assert len(art.lookup(story))==2


def test_finish_is_explicit_and_reversible_across_devices(instance):
    story,_=public_story()
    a,b=browser(instance),browser(instance)
    key=story['id']
    path='/api/v1/works/'+key
    placed=dict(mode='text',unit=0,offset=1,percent=100,cfi='')
    def change(payload,status=200):
        res=a.post(path+'/state',json=payload)
        assert res.status_code==status
        return res.json().get('rev')
    change(dict(action='finish'),400)
    change(dict(action='restart',rev=0,feedback='没兴趣'),400)
    assert change(dict(position=placed,rev=0))==1
    assert change(dict(feedback='没兴趣'))==1
    a.post(path+'/bookmarks',json={'action':'add','id':'d'*32,'position':placed}).raise_for_status()
    # A reader at 100% no longer needs a shortcut. Finishing is still explicit.
    assert b.get('/api/v1/continue').json()['item'] is None
    at_end=b.get(path+'/place').json()
    assert at_end['position']==placed and not at_end['finished'] and len(at_end['bookmarks'])==1
    assert change(dict(rev=1,action='finish'))==2
    assert b.get('/api/v1/continue').json()['item'] is None
    assert b.post(path+'/state',json=dict(rev=1,position=placed)).status_code==409
    assert b.post(path+'/state',json=dict(rev=1,action='restart')).status_code==409
    assert change(dict(rev=2,action='undo'))==3
    assert b.get(path+'/place').json()['position']==placed
    assert change(dict(rev=3,action='finish'))==4
    assert change(dict(rev=4,action='restart'))==5
    current=b.get(path+'/place').json()
    assert not current['finished'] and current['position']['percent']==0
    assert b.get('/api/v1/continue').json()['item']['id']==key
    assert len(current['bookmarks'])==1
    assert change(dict(rev=5,action='unread'))==6
    assert b.get(path+'/place').json()['position'] is None
    assert len(b.get(path+'/place').json()['bookmarks'])==1
    row=next(r for r in store.catalogue() if r['id']==key)
    assert row['feedback']=='没兴趣' and not row['finished']

    # Phone finished offline at a later position, then reconnected. A stale
    # shelf and a partial update must not discard the saved bookmark or place.
    change(dict(position=placed,finished=True),400)
    change(dict(position=placed,rev=6,finished=True,want=True),400)
    assert change(dict(position=placed,rev=6,finished=True))==7
    assert b.get(path+'/place').json()['finished']
    change(dict(position=None,rev=6,finished=False),409)
    assert change(dict(rev=7,action='undo'))==8
    assert b.get(path+'/place').json()['position']==placed
    assert change(dict(position=None,rev=8,finished=False))==9
    assert b.get(path+'/place').json()['position'] is None
    assert len(b.get(path+'/place').json()['bookmarks'])==1
