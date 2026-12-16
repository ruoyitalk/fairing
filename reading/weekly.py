"""Local editorial picks. No play history, remote profiles or requests on page load."""
from datetime import date, timedelta
from pathlib import Path


LABS = ('time', 'life', 'vote', 'road')


def edition(day):
    d = date.fromisoformat(day)
    monday = d - timedelta(days=d.weekday())
    week = (monday - date(2026, 12, 14)).days // 7
    return {'week': monday.isoformat(), 'lab': LABS[week % len(LABS)]}


def takeaway(key):
    """Assemble only the public demonstration code. Never serialize a reader or DOM."""
    if key not in LABS:
        raise KeyError(key)
    web = Path(__file__).parent / 'web'
    style = (web / 'lab.css').read_text(encoding='utf-8')
    script = (web / 'lab.js').read_text(encoding='utf-8')
    return f'''<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>试一试 · 离线小实验</title><style>{style}</style>
<body class="lab-offline"><main id="lab"></main>
<script type="module">{script}
mountLab(document.getElementById('lab'), '{key}');</script></body></html>'''
