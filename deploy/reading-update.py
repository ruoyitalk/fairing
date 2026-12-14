"""Promote an already verified website image without replacing any library data.

Run on the server from an immutable staged revision. This procedure supports
code-only releases with the same DB schema, schedule and source list.
"""
import fcntl
from pathlib import Path
import re
import runpy
import sqlite3
import sys
import time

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
    for f in ['reading/store.py','deploy/fairing-daily-run','config/sources.yaml',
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
