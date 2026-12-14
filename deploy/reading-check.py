"""Run inside the candidate. Login via local recovery, no credentials leave this process."""
import io,os,sys,time,requests
from pathlib import Path
from zipfile import ZipFile
from PIL import Image
import hashlib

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
    a=session()
    assert '若呓阅读' in a.get(base+'/').content.decode()
    for f in ['site.css','home.js','reader.js','week.js','lab.js','lab.css','vendor/pdf.min.mjs','vendor/pdf.worker.min.mjs','vendor/epub.min.js']:
        r=a.get(base+'/static/'+f)
        assert r.status_code==200 and len(r.content)>500,(f,r.status_code)
    data=a.get(base+'/api/v1/library').json()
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
    if readonly:return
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
