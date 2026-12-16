"""Run from the existing Homeserver schedule. No mail or external inference."""
import argparse
import json
import sqlite3
from . import store, sources, catalogue

def run():
    parser = argparse.ArgumentParser()
    scope=parser.add_mutually_exclusive_group()
    scope.add_argument('--index-only',action='store_true')
    scope.add_argument('--catalogue-only',action='store_true',
                       help='refresh public metadata without touching household books or reading state')
    args=parser.parse_args()
    if args.catalogue_only:
        from . import market
        catalogue.refresh()
        print(json.dumps({'catalogue':catalogue.overview(),'market':market.overview()},ensure_ascii=False))
        return
    counts=store.index()
    sources.seed()
    if not args.index_only:
        counts['new_articles']=sources.sync()
        from . import illustrations
        try:
            counts['illustrations']=illustrations.refresh()
        except (OSError,sqlite3.Error,ValueError) as exc:
            counts['illustrations']={'skipped':type(exc).__name__}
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
