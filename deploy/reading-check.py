"""Run inside the candidate. Login via local recovery, no credentials leave this process."""
import io,os,sys,time,requests
from pathlib import Path
from zipfile import ZipFile
from PIL import Image
import hashlib
import re

local='http://127.0.0.1:8501'
base=os.environ['FAIRING_OIDC_REDIRECT_URI'].split('/oauth2callback')[0]
def session():
    if base.startswith('https://'):
        # The production cookie is Secure. Use the ASGI test client in-process.
        from fastapi.testclient import TestClient
        sys.path.insert(0,'/app')
        from reading.app import app
        s=TestClient(app,base_url=base)
    else:
        assert base==local
        s=requests.Session()
    s.headers.update({'Origin':os.environ['FAIRING_OIDC_REDIRECT_URI'].split('/oauth2callback')[0],
                      'X-Reading':'1'})
    r=s.post(base+'/auth/local',json={'password':(Path(os.environ['FAIRING_SECRET_DIR'])/'context_password').read_text().strip()},timeout=8)
    assert r.status_code==200,r.status_code
    return s


def isolated():
    # Only reading-runtime.stage uses this exact loopback origin and a scratch
    # Fairing data volume. Production and HTTPS trials must not write fixtures.
    if base!=local:
        return False
    return any(line.split()[1:3]==['/data/fairing','tmpfs']
               for line in Path('/proc/mounts').read_text().splitlines())


def run(readonly=True):
    if not readonly and not isolated():
        raise RuntimeError('Write checks require an isolated reading candidate')
    for attempt in range(28):
        try:
            if requests.get(local+'/health',timeout=2).status_code==200:break
        except requests.RequestException:pass
        time.sleep(1)
    else:raise RuntimeError('health not ready')
    assert requests.get(local+'/api/v1/library').status_code==401
    assert requests.get(local+'/books').status_code==401
    assert requests.get(local+'/api/v1/requests').status_code==401
    a=session()
    html=a.get(base+'/').content.decode()
    assert '若呓阅读' in html
    assets=re.search(r'src="(/static/r-[0-9a-f]{16})/home\.js"',html)[1]
    for page in ['/shelf?filter=书籍&page=2','/articles?page=2','/search','/requests','/weekly','/weekly/films']:
        view=a.get(base+page)
        assert view.status_code==200 and assets+'/home.js' in view.text and 'href="/weekly"' in view.text
    print('protected library, article, search, request and supplement routes verified')
    for f in ['site.css','home.js','routes.js','market.js','reader.js','passage.js','parallel.js','week.js','lab.js','lab.css','vendor/pdf.min.mjs','vendor/pdf.worker.min.mjs','vendor/epub.min.js']:
        r=a.get(base+assets+'/'+f)
        assert r.status_code==200 and len(r.content)>500,(f,r.status_code)
    data=a.get(base+'/api/v1/library').json()
    assert set(data['readingOrder'])=={i['id'] for i in data['items'] if i['suggestible']}
    assert {'writer','scnu','fudan','zsit','fjnu','isbn','hk','novels','nonfiction'}<=data['market'].keys()
    for name in ('mainland','isbn','hk','novels','nonfiction','recent'):
        page=a.post(base+'/api/v1/catalogue',json={'view':name},timeout=12)
        assert page.status_code==200,(name,page.status_code)
        rows=page.json()['results']
        assert isinstance(rows,list) and len(rows)<=18
        if name=='recent':
            assert all(x['origin']=='pg' and not x.get('notice') for x in rows)
        else:
            assert all(x['notice'] and x['fmt']=='wanted' and 'origin' not in x for x in rows)
    print('verified local discovery views without requesting a download')
    weekly=data['weekly']
    assert len(weekly['films'])==5 and weekly['lab'] in ('time','life','vote','road')
    assert all(row['choices'] for row in weekly['films'])
    for lab in ('time','life','vote','road'):
        r=a.get(base+'/api/v1/labs/'+lab+'/download')
        assert r.status_code==200 and 'attachment;' in r.headers['content-disposition']
        assert 'mountLab' in r.text and 'fetch(' not in r.text and 'https://' not in r.text
    print('verified weekly picks and four self-contained tools')
    items=data['items']
    books=[x for x in items if x['source']=='家庭藏书']
    articles=[x for x in items if x['kind']=='article']
    print('catalogue',len(books),'articles',len(articles),'picks',len(data['picks']),'sources',[(s['source'],s['articles']) for s in data['sources'] if s['articles']])
    old_list=a.get(base+'/books').json()
    assert {x['path'] for x in old_list}=={str(p) for p in Path('/app/books').iterdir()
                  if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.epub','.pdf','.cbz')}
    assert a.get(base+'/books/file',params={'path':old_list[0]['path']},
                 headers={'Range':'bytes=0-3'}).status_code==206
    assert books and all(x.get('archive')=='旧资料' and not x['suggestible'] for x in books)
    assert not any(x.get('archive') and x['id'] in data['readingOrder'] for x in items)
    assert all(not x['ready'] and x['edition'] and not x['dismissed'] for x in data['offers'])
    assert data['catalogue']['pg']['zh']>0
    if not readonly:
        assert data['offers']
    print('reference books excluded',len(books),'orderable picks',len(data['offers']))
    assert len(articles)>0 and len(data['picks'])>=3
    api=base+'/api/v1/works/'
    assert len(a.get(api+articles[0]['id']+'/read').json()['text'])>=800
    pdf=next(x for x in books if x['fmt']=='pdf')
    r=a.get(api+pdf['id']+'/file',headers={'Range':'bytes=0-3'})
    assert r.status_code==206 and r.content==b'%PDF'
    epubs=[x for x in books if x['fmt']=='epub']
    checked=0
    for x in epubs:
        if x.get('image_pages'):
            for page in {0,x['units']//2,x['units']-1}:
                resp=a.get(api+x['id']+'/image',params={'page':page})
                assert resp.status_code==200 and resp.content[:2]==b'\xff\xd8'
            print('illustrated EPUB pages',x['units'])
            checked+=1
            continue
        r=a.get(api+x['id']+'/read',params={'unit':x['preview']},timeout=15)
        if r.status_code==200 and r.json()['toc'] and r.json()['text']:checked+=1
    print('epub previews with text or images',checked,'of',len(epubs))
    assert checked==len(epubs)
    book_results=a.post(base+'/api/v1/catalogue',json={'q':'三国演义'}).json()
    comic_results=a.post(base+'/api/v1/catalogue',json={'q':'飞行魔药','kind':'comic'}).json()
    assert a.get(base+'/api/v1/requests').status_code==200
    assert book_results['results'] and comic_results['results']
    print('public catalogue',book_results['counts'],flush=True)
    if readonly:return
    # Only the disposable integration copy receives requests. Never write to the live shelf.
    assert base==local
    local_ids={x['id'] for x in items}
    local_titles={x['title'] for x in items if x['ready']}
    def place(entry):
        url=base+'/api/v1/requests'
        response=a.post(url,json={'edition':entry['id']},timeout=8)
        assert response.status_code==202
        assert a.post(url,json={'edition':entry['id']},timeout=8).status_code==202
        for _ in range(150):
            req=[r for r in a.get(url,timeout=8).json()['requests'] if r['id']==entry['id']]
            assert len(req)==1
            if req[0]['status']=='ready':
                key=req[0]['work']
                assert key not in local_ids
                return key
            if req[0]['status'] not in ('queued','working'):
                raise RuntimeError(('Acquisition stopped',req[0]['status'],req[0]['note']))
            time.sleep(2)
        raise RuntimeError('Acquisition timed out')
    pg=next(x for x in book_results['results'] if x['title'] not in local_titles)
    pg_key=place(pg)
    new_epub=next(x for x in a.get(base+'/api/v1/library').json()['items'] if x['id']==pg_key)
    chapter=a.get(api+pg_key+'/read',params={'unit':new_epub['preview']}).json()
    assert new_epub['fmt']=='epub' and len(chapter['text'])>250 and len(chapter['toc'])>1
    print('new requested book, readable chapters',len(chapter['toc']),flush=True)
    comic_key=place(next(x for x in comic_results['results'] if x['title'] not in local_titles))
    new_comic=next(x for x in a.get(base+'/api/v1/library').json()['items'] if x['id']==comic_key)
    assert new_comic['fmt']=='cbz' and new_comic['units']>=2
    for page in range(new_comic['units']):
        assert a.get(api+comic_key+'/image',params={'page':page}).content[:2]==b'\xff\xd8'
    print('new requested comic, all pages opened',new_comic['units'],flush=True)
    waiting=a.post(base+'/api/v1/requests',json={'title':'仅用于验证缺书状态的假想作品20261214'}).json()
    for _ in range(30):
        job=next(x for x in a.get(base+'/api/v1/requests').json()['requests'] if x['id']==waiting['id'])
        if job['status']=='waiting':break
        time.sleep(.25)
    assert job['status']=='waiting' and job['due']>time.time()+86000
    assert a.post(base+'/api/v1/requests/'+job['id']+'/cancel',json={}).status_code==200
    print('unavailable title queued for daily retry and cancelled',flush=True)
    b=session()
    title=max((x for x in epubs if not x['image_pages']),key=lambda x:x['units'])
    key=title['id']
    mark={'position':{'mode':'text','unit':title['preview'],'offset':.4,'percent':14},'rev':title['rev']}
    assert a.post(api+key+'/state',json=mark).status_code==200
    assert b.post(api+key+'/state',json=mark).status_code==409
    y=next(x for x in b.get(base+'/api/v1/library').json()['items'] if x['id']==key)
    assert y['position']['offset']==.4
    buf=io.BytesIO()
    img=io.BytesIO()
    Image.new('RGB',(20,20),'white').save(img,'PNG')
    with ZipFile(buf,'w') as z:
        for i in range(3):z.writestr(f'{i}.png',img.getvalue())
    comic=a.post(base+'/api/v1/import',files={'file':('test.cbz',buf.getvalue())}).json()
    assert b.get(api+comic['id']+'/image?page=2').status_code==200
    wk=next(x for x in items if x['source']=='维基文库' and x['title']=='狂人日记')
    assert a.post(api+wk['id']+'/acquire',timeout=22).ok
    assert len(b.get(api+wk['id']+'/read').json()['text'])>1000
    assert a.post(base+'/auth/logout').ok
    assert a.get(base+'/api/v1/library').status_code==401
    print('two sessions, stale-write, comic, external-to-local text, logout verified')

if __name__=='__main__':
    run(readonly='--read-only' in sys.argv or base!=local)
