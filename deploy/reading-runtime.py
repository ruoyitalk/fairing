"""Candidate isolation on the Homeserver. Originals always mounted read-only."""
import hashlib
import json
from pathlib import Path
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile

LIBRARY=Path('/data/book_fetcher/books')
DATA=Path('/data/reading')
AUTH='/opt/docker/homeserver-context/secrets'
PREPARED=Path('/data/reading-candidates')


def docker(*cmd):
    return sp.check_output(['docker',*map(str,cmd)],text=True).strip()


def run(*cmd,timeout=480):
    sp.run(['docker',*map(str,cmd)],check=True,timeout=timeout)


def directory(root):
    root.mkdir(mode=0o700)
    os.chown(root,1000,1000)


def verify_originals(path):
    expected=json.loads((path/'books.manifest.json').read_text())
    def digest(f):
        h=hashlib.sha256()
        with f.open('rb') as stream:
            while block:=stream.read(1024*1024):
                h.update(block)
        return h.hexdigest()
    files={str(p.relative_to(LIBRARY)):digest(p) for p in LIBRARY.rglob('*') if p.is_file() and not p.is_symlink()}
    if files!=expected:
        raise RuntimeError('Original library differs from snapshot')
    print('verified original files',len(files),flush=True)


def flags(root,staging):
    opts=['--network','docker_proxy','--user','1000:1000','--group-add','0','--group-add','44',
          '--group-add','993','--group-add','65532','--read-only','--cap-drop','ALL',
          '--security-opt','no-new-privileges:true','--pids-limit','512','--cpu-shares','256',
          '--label','com.centurylinklabs.watchtower.enable=false','--memory','4g','--memory-swap','4g',
          '--memory-reservation','3g','--tmpfs','/tmp:rw,noexec,nosuid,size=512m,mode=1777,uid=1000,gid=1000',
          '-v',f'{root}:/data/reading','-v',f'{LIBRARY}:/app/books:ro']
    if staging:
        opts+=['--tmpfs','/data/fairing:rw,noexec,nosuid,size=8m,uid=1000,gid=1000']
    else:
        opts+=['--env-file','/opt/docker/fairing/.env',
               '-v','/data/fairing:/data/fairing','-v','/data/news:/data/news',
               '-v','/data/ruoyi_download:/data/ruoyi_download',
               '-v','/data/fairing-backups:/data/fairing-backups','-v','/data/payload:/data/payload',
               '-v','/opt/docker/payload_git:/payload:ro','-v','/opt/docker/fairing/config:/app/config:ro',
               '-v','/opt/docker/hf_cache:/cache/huggingface:ro',
               '-e','HF_HOME=/cache/huggingface','-e','HF_HUB_OFFLINE=1','-e','CUDA_VISIBLE_DEVICES=',
               '-e','PAYLOAD_ROOT=/payload','-e','PAYLOAD_DATA_DIR=/data/payload','-e','NEWS_DIR=/data/news',
               '-e','KNOWLEDGE_DIR=/data/ruoyi_download','-e','BACKUP_DIR=/data/fairing-backups']
    return opts+['-e','HOME=/tmp/fairing-home','-e','DATA_DIR=/data/fairing',
                 '-e','FAIRING_SECRET_DIR=/run/homeserver-secrets',
                 '-e','FAIRING_OIDC_REDIRECT_URI='+('http://127.0.0.1:8501' if staging else 'https://ruoyi.net.cn')+'/oauth2callback',
                 '-v',AUTH+':/run/homeserver-secrets:ro']


def stage(rev):
    tag=rev[:12]
    image='fairing:'+tag
    candidate='reading-test-'+tag
    PREPARED.mkdir(mode=0o700,exist_ok=True)
    path=PREPARED/tag
    if path.exists():
        if not (path/'reading.sqlite').is_file():raise RuntimeError('Unknown staging directory')
    else:
        directory(path)
    verify_originals(Path(os.environ['READING_SNAPSHOT']))
    print('indexing isolated collection',flush=True)
    run('run','--rm','--name',candidate+'-sync',*flags(path,True),image,'python','-m','reading.sync')
    trial=Path(tempfile.mkdtemp(prefix='trial-',dir=PREPARED))
    started=False
    try:
        os.chown(trial,1000,1000)
        sp.run(['cp','-a',str(path)+'/.' ,trial],check=True)
        docker('run','-d','--name',candidate,'--restart=no',*flags(trial,True),
               '-p','127.0.0.1:18501:8501',image)
        started=True
        run('exec',candidate,'python','deploy/reading-check.py')
        (path.parent/(tag+'.verified')).write_text(rev)
    finally:
        if started:
            docker('rm','-f',candidate)
        shutil.rmtree(trial)
    print('STAGED',rev)


if __name__=='__main__':
    action,rev=sys.argv[1:]
    assert action=='stage' and re.fullmatch('[0-9a-f]{40}',rev)
    stage(rev)
