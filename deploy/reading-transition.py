"""One-time transition from the separate Fairing and Book Fetcher services.

Run on the host, from an immutable staged release. Never rewrite book files.
"""
from pathlib import Path
import fcntl
import hashlib
import http.client
import json
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse

P = Path('/opt/docker')
SNAPSHOT = Path('/var/backups/reading-20261214')
LIVE = P/'fairing/config'
OLD = {'fairing': '1f86c523ce47', 'book-fetcher': '00616598876a'}
SUFFIX = '-rollback-20261214'
DAILY = Path('/usr/local/sbin/fairing-daily-run')
ARCHIVE = P/'book-fetcher-secrets'
DIGEST = ARCHIVE/'reading-verifier.runtime'
REV = Path.cwd().name
if not re.fullmatch('[a-f0-9]{40}',REV) or Path.cwd().parent != P/'fairing-releases':
    raise RuntimeError('Select the staged on-host release')
TAG = REV[:12]
IMAGE = 'fairing:'+TAG
runtime = runpy.run_path('deploy/reading-runtime.py')
docker = runtime['docker']
candidate = runtime['PREPARED']/TAG
data = runtime['DATA']


def require(ok,message):
    if not ok:
        raise RuntimeError(message)


def check_identity(name):
    return docker('inspect','--format','{{index .Config.Labels "org.opencontainers.image.revision"}}',name)


def copy_atomic(source,dest,mode):
    new = dest.with_name(dest.name+'.reading-next')
    with source.open('rb') as inp, new.open('xb') as out:
        shutil.copyfileobj(inp,out)
        out.flush()
        os.fchmod(out.fileno(), mode)
        os.fsync(out.fileno())
    os.replace(new,dest)


def prepare():
    require((candidate.parent/(TAG+'.verified')).read_text()==REV,'Unverified catalogue')
    require((P/'home-portal-reading-20261214/verified').is_file(),'Portal stage required')
    require(check_identity(IMAGE)==REV,'Image revision mismatch')
    for name,old in OLD.items():
        require(check_identity(name)==old,'Unexpected running version')
        require(docker('inspect','--format','{{.State.Running}}',name)=='true','Service offline')
        require(not docker('ps','-aq','--filter','name=^/'+name+SUFFIX+'$'),'Rollback name exists')
    require(not data.exists(),'Reading data already exists. Do not replace it.')
    require((LIVE/'sources.yaml').read_bytes()==(SNAPSHOT/'feeds/sources.yaml').read_bytes(),
            'Source drift')
    require(DAILY.read_bytes()==(SNAPSHOT/DAILY.name).read_bytes(),'Schedule drift')
    require(not (LIVE/'reading-sources.yaml').exists(),'Unexpected prior source list')
    runtime['verify_originals'](SNAPSHOT)
    with sqlite3.connect('file:'+str(candidate/'reading.sqlite')+'?mode=ro',uri=True) as db:
        require(db.execute('pragma integrity_check').fetchone()[0]=='ok','DB check failed')
        require(db.execute('select count(*) from state').fetchone()[0]==0,'Nonpristine catalogue')
    secret=(ARCHIVE/'service_key.runtime').read_text().strip()
    require(secret,'Missing legacy service key')
    digest=hashlib.sha256(secret.encode()).hexdigest()
    if DIGEST.exists():
        require(not DIGEST.is_symlink() and DIGEST.read_text()==digest,'Legacy key changed')
    else:
        with DIGEST.open('x') as f:
            os.fchmod(f.fileno(),0o400)
            f.write(digest)
            os.fchown(f.fileno(),1000,1000)


def launch(name,root,trial):
    flags=runtime['flags'](root,trial)
    if trial:
        uri='FAIRING_OIDC_REDIRECT_URI=http://127.0.0.1:8501/oauth2callback'
        flags[flags.index(uri)]='FAIRING_OIDC_REDIRECT_URI=https://ruoyi.net.cn/oauth2callback'
        flags+=['-p','127.0.0.1:18501:8501','--restart','no']
    else:
        flags+=['-p','127.0.0.1:8501:8501','-p','127.0.0.1:8510:8501',
                '--restart','unless-stopped']
    flags+=['-v',f'{DIGEST}:/run/reading-verifier:ro',
            '-e','LEGACY_KEY_DIGEST_FILE=/run/reading-verifier',
            '-e','READING_DIR=/data/reading','-e','BOOKS_DIR=/app/books']
    return docker('run','-d','--name',name,*flags,IMAGE)


def check(port):
    def request(path,auth=False,partial=False):
        headers={'Host':'book.ruoyi.net.cn'}
        if auth:
            headers['X-API-Key']=(ARCHIVE/'service_key.runtime').read_text().strip()
        if partial:
            headers['Range']='bytes=0-3'
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
        try:
            c.request('GET',path,headers=headers)
            r=c.getresponse()
            return r.status,r.getheader('Location'),r.read(5 if partial else 2_000_000)
        finally:
            c.close()
    for _ in range(24):
        try:
            if request('/health')[0]==200:
                break
        except (OSError,http.client.HTTPException):
            pass
        time.sleep(1)
    else:
        raise RuntimeError('Service not ready')
    require(request('/')[:2]==(302,'https://ruoyi.net.cn/'),'Legacy redirect failed')
    require(request('/books')[0]==401,'Private library exposed')
    status,_,body=request('/books',True)
    require(status==200,'Legacy reader failed')
    files=json.loads(body)
    expected={'/app/books/'+f.name for f in runtime['LIBRARY'].iterdir() if f.is_file() and
              not f.is_symlink() and f.suffix.lower() in ('.epub','.pdf','.cbz')}
    require({f['path'] for f in files}==expected,'Incomplete legacy catalogue')
    url='/books/file?'+urllib.parse.urlencode({'path':files[0]['path']})
    status,_,buf=request(url,True,True)
    require(status==206 and len(buf)==4,'Legacy file range unsupported')
    print('Verified legacy redirect, protected list and file read:',len(files),flush=True)


def trial():
    name='reading-final-check-'+TAG
    launch(name,candidate,True)
    try:
        check(18501)
        runtime['run']('exec',name,'python','-W','ignore','deploy/reading-check.py','--read-only')
    finally:
        docker('rm','-f',name)
    print('HTTPS and compatibility trial passed',flush=True)

def install():
    # The catalogue and copies live separately. This directory is never overwritten,
    # including during a failed activation.
    require('book-fetcher' not in (P/'home-portal-services.json').read_text(),'Switch the verified portal first')
    changes=[(Path('config/sources.yaml'),LIVE/'sources.yaml',SNAPSHOT/'feeds/sources.yaml',0o644),
             (Path('deploy/fairing-daily-run'),DAILY,SNAPSHOT/DAILY.name,0o755),
             (Path('config/reading-sources.yaml'),LIVE/'reading-sources.yaml',None,0o644)]
    require(all(src.is_file() and not dest.is_symlink() for src,dest,_,_ in changes),'Check deployment paths')
    for directory in ['/data/fairing','/data/news','/data/ruoyi_download',
                      '/data/fairing-backups','/data/payload','/opt/docker/payload_git','/opt/docker/hf_cache']:
        require(Path(directory).is_dir(),'Missing production volume')
    prepared=candidate.parent/(TAG+'-activate')
    require(not prepared.exists(),'Check activation directory')
    subprocess.run(['cp','-a',candidate,prepared],check=True)
    require(not data.exists(),'Reading path is no longer empty')
    prepared.rename(data)
    stopped=[]
    renamed=[]
    installed=[]
    new=None
    try:
        for name in OLD:
            docker('stop',name)
            stopped.append(name)
            docker('rename',name,name+SUFFIX)
            renamed.append(name)
            docker('update','--restart=no',name+SUFFIX)
        for spec in changes:
            src,dest,_,mode=spec
            copy_atomic(src,dest,mode)
            installed.append(spec)
        new=launch('fairing',data,False)
        check(8510)
        require(check_identity('fairing')==REV,'Unexpected running image')
        runtime['run']('exec','fairing','python','-W','ignore','deploy/reading-check.py','--read-only')
        runtime['run']('exec','fairing','python','deploy/fairing-runtime-smoke.py',timeout=130)
        runtime['verify_originals'](SNAPSHOT)
        require(docker('inspect','fairing','--format','{{.State.Running}}')=='true','Service offline')
        print('READING LIVE',REV,flush=True)
    except BaseException:
        if new:
            docker('rm','-f',new)
        for src,dest,before,mode in reversed(installed):
            if before:
                copy_atomic(before,dest,mode)
            elif dest.read_bytes()==src.read_bytes():
                dest.unlink()
        for name in renamed:
            docker('rename',name+SUFFIX,name)
            docker('update','--restart=unless-stopped',name)
        for name in stopped:
            docker('start',name)
        print('Previous services restored. New data retained at',data,flush=True)
        raise


if __name__=='__main__':
    action=sys.argv[1]
    require(action in ('verify','install'),'Use verify or install')
    with open('/data/fairing/fairing_run.lock','rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prepare()
        trial()
        if action=='install':
            install()
