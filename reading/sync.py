"""Run from the existing Homeserver schedule. No mail or external inference."""
import argparse
import json
import sqlite3
from . import store, sources, catalogue

def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--index-only',action='store_true')
    args=parser.parse_args()
    counts=store.index()
    sources.seed()
    if not args.index_only:
        counts['new_articles']=sources.sync()
        catalogue.refresh()
        counts['public_catalogue']=catalogue.stats()
    with store.db() as c:
        counts['articles']=c.execute("SELECT count(*) FROM works WHERE kind='article'").fetchone()[0]
        counts['integrity']=c.execute("PRAGMA quick_check").fetchone()[0]
        backup=store.root()/'snapshots'
        backup.mkdir(exist_ok=True)
        path=backup/(store.today()+'.sqlite')
        with sqlite3.connect(path) as dest:
            c.backup(dest)
        dest.close()
        for old in sorted(backup.glob('????-??-??.sqlite'))[:-7]:
            old.unlink()
    print(json.dumps(counts))

if __name__ == '__main__':
    run()
