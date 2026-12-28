"""Real requests against an isolated catalogue, never the mounted production library."""
import io
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
from fastapi.testclient import TestClient
import pytest

from reading import store, sources
from reading.library import file_id
from reading.store import original_files
from reading.ranking import recommend

ORIGIN='https://reading.test'
HEADERS={'Origin':ORIGIN,'X-Reading':'1'}


def sample(directory):
    directory.mkdir(exist_ok=True)
    with ZipFile(directory/'归来.epub','w') as z:
        z.writestr('mimetype','application/epub+zip')
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        z.writestr('book.opf','''<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>小城故事</dc:title><dc:creator>林宁</dc:creator></metadata>
          <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
          <item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>
          <spine><itemref idref="a"/><itemref idref="b"/></spine></package>''')
        for tag in ('a','b'):
            z.writestr(tag+'.xhtml','<html xmlns="http://www.w3.org/1999/xhtml"><body><p>第一天</p>'+
                '<p>街坊们在小城里开了一家旅店。有人来了，有人走了。</p>'*72+
                '<script>bad()</script><p>回来&nbsp;了</p></body></html>')
    out=io.BytesIO()
    Image.new('RGB',(80,125),'#335566').save(out,'PNG')
    with ZipFile(directory/'岛上.cbz','w') as z:
        for n in (12,2,3):
            z.writestr(str(n)+'.png',out.getvalue())
    output=directory/'测试.pdf'
    Image.new('RGB',(100,100),'white').save(output,'PDF')


@pytest.fixture()
def instance(tmp_path,monkeypatch):
    original=tmp_path/'books'
    sample(original)
    for k,v in dict(READING_DIR=tmp_path/'data',BOOKS_DIR=original,
                    SHUYING_ORIGIN='https://movie.reading.test').items():
        monkeypatch.setenv(k,str(v))
    store.index()
    sources.seed()
    from reading import engine
    return engine.private_app()


def browser(app):
    # The test client represents the Go gateway on the private socket.
    return TestClient(app,base_url=ORIGIN,headers=HEADERS)


def public_browser():
    from reading import engine
    return TestClient(engine.public_app(store.root()/'content.sock','https://movie.reading.test'),
                      base_url=ORIGIN,follow_redirects=False)


def test_identity_and_legacy(instance):
    a=public_browser()
    headers={'X-API-Key':'retired-key','Cookie':'fairing_read=retired'}
    for path in ['/api/v1/library','/api/v1/labs/time/download','/books','/books/file','/auth/google']:
        assert a.get(path,headers=headers).status_code==404
    assert a.post('/auth/local',json={'password':'unused'}).status_code==404
    assert a.post('/auth/logout',headers=headers).status_code==404
    assert a.get('/login').headers['location']=='https://movie.reading.test/cinema/reading/'
    b=browser(instance)
    assert b.get('/').status_code==200
    assert b.get('/books/file',params={'path':'../other.pdf'},headers=headers).status_code==404
    assert b.get('/login').status_code==404
    assert b.post('/auth/local',json={}).status_code==404


def test_week_and_offline_download(instance):
    client=browser(instance)
    data=client.get('/api/v1/library').json()
    assert set(data['weekly'])=={'week','lab'}
    for key in ('time','life','vote','road'):
        r=client.get('/api/v1/labs/'+key+'/download')
        assert r.status_code==200 and 'attachment;' in r.headers['content-disposition']
        assert 'no-store' in r.headers['cache-control']
        assert all(s not in r.text for s in ('reading.test','家庭藏书','小城故事','fixture-', 'api/v1'))
    assert client.get('/api/v1/labs/unknown/download').status_code==404


def test_formats_and_continue(instance):
    a,b=browser(instance),browser(instance)
    items=a.get('/api/v1/library').json()['items']
    works={x['fmt']:x['id'] for x in items}
    path='/api/v1/works/'+works['epub']
    info=a.get(path+'/read?unit=1').json()
    assert len(info['toc'])==2 and '回来' in info['text'] and 'bad()' not in info['text']
    assert a.get(path+'/read?unit=2').status_code==404
    assert a.get('/api/v1/works/'+works['cbz']+'/image?page=0').content[:2]==b'\xff\xd8'
    pdf=a.get('/api/v1/works/'+works['pdf']+'/file',headers={'Range':'bytes=0-3'})
    assert pdf.status_code==206 and pdf.content==b'%PDF'
    pos={'mode':'text','unit':1,'offset':0.4,'percent':70}
    assert a.post(path+'/state',json={'position':pos,'rev':0}).json()['rev']==1
    assert b.post(path+'/state',json={'position':pos,'rev':0}).status_code==409
    assert b.post(path+'/state',json={'favorite':True,'feedback':'收获'}).status_code==200
    original={p.name:file_id(p) for p in original_files()}
    assert store.index()['parsed']==0
    data=b.get('/api/v1/library').json()
    x=next(i for i in data['items'] if i['id']==works['epub'])
    assert x['position']['unit']==1 and x['position']['offset']==0.4 and x['favorite']
    assert x['id'] not in data['picks']
    assert original=={p.name:file_id(p) for p in original_files()}


def test_import_and_selection(instance,monkeypatch):
    a=browser(instance)
    submit=lambda name,data:a.post('/api/v1/import',files={'file':(name,data)})
    assert submit('invalid.epub',b'broken').status_code==422
    payload=(store.books()/'归来.epub').read_bytes()
    assert submit('other.epub',payload).json()['duplicate']
    assert submit('novel.pdf',b'%PDF-1.4 test').json()['duplicate'] is False
    assert a.post('/api/v1/want',json={'q':'一本没有的书'}).status_code==200
    item=sources.wiki_item('孔乙己','孔乙己')
    monkeypatch.setattr(sources,'fetch',lambda *a,**kw: b'<html>No content</html>')
    url='/api/v1/works/'+item['id']
    assert a.post(url+'/acquire',json={}).status_code==409
    page='<div class="mw-parser-output">'+'<p>故事里的小镇，一年过去了。</p>'*70+'</div>'
    monkeypatch.setattr(sources,'fetch',lambda *a,**kw:page.encode())
    assert a.post(url+'/acquire',json={}).status_code==200
    monkeypatch.setattr(sources,'fetch',lambda *a,**kw:pytest.fail('reader must be local'))
    assert '小镇' in a.get(url+'/read').json()['text']


def test_discovery_is_local_and_explainable(instance):
    with store.db() as c:
        for idx,topic in enumerate(['家族命运','反转悬疑','历史人物','企业商业','公司生意','工作技巧','模型内核','城市生活']):
            store.upsert(c,dict(id=store.uid(topic),kind='article',title=topic,fmt='text',
                            source=str(idx),body='正文',excerpt='一群人做了不同的选择。'*10))
    items=store.catalogue()
    got=recommend(items)
    assert len(got)==5 and len(set(got))==5 and got==recommend(items)
    assert store.uid('模型内核') not in got
    store.save(got[0],{'feedback':'没兴趣'})
    assert got[0] not in recommend(store.catalogue())


def test_public_list_parsing():
    raw=b'<script type="application/ld+json">{"itemListElement":[{"url":"https://www.thepaper.cn/newsDetail_forward_102","name":"title","datePublished":"2026-01-01"}]}</script>'
    assert sources.paper_entries(raw)==[('https://www.thepaper.cn/newsDetail_forward_102','title','2026-01-01')]


def test_scanned_epub_follows_mixed_html_and_svg_order(instance):
    data=io.BytesIO()
    with ZipFile(data,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        z.writestr('book.opf','<package><manifest><item id="one" href="text/a.xhtml"/></manifest><spine><itemref idref="one"/></spine></package>')
        z.writestr('text/a.xhtml','<body><img src="../z.png"/><svg><image xlink:href="../a.png"/></svg><img src="https://example.org/unrelated.png"/></body>')
        for name,color in [('a.png','white'),('z.png','black')]:
            img=io.BytesIO()
            Image.new('RGB',(20,20),color).save(img,'PNG')
            z.writestr(name,img.getvalue())
    a=browser(instance)
    key=a.post('/api/v1/import',files={'file':('图书.epub',data.getvalue())}).json()['id']
    item=next(x for x in a.get('/api/v1/library').json()['items'] if x['id']==key)
    assert item['image_pages'] and item['units']==2 and item['fmt']=='epub'
    url='/api/v1/works/'+key+'/image?page='
    for page,expected in [(0,0),(1,255)]:
        page_data=a.get(url+str(page)).content
        assert Image.open(io.BytesIO(page_data)).getpixel((0,0))[0]==expected
    assert a.get(url+'2').status_code==404


def test_negative_feedback_keeps_the_only_available_article_eligible(instance):
    a=browser(instance)
    key=store.uid("reading-style-feedback")
    with store.db() as c:
        store.upsert(c,dict(id=key,title='我的群像故事',kind='article',fmt='text',
                            excerpt='普通人从一个小城走出来。'*10,source='人物',body='文本',day=store.today()))
    def library():
        data=a.get('/api/v1/library').json()
        return data['picks'],next(x for x in data['items'] if x['id']==key)
    assert library()[1]['suggestible']
    for label in ['太啰嗦','不喜欢文风','没兴趣']:
        assert a.post('/api/v1/works/'+key+'/state',json={'feedback':label}).status_code==200
        picks,item=library()
        assert key in picks and not item['dismissed'] and item['suggestible']
        assert item['feedback']==label
        assert a.get('/api/v1/works/'+key+'/read').json()['text']=='文本'
    assert a.post('/api/v1/works/'+key+'/state',json={'feedback':''}).status_code==200
    assert library()[1]['suggestible']


def test_library_pages_and_ranked_catalogue(instance):
    public=public_browser()
    from reading.content import ASSETS
    signed=browser(instance)
    for path in ('/shelf?filter=书籍&page=2','/articles?page=2','/search','/weekly'):
        entry=public.get(path)
        assert entry.status_code==302
        assert entry.headers['location']=='https://movie.reading.test/cinema/reading'+path.split('?')[0]
        assert '小城故事' not in entry.text and '/home.js' not in entry.text
        page=signed.get(path)
        assert page.status_code==200 and '/cinema/reading'+ASSETS+'/home.js' in page.text
        assert 'href="/cinema/reading/weekly"' in page.text and 'no-store' in page.headers['cache-control']
    assert public.get('/api/v1/library').status_code==404
    assert signed.get('/weekly/films').status_code==404
    assert signed.get('/weekly/unlisted').status_code==404
    assert signed.get(ASSETS+'/routes.js').status_code==200
    data=signed.get('/api/v1/library').json()
    assert set(data['readingOrder'])=={i['id'] for i in data['items'] if i['suggestible']}
    assert set(data['picks']) <= set(data['readingOrder'])


def test_public_passage_and_cache(instance, monkeypatch):
    from reading import translation
    received=[]
    monkeypatch.setattr(translation.translator,'translation_available',lambda: True)
    monkeypatch.setattr(translation.translator,'_call_gateway',lambda prompt: received.append(prompt) or '有十七扇窗。')
    source='https://aeon.co/essays/sample'
    text='🪟 Hidden. There are 17 windows. Unselected.'+'x'*1700
    key=store.uid(source)
    with store.db() as c:
        store.upsert(c,dict(id=key,kind='article',fmt='text',url=source,source='Aeon',
                            title='Test article',body=text,units=1))
    client=browser(instance)
    route='/api/v1/works/'+key
    data=client.get(route+'/read').json()
    start,end=text.index('There'),text.index(' Unselected')
    req=dict(unit=0,start=start,end=end,revision=data['publicRevision'])
    endpoint=route+'/translation'
    assert not received
    assert public_browser().post(endpoint,json=req,headers=HEADERS).status_code==404
    for patch,status in [({'text':'test'},422),({'start':'2'},422),({'end':start},400),
                         ({'end':start+1601},400),({'unit':1},404),({'end':len(text)+1},400),
                         ({'revision':'0'*64},409)]:
        assert client.post(endpoint,json={**req,**patch}).status_code==status
    assert not received
    first=client.post(endpoint,json=req)
    assert first.json()=={'translation':'有十七扇窗。','cached':False}
    assert client.post(endpoint,json=req).json()['cached'] is True
    assert len(received)==1 and received[0].endswith('"There are 17 windows."')
    assert not any(v in received[0] for v in ('Hidden','Unselected','Test article',source))
    for reply in ('','bad response'):
        monkeypatch.setattr(translation.translator,'_call_gateway',lambda prompt:reply)
        assert client.post(endpoint,json={**req,'start':0}).status_code==502
    monkeypatch.setattr(translation.translator,'translation_available',lambda:False)
    assert client.post(endpoint,json={**req,'start':0}).status_code==503
    assert client.post(endpoint,json=req).json()['cached'] is True


def test_private_and_unknown_text_stay_local(instance,monkeypatch):
    from reading import translation
    monkeypatch.setattr(translation.translator,'_call_gateway',lambda _:pytest.fail('unexpected call'))
    client=browser(instance)
    private=next(x['id'] for x in store.catalogue() if x['fmt']=='epub')
    other='https://unknown.example/story'
    rows=[dict(id=store.uid(other),kind='article',fmt='text',source='Aeon',url=other),
          dict(id='0'*32,kind='article',fmt='text',source='Aeon',url='https://aeon.co/essays/sample'),
          dict(id='1'*32,kind='book',fmt='text',source='手动导入',url='https://www.gutenberg.org/ebooks/13')]
    with store.db() as c:
        for row in rows:
            store.upsert(c,dict(row,title='Test',body='Secret',units=1))
    for key in [private]+[r['id'] for r in rows]:
        path='/api/v1/works/'+key
        data=client.get(path+'/read').json()
        assert 'publicRevision' not in data
        req=dict(unit=0,start=0,end=1,revision=translation.digest(data['text']))
        assert client.post(path+'/translation',json=req).status_code==403
    assert not (store.root()/'translations.sqlite').exists()
    wiki=dict(sources.wiki_item('测试','Sample'),fmt='text')
    assert translation.public_text(wiki)
    assert not translation.public_text(dict(wiki,url=other))


def test_inline_words_keep_spaces():
    from reading.library import plain
    assert plain('<p>Look <i>over</i> there.</p><p>回<b>家</b>了。</p>')=='Look over there.\n\n回家了。'


def test_snapshot_is_private_and_tracks_uncheckpointed_changes(instance):
    from reading import snapshot
    client=browser(instance)
    first=client.get('/api/v1/library',headers={'Accept-Encoding':'gzip'})
    data=first.json()
    assert first.headers['content-encoding']=='gzip' and 'no-store' in first.headers['cache-control']
    since='?since='+data['snapshot']
    assert client.get('/api/v1/library'+since).json()=={'snapshot':data['snapshot'],'unchanged':True}
    key=next(x['id'] for x in data['items'] if x['fmt']=='epub')
    # Keep the connection open so the new position remains in the sqlite WAL.
    with store.db() as conn:
        conn.execute('SELECT count(*) FROM works').fetchone()
        assert store.save(key,{'rev':0,'position':dict(mode='text',unit=0,offset=.34,percent=17)})==1
        full=client.get('/api/v1/library'+since).json()
        assert full.get('snapshot')!=data['snapshot']
        assert next(x for x in full['items'] if x['id']==key)['position']['percent']==17
        fast=client.get('/api/v1/continue?detail=true').json()['item']
        assert fast['id']==key and fast['position']['offset']==.34 and fast['rev']==1
        assert not {'body','location'} & fast.keys()
    assert snapshot.signature()[0]==store.root()


def test_local_pdf_facts_are_derived_not_persisted(instance,monkeypatch):
    from reading import previews, discovery
    path=store.books()/'普通原件.pdf'
    im=Image.new('RGB',(700,950),'#335566')
    im.paste((240,220,180),(60,60,520,350))
    im.save(path,'PDF',author='Mira Lin',title='A local document')
    original=path.read_bytes()
    store.index()
    row=store.one(file_id(path))
    def forbidden(*a,**kw):
        raise AssertionError("Private document must stay local")
    monkeypatch.setattr(discovery,'fetch',forbidden)
    previews.generate(previews.identify(row),'pdf')
    client=browser(instance)
    item=next(x for x in client.get('/api/v1/library').json()['items'] if x['id']==row['id'])
    assert item['cover']==1 and item['author']=='Mira Lin' and item['pages']==1
    assert client.get('/api/v1/works/'+row['id']+'/about').json()['people'][0]['name']=='Mira Lin'
    response=client.get('/api/v1/works/'+row['id']+'/image')
    assert response.status_code==200 and response.headers['content-type']=='image/jpeg'
    with Image.open(io.BytesIO(response.content)) as pic:
        assert pic.width<=400 and pic.height<=600
    assert row==store.one(row['id']) and path.read_bytes()==original
    path.write_bytes(b'not a PDF')
    assert client.get('/api/v1/works/'+row['id']+'/image').status_code==404
    assert not previews.pdf(path)
    assert not previews.byline('Microsoft Office') and not previews.byline('admin@example.org')
    assert previews.front_author('书名\n作者：林宁\n其他')=='林宁'


def test_article_byline_visibility_and_creator_identity(instance):
    from bs4 import BeautifulSoup
    raw='<script type="application/ld+json">{"@type":"NewsArticle","author":[{"@type":"Person","name":"Mira Lin"},{"@type":"Organization","name":"Publisher"}]}</script>'
    assert sources.article_author(BeautifulSoup(raw,'html.parser'),'Letters')=='Mira Lin'
    assert sources.credit('https://example.org/user')==''
    assert sources.attributed('By the time we arrived, it was late.','Letters')==''
    key=store.uid('local story')
    with store.db() as conn:
        store.upsert(conn,dict(id=key,kind='article',title='Quiet morning',source='Letters',fmt='text',
                               day='2026-11-19',body='By Mira Lin\n\nQuiet morning. '*70,excerpt='By Mira Lin\n\nThe sky was clear.'))
    client=browser(instance)
    row=next(x for x in client.get('/api/v1/library').json()['items'] if x['id']==key)
    author=row['people'][0]
    assert author['name']==row['author']=='Mira Lin'
    bio=client.get('/api/v1/creator',params={'key':author['key'],'full':True}).json()
    article=bio['works'][0]
    assert article['category']=='article' and article['published']=='2026-11-19'
    assert article['book']['id']==key and 'body' not in article['book']
    assert not store.one(key)['author']


def test_epub_cover_in_xhtml_is_not_an_arbitrary_illustration(tmp_path):
    from reading.library import describe,render_picture
    p=tmp_path/'story.epub'
    out=io.BytesIO()
    Image.new('RGB',(220,330),'#224466').save(out,'JPEG')
    with ZipFile(p,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfile full-path="OPS/story.opf"/></container>')
        z.writestr('OPS/story.opf','<package><metadata/><manifest><item id="open" href="a.xhtml"/><item id="art" href="art.jpg"/></manifest><spine><itemref idref="open"/></spine></package>')
        z.writestr('OPS/a.xhtml','<html><body><img src="art.jpg"></body></html>')
        z.writestr('OPS/art.jpg',out.getvalue())
    assert describe(p,'test')['cover']==1 and render_picture(p).startswith(b'\xff\xd8')
