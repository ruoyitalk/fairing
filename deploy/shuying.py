"""Test, promote or verify the private content service without moving live data."""
import contextlib
import fcntl
import grp
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

LIVE = 'fairing'
SOCKETS = Path('/var/lib/shuying-reader')
MOVIE = Path('/opt/movie-home/current')
LOCK = Path('/run/lock/homeserver-deploy.lock')
SCHEDULE = Path('/data/fairing/fairing_run.lock')


def require(valid, message):
    if not valid:
        raise RuntimeError(message)


@contextlib.contextmanager
def exclusive(path, mode='rb'):
    with path.open(mode) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def snapshot(data, target, *, compare_rows=False):
    active = data/'reading.sqlite'
    require(active.is_file() and not active.is_symlink() and not target.exists() and not target.is_symlink(),
            'Invalid snapshot path')
    with target.open('xb') as new:
        os.fchmod(new.fileno(),0o600)
    with contextlib.closing(sqlite3.connect(active.as_uri()+'?mode=ro', uri=True)) as src:
        with contextlib.closing(sqlite3.connect(target)) as dest:
            src.backup(dest)
            require(dest.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'Snapshot invalid')
            require(not dest.execute('PRAGMA foreign_key_check').fetchone(), 'Snapshot references invalid')
            counts = [dest.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                      for table in ('files','state','reading_requests')]
            # Hash through the open backup connection. Reopening a WAL snapshot
            # read-only can leave root-owned -wal and -shm files in the worker's directory.
            return (counts, saved_rows(dest)) if compare_rows else counts


def saved_rows(conn):
    """Compare the entire original index, progress, jobs and prior pins on the isolated copy."""
    result = {}
    for table in ('files','state','reading_requests','reading_bookmarks','reading_resume_hidden'):
        digest = hashlib.sha256()
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        # The first release with bookmarks adds an empty table to existing libraries.
        if table not in ('reading_bookmarks','reading_resume_hidden') or exists:
            for row in conn.execute('SELECT * FROM '+table+' ORDER BY rowid'):
                digest.update(repr(row).encode('utf-8') + b'\n')
        result[table] = digest.digest()
    return result


def socket_dir(path):
    gid = grp.getgrnam('movie-home').gr_gid
    if not path.exists():
        path.mkdir(mode=0o700)
    require(not path.is_symlink() and path.is_dir(), 'Invalid socket directory')
    require(not any(path.iterdir()), 'Socket directory is occupied')
    os.chown(path, 1000, gid)
    path.chmod(0o2710)


BINDINGS = {'reader-llm':'LLM_GATEWAY_API_KEY', 'reader-search':'SEARCH_GATEWAY_API_KEY',
            'reader-mail':'SMTP_PASSWORD'}
SETTINGS = frozenset('SMTP_HOST SMTP_PORT SMTP_USER MAIL_TO DATA_DIR NEWS_DIR BACKUP_DIR KNOWLEDGE_DIR RUN_NO_MAIL MAIL_SPLIT_N SEARCH_GATEWAY_URL TRANSLATOR LLM_GATEWAY_URL RUN_CHINESE'.split())


def public_settings(raw):
    return ''.join(line + '\n' for line in raw.splitlines()
                   if '=' in line and line.partition('=')[0] in SETTINGS)


def flags(runtime, data, sockets, origin, trial):
    options = runtime['flags'](data, trial)
    # The worker only needs its local data and sources. Do not carry forward
    # the Google login, household password, session secrets or legacy API key.
    args = []
    it = iter(options)
    for key in it:
        if key == '--read-only':
            args.append(key)
            continue
        value = next(it)
        if value.startswith(('FAIRING_OIDC_REDIRECT_URI=', 'FAIRING_SECRET_DIR=')) or (
                key == '-v' and value.endswith(':/run/homeserver-secrets:ro')):
            continue
        if trial and key == '--network':
            value = 'none'
        if key == '--env-file':
            require(not trial and value == '/opt/docker/fairing/.env', 'Unexpected environment source')
            value = '/run/hs-reader-settings.env'
        args.extend([key, value])
    require('--network' in args and '--read-only' in args, 'Unexpected runtime flags')
    require(not any(v.startswith(('FAIRING_SECRET_DIR=', 'FAIRING_OIDC_', 'READING_VERIFIER='))
                    or ':/run/homeserver-secrets' in v or ':/run/reading-verifier' in v for v in args),
            'Retired credential flags')
    if trial:
        require('--env-file' not in args and '-p' not in args and args[args.index('--network')+1]=='none',
                'Unsafe trial flags')
    args += ['-e','SHUYING_ORIGIN='+origin, '-v', str(sockets)+':/run/shuying:rw',
             '-e','READING_DIR=/data/reading','-e','BOOKS_DIR=/app/books']
    if not trial:
        for item, variable in BINDINGS.items():
            args += ['--mount', f'type=bind,src=/run/hs-app-credentials/{item},dst=/run/{item},readonly',
                     '-e', f'{variable}_FILE=/run/{item}']
        args += ['--restart','unless-stopped','-p','127.0.0.1:8501:8501','-p','127.0.0.1:8510:8501']
    return args


def private_read(directory):
    path = directory/'content.sock'
    for _ in range(75):
        if path.is_socket():
            break
        time.sleep(.4)
    require(path.is_socket() and path.stat().st_mode & 0o777 == 0o660, 'Private socket not ready')
    require(path.stat().st_gid == grp.getgrnam('movie-home').gr_gid, 'Wrong socket group')

    def get(route):
        return subprocess.check_output(['runuser', '-u', 'movie-home', '--', 'curl', '-qfsS',
            '--noproxy', '*', '--unix-socket', str(path), '--max-time', '30',
            'http://reader.local'+route], timeout=35)
    require(b'/cinema/reading/static/r-' in get('/'), 'Reader page missing')
    library = json.loads(get('/api/v1/library'))
    require(bool(library.get('items')), 'Empty library')
    require(not {'films','seerr'}.intersection(library.get('weekly',{})), 'Unexpected film section')
    key = next((item['id'] for item in library['items'] if item.get('ready') and
                re.fullmatch('[a-zA-Z0-9_-]+',item.get('id',''))), None)
    require(key, 'No readable work')
    location = json.loads(get('/api/v1/works/'+key+'/place'))
    require(isinstance(location['bookmarks'], list) and 'position' in location and 'rev' in location,
            'No single-book location')
    require(isinstance(json.loads(get('/api/v1/requests'))['requests'], list), 'No queue')
    require('item' in json.loads(get('/api/v1/continue')), 'No resume endpoint')
    print('Private shelf and queue verified', flush=True)


def verify_tcp(origin):
    for port in (8501, 8510):
        for route, expected in [('/health',200),('/',302),('/api/v1/library',404),('/books',404)]:
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=6)
            try:
                conn.request('GET',route)
                result = conn.getresponse()
                require(result.status == expected, 'Unexpected public reading route')
                if expected == 302:
                    require(result.getheader('Location') == origin+'/cinema/reading/', 'Unexpected redirect')
                result.read()
            finally:
                conn.close()


def verify_live(ctx, origin):
    docker = ctx['docker']
    require(ctx['check_identity'](LIVE) == ctx['REV'], 'Wrong live revision')
    mounts=json.loads(docker('inspect','--format','{{json .Mounts}}',LIVE))
    require(any(m['Destination']=='/app/books' and not m['RW'] for m in mounts), 'Originals must stay read-only')
    require(not any(m['Destination'].startswith(('/run/homeserver-secrets','/run/reading-verifier'))
                    for m in mounts), 'Retired credentials mounted')
    for item in BINDINGS:
        require(any(m['Destination']=='/run/'+item and not m['RW'] for m in mounts), 'Missing binding')
    docker('exec', LIVE, 'python', '-B', '-c',
           "import os;from fairing.credentials import credential; "
           "assert all(k not in os.environ and credential(k) for k in " + repr(list(BINDINGS.values())) + "); "
           "assert not set(os.environ).intersection({'FIRECRAWL_API_KEY','AUTH_PASSWORD_HASH','BOOKSTACK_TOKEN'})")
    private_read(SOCKETS)
    verify_tcp(origin)
    docker('exec', LIVE, 'python', '-m', 'fairing.runtime_probe')
    print('Verified worker',ctx['REV'],flush=True)


def trial(ctx, origin):
    runtime = ctx['runtime']
    docker = ctx['docker']
    runtime['PREPARED'].mkdir(mode=0o700,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime['PREPARED'], prefix='shuying-') as temp, \
         tempfile.TemporaryDirectory(dir='/var/lib',prefix='shuying-test-') as directory:
        root = Path(temp)
        sockets = Path(directory)
        socket_dir(sockets)
        target = root/'reading.sqlite'
        before, records = snapshot(ctx['data'],target,compare_rows=True)
        require(not any(root.glob('reading.sqlite-*')), 'Candidate snapshot has sidecar files')
        os.chown(root,1000,1000)
        os.chown(target,1000,1000)
        # Keep the downloader idle even when the actual queue has outstanding jobs.
        with exclusive(root/'acquisition.lock','a'):
            os.chown(root/'acquisition.lock',1000,1000)
            cid = docker('run','-d','--name','shuying-trial-'+ctx['TAG'],
                         *flags(runtime,root,sockets,origin,True),ctx['IMAGE'])
            try:
                private_read(sockets)
                require(docker('inspect','--format','{{.HostConfig.NetworkMode}}',cid)=='none','Unexpected networking')
                require(docker('exec',cid,'curl','-s','-o','/dev/null','-w','%{http_code}',
                               'http://127.0.0.1:8501/api/v1/library') == '404', 'Public endpoint leaks books')
            finally:
                docker('stop','-t','12',cid)
                docker('rm',cid)
        after, current = snapshot(root,root/'after.sqlite',compare_rows=True)
        require(before == after,'Trial altered record counts')
        require(records == current,'Trial altered saved library records')
        print('Verified index, progress, requests and bookmark rows on the isolated copy',flush=True)
        print('Isolated copy verified, file/state/queue counts',*before,flush=True)


def stage(ctx, previous, origin):
    docker=ctx['docker']
    base='fairing:'+previous[:12]
    require(docker('inspect','--format','{{.Image}}',LIVE) ==
            docker('image','inspect','--format','{{.Id}}',base), 'Base tag changed')
    old=Path.cwd().parent/previous
    for source in ['deploy/reading-runtime.py','reading/store.py','reading/orders.py','deploy/fairing-daily-run']:
        require((old/source).read_bytes()==Path(source).read_bytes(),'Unexpected storage or job change')
    pin=runpy.run_path('deploy/pdf-wheel.py')
    payload=pin['verified'](sys.stdin.buffer)
    with tempfile.TemporaryDirectory(prefix='shuying-build-') as temp:
        context=Path(temp)/'source'
        shutil.copytree(Path.cwd(),context,symlinks=True)
        with (context/pin['WHEEL']).open('xb') as file:
            file.write(payload)
        docker('build','--network','none','--pull=false','--force-rm','-f','deploy/Dockerfile.shuying',
               '--build-arg','BASE='+base,'--build-arg','REVISION='+ctx['REV'],'-t',ctx['IMAGE'],str(context))
    require(ctx['check_identity'](ctx['IMAGE']) == ctx['REV'], 'Wrong candidate')
    ctx['runtime']['run']('run','--rm','--network','none','--memory','3g','--cpus','2',
                        '--name','shuying-check-'+ctx['TAG'],ctx['IMAGE'],'python','-B','-m','pytest',
                        '-p','no:cacheprovider','-q','--tb=short','tests/test_credentials.py','tests/test_shuying.py','tests/test_shuying_deploy.py','tests/test_reading.py',
                        'tests/test_market.py','tests/test_discovery.py','tests/test_orders.py','tests/test_reading_shelf.py',
                        'tests/test_article_pictures.py','tests/test_reading_guide.py','tests/test_weekly.py')
    trial(ctx, origin)
    marker(ctx).write_text(docker('image','inspect','--format','{{.Id}}',ctx['IMAGE']))
    print('Staged',ctx['REV'])


def marker(ctx):
    return ctx['runtime']['PREPARED']/(ctx['REV']+'.shuying-verified')


def activate(ctx, previous, origin):
    docker=ctx['docker']
    name='fairing-rollback-'+previous[:12]
    require(ctx['check_identity'](ctx['IMAGE'])==ctx['REV'] and
            marker(ctx).read_text()==docker('image','inspect','--format','{{.Id}}',ctx['IMAGE']),
            'Stage and verify this exact image first')
    require(not docker('ps','-aq','--filter','name=^/'+name+'$'),'Rollback name occupied')
    data=ctx['data']
    require(ctx['check_identity'](LIVE)==previous,'Unexpected previous revision')
    (data/'snapshots').mkdir(mode=0o700, exist_ok=True)
    require(not (data/'snapshots').is_symlink(), 'Invalid backup directory')
    backup=data/'snapshots'/('prior-shuying-'+ctx['TAG']+'-'+str(time.time_ns())+'.sqlite')
    print('Backup',backup.name, *snapshot(data,backup),flush=True)
    renamed=False
    cid=None
    try:
        docker('stop','-t','25',LIVE)
        docker('rename',LIVE,name)
        renamed=True
        docker('update','--restart=no',name)
        socket_dir(SOCKETS)
        with tempfile.NamedTemporaryFile(dir='/run', mode='w') as env:
            env.write(public_settings(Path('/opt/docker/fairing/.env').read_text()))
            env.flush()
            args = flags(ctx['runtime'],data,SOCKETS,origin,False)
            args[args.index('--env-file') + 1] = env.name
            cid=docker('run','-d','--name',LIVE,*args,ctx['IMAGE'])
        verify_live(ctx,origin)
    except BaseException:
        if cid:
            docker('rm','-f',cid)
        if renamed:
            docker('rename',name,LIVE)
            docker('update','--restart=unless-stopped',LIVE)
        docker('start',LIVE)
        print('Restored prior reader, live database kept',flush=True)
        raise
    print('Active',ctx['REV'],'rollback container',name,flush=True)


def main(action, previous, movie=None):
    require(action in ('stage','activate','verify') and re.fullmatch('[a-f0-9]{40}',previous),
            'Select a mode and specify previous commit')
    ctx=runpy.run_path('deploy/reading-transition.py')
    require(ctx['REV']!=previous,'Select the new release')
    host=(MOVIE/'domain').read_text().strip()
    require(re.fullmatch('[a-z0-9.-]+',host) and '.' in host,'Check cinema domain')
    origin='https://'+host
    if action in ('activate','verify'):
        require(movie and re.fullmatch('[a-f0-9]{40}',movie) and MOVIE.resolve().name==movie,
                'Check the matching web release first')
    if action=='verify':
        verify_live(ctx,origin)
        return
    os.umask(0o077)
    with exclusive(LOCK,'a'):
        for command in (['/usr/local/sbin/homeserver-deploy-gate','--wait-seconds','60','--json'],
                        ['/usr/local/sbin/network-path-guard','check','--json']):
            subprocess.run(command,timeout=80,check=True,stdout=subprocess.DEVNULL)
        require(ctx['check_identity'](LIVE)==previous,'Check live reader version')
        if action=='stage':
            stage(ctx,previous,origin)
        else:
            with exclusive(SCHEDULE):
                activate(ctx,previous,origin)


if __name__=='__main__':
    main(*sys.argv[1:])
