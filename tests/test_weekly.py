import re
import runpy
from pathlib import Path
from datetime import date, timedelta

import pytest

from reading.ranking import recommend
from reading.weekly import LABS, edition, takeaway


def test_editorial_rotation_keeps_four_familiar_and_one_new():
    monday = date(2026, 12, 14)
    paths = set()
    for n in range(8):
        day = monday + timedelta(weeks=n)
        pick = edition(day.isoformat())
        assert pick == edition((day+timedelta(days=6)).isoformat())
        assert pick['week'] == day.isoformat() and pick['lab'] == LABS[n % 4]
        assert len(pick['films']) == 5
        assert pick['films'][-1]['theme'] == '换个世界'
        for shelf in pick['films']:
            options = shelf['choices']
            assert len(options)==len({opt['path'] for opt in options})==8
            assert all(opt['reason'] and opt['score']>=7 for opt in options)
            assert all(re.fullmatch(r'(tv|movie)/[1-9][0-9]*', opt['path']) for opt in options)
            paths.add(options[0]['path'])
    assert len(paths)==40


def test_science_and_industry_keep_explicit_exclusions():
    def story(n, title, **extra):
        return dict(id=str(n), title=title, source=str(n), day='', kind='article',
                    fmt='text', excerpt='', **extra)
    articles=[story(i, name) for i,name in enumerate(
        ['一家人的命运','艺术家访谈','小说与故事','悬疑推理','历史故事','社会实验'])]
    articles.extend([story(6,'机器人 GPU 跑分'), story(7,'供应链',feedback='没兴趣'),
                     story(8,'创业者',finished=True),story(9,'人工生命',position={'unit':2})])
    for i in range(14):
        ids=recommend(articles,(date(2026,12,14)+timedelta(days=i)).isoformat())
        assert len(ids)==5 and '5' in ids and not set(ids)&set('6789')
    articles[5]['feedback']='太啰嗦'
    assert '5' not in recommend(articles)


def test_tools_are_self_contained():
    for key in LABS:
        page=takeaway(key)
        assert f"mountLab(document.getElementById('lab'), '{key}')" in page
        assert not any(x in page for x in ('src=', 'https://', '/api/', 'fetch(', 'localStorage', 'sessionStorage'))
    with pytest.raises(KeyError):
        takeaway('../book')


def test_acceptance_import_is_inert_and_live_writes_refused(monkeypatch):
    monkeypatch.setenv('FAIRING_OIDC_REDIRECT_URI','https://reading.test/oauth2callback')
    check=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/reading-check.py'))
    assert check['run'].__defaults__==(True,)
    assert not check['isolated']()
    with pytest.raises(RuntimeError,match='isolated reading candidate'):
        check['run'](readonly=False)
    monkeypatch.setenv('FAIRING_OIDC_REDIRECT_URI','http://127.0.0.1:8501/oauth2callback')
    sandbox=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/reading-check.py'))
    monkeypatch.setattr(Path,'read_text',lambda self:'disk /data/fairing ext4 rw 0 0')
    assert not sandbox['isolated']()
    monkeypatch.setattr(Path,'read_text',lambda self:'tmpfs /data/fairing tmpfs rw 0 0')
    assert sandbox['isolated']()
