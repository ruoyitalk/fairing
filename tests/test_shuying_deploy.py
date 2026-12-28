"""Deployment preflight on a synthetic database and the actual runtime arguments."""
import contextlib
import io
from pathlib import Path
import runpy
import sqlite3

import pytest

ROOT = Path(__file__).resolve().parents[1]/'deploy'
worker = runpy.run_path(str(ROOT/'shuying.py'))
runtime = runpy.run_path(str(ROOT/'reading-runtime.py'))


def test_pdf_dependency_is_verified_before_build():
    pin = runpy.run_path(str(ROOT/'pdf-wheel.py'))
    assert pin['URL'].startswith('https://files.pythonhosted.org/packages/')
    assert pin['URL'].endswith('/'+pin['WHEEL'])
    for payload in (b'', b'incomplete archive'):
        with pytest.raises(ValueError, match="Unexpected PDF"):
            pin['verified'](io.BytesIO(payload))


@pytest.mark.parametrize('trial',[True,False])
def test_runtime_mounts_only_content(tmp_path,trial):
    data = tmp_path/'data'
    options = worker['flags'](runtime,data,tmp_path/'ipc','https://movie.test',trial)
    assert options[options.index('--network')+1] == ('none' if trial else 'docker_proxy')
    assert '--read-only' in options
    assert f'{data}:/data/reading' in options
    assert str(runtime['LIBRARY'])+':/app/books:ro' in options
    assert f'{tmp_path}/ipc:/run/shuying:rw' in options
    assert not any('secret' in arg.lower() or 'oidc' in arg.lower() or 'verifier' in arg.lower()
                   for arg in options)
    if trial:
        assert not set(options).intersection({'-p','--env-file','--restart'})
    else:
        assert [options[i+1] for i,x in enumerate(options) if x=='-p'] == [
            '127.0.0.1:8501:8501', '127.0.0.1:8510:8501']


def test_trial_rejects_future_private_mount(tmp_path):
    def flags(path, trial):
        return runtime['flags'](path,trial)+['-v','/var/tmp/test:/run/reading-verifier:ro']
    with pytest.raises(RuntimeError,match='credential'):
        worker['flags']({'flags':flags},tmp_path,tmp_path,'https://movie.test',True)


def test_consistent_backup_preserves_progress_queue_and_originals(tmp_path):
    src = tmp_path/'reading.sqlite'
    backup = tmp_path/'copy.sqlite'
    with contextlib.closing(sqlite3.connect(src)) as live:
        live.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE files(name TEXT PRIMARY KEY);
            CREATE TABLE state(work TEXT REFERENCES files(name),position INTEGER);
            CREATE TABLE reading_requests(id TEXT, status TEXT);
            INSERT INTO files VALUES('sample.epub');
            INSERT INTO state VALUES('sample.epub', 31);
            INSERT INTO reading_requests VALUES('x', 'working');
        """)
        with worker['exclusive'](tmp_path/'lock','a'):
            with pytest.raises(BlockingIOError):
                with worker['exclusive'](tmp_path/'lock','a'):
                    pass
            assert worker['snapshot'](tmp_path,backup)==[1,1,1]
        assert backup.stat().st_mode & 0o777 == 0o600
        trial = tmp_path/'trial.sqlite'
        counts,before = worker['snapshot'](tmp_path,trial,compare_rows=True)
        assert counts == [1,1,1]
        # A non-root service is given only this file and its enclosing directory.
        assert not list(tmp_path.glob('trial.sqlite-*'))
        with contextlib.closing(sqlite3.connect(trial)) as candidate:
            candidate.execute('CREATE TABLE reading_bookmarks(work TEXT,id TEXT,position TEXT)')
            candidate.commit()
            assert worker['saved_rows'](candidate) == before
            candidate.execute("UPDATE state SET position=32")
            candidate.commit()
            assert worker['saved_rows'](candidate)['state'] != before['state']
            candidate.execute("INSERT INTO reading_bookmarks VALUES('sample.epub','pin','32')")
            candidate.commit()
            assert worker['saved_rows'](candidate)['reading_bookmarks'] != before['reading_bookmarks']
        with live:
            live.execute('UPDATE state SET position=32')
        with contextlib.closing(sqlite3.connect(backup)) as restored:
            assert restored.execute('SELECT * FROM state').fetchall()==[('sample.epub',31)]
            assert restored.execute('SELECT * FROM reading_requests').fetchall()==[('x','working')]
        assert live.execute('SELECT position FROM state').fetchone()[0]==32
        link = tmp_path/'unexpected-link'
        link.symlink_to(tmp_path/'missing')
        for name in [link, backup, src]:
            with pytest.raises(RuntimeError,match='snapshot path'):
                worker['snapshot'](tmp_path,name)
        assert not (tmp_path/'missing').exists()


def test_reader_deployment_drops_old_inputs(tmp_path):
    opts=worker['flags'](runtime,tmp_path,tmp_path/'ipc','https://movie.test',False)
    raw=''.join(k+'=example\n' for k in ('AUTH_PASSWORD_HASH','FIRECRAWL_API_KEY','BOOKSTACK_TOKEN','LLM_GATEWAY_API_KEY','SMTP_PASSWORD','SEARCH_GATEWAY_API_KEY','UNEXPECTED','SMTP_PORT'))
    assert worker['public_settings'](raw)=='SMTP_PORT=example\n'
    assert '/opt/docker/fairing/.env' not in opts
    for item, field in worker['BINDINGS'].items():
        assert field+'_FILE=/run/'+item in opts
        assert any(v.endswith('dst=/run/'+item+',readonly') for v in opts)
