"""Promote an already verified website image without replacing any library data.

Run on the server from an immutable staged revision. The only supported schema
addition is the acquisition queue. Validate a database copy before activation.
"""
import fcntl
from pathlib import Path
import re
import runpy
import sqlite3
import sys
import time
import os
import tempfile
import shutil

def verify_upgrade(backup,transition):
    # Run the exact image on a copy with no network, secrets or original books.
    with tempfile.TemporaryDirectory(dir=transition['runtime']['PREPARED'],prefix='upgrade-') as scratch:
        path=Path(scratch)
        os.chown(path,1000,1000)
        target=path/'reading.sqlite'
        shutil.copyfile(backup,target)
        os.chown(target,1000,1000)
        script="""
from reading import store, orders, catalogue
def snapshot():
    with store.db() as c:
        return {t:list(c.execute('SELECT * FROM '+t+' ORDER BY rowid')) for t in ('works','files','state','sources')}
before=snapshot()
orders.setup()
orders.setup()
assert snapshot()==before
with store.db() as c:
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not c.execute('PRAGMA foreign_key_check').fetchone()
    assert c.execute('SELECT count(*) FROM reading_requests').fetchone()[0]>=0
assert catalogue.find('三国演义') and catalogue.find('飞行魔药')
print('copy upgrade twice, all original rows unchanged')
"""
        transition['runtime']['run']('run','--rm','--network','none','--read-only',
            '--user','1000:1000','--cap-drop','ALL','--security-opt','no-new-privileges:true',
            '-v',str(path)+':/data/reading',transition['IMAGE'],'python','-B','-c',script)


def main(previous):
    transition = runpy.run_path(str(Path(__file__).with_name('reading-transition.py')))
    require = transition['require']
    docker = transition['docker']
    run = transition['runtime']['run']
    check = transition['check']
    current = transition['check_identity']
    data = transition['data']
    tag = transition['TAG']
    rev = transition['REV']
    image = transition['IMAGE']
    require(re.fullmatch('[0-9a-f]{40}',previous) and previous != rev, 'Specify the deployed revision')
    require(current('fairing') == previous and current(image) == rev, 'Unexpected version')
    require((transition['candidate'].parent/(tag+'.verified')).read_text() == rev, 'Not staged')
    prev = Path.cwd().parent/previous
    expected=(prev/'reading/store.py').read_text().replace("row['source']=='手动导入'",
                    "row['source'] in ('手动导入','自动获取')")
    require(expected==Path('reading/store.py').read_text(),'Unknown storage migration')
    for f in ['deploy/fairing-daily-run','config/sources.yaml',
              'deploy/reading-runtime.py','config/reading-sources.yaml']:
        require((prev/f).read_bytes()==Path(f).read_bytes(),'Use a migration for schema, schedule, runtime or source changes')
    require(transition['DIGEST'].is_file(),'Compatibility configuration missing')
    rollback = 'fairing-rollback-'+previous[:12]
    require(not docker('ps','-aq','--filter','name=^/'+rollback+'$'),'Rollback name exists')
    with open('/data/fairing/fairing_run.lock','rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        transition['trial']()
        # Keep the live DB in place. No staged catalogue, feedback or files are copied.
        database = data/'reading.sqlite'
        require(database.is_file() and not database.is_symlink(),'No live database')
        backup = data/'snapshots'/('prior-'+tag+'-'+str(time.time_ns())+'.sqlite')
        with sqlite3.connect('file:'+str(database)+'?mode=ro',uri=True) as src:
            with sqlite3.connect(backup) as out:
                src.backup(out)
                require(out.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Snapshot invalid')
            out.close()
        src.close()
        backup.chmod(0o600)
        verify_upgrade(backup,transition)
        require(current('fairing')==previous,'Release changed while verifying')
        renamed=False
        new=None
        docker('stop','fairing')
        try:
            docker('rename','fairing',rollback)
            renamed=True
            docker('update','--restart=no',rollback)
            new=transition['launch']('fairing',data,False)
            check(8510)
            run('exec','fairing','python','-W','ignore','deploy/reading-check.py','--read-only')
            run('exec','fairing','python','-W','ignore','deploy/fairing-runtime-smoke.py',timeout=130)
            require(current('fairing')==rev and docker('inspect','fairing','--format',
                    '{{.State.Running}}')=='true','Service unavailable')
            print('Reading updated',rev)
        except BaseException:
            if new:
                docker('rm','-f',new)
            if renamed:
                docker('rename',rollback,'fairing')
                docker('update','--restart=unless-stopped','fairing')
            docker('start','fairing')
            print('Reading restored to previous image, all live data kept')
            raise

if __name__=='__main__':
    main(sys.argv[1])
