"""Per-work pins in the household database, independent of automatic progress."""
import json

from .store import db


def setup():
    # Extend an existing library without running an import or touching its index.
    with db() as c:
        c.execute("SELECT id FROM works LIMIT 0")
        c.execute("""CREATE TABLE IF NOT EXISTS reading_bookmarks(
          work TEXT NOT NULL REFERENCES works(id), id TEXT NOT NULL, position TEXT,
          PRIMARY KEY(work,id))""")
        c.execute("""CREATE TABLE IF NOT EXISTS reading_resume_hidden(
          work TEXT PRIMARY KEY REFERENCES works(id), rev INTEGER NOT NULL)""")


def resume_visibility(key, revision, hidden):
    """Pin visibility to the current position, never write progress or feedback."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("""SELECT rev,position,finished FROM state JOIN works ON works.id=state.work
                         WHERE work=? AND active=1""", (key,)).fetchone()
        if row is None or revision is None:
            raise ValueError()
        if row['rev'] != revision:
            return None
        if row['finished'] or not json.loads(row['position'] or 'null'):
            raise ValueError()
        if hidden:
            c.execute("""INSERT INTO reading_resume_hidden(work,rev) VALUES(?,?)
                      ON CONFLICT(work) DO UPDATE SET rev=excluded.rev""", (key,revision))
        else:
            c.execute("DELETE FROM reading_resume_hidden WHERE work=? AND rev=?", (key,revision))
        return revision


def place(key, change=None):
    """Read one work. Bookmarks and the automatically saved position are independent."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE" if change else "BEGIN")
        row = c.execute("""SELECT fmt,units,length(body) AS bytes,position,rev,finished,touched
                           FROM works w LEFT JOIN state ON work=w.id
                           WHERE w.id=? AND active=1""",(key,)).fetchone()
        if row is None or row['fmt'] not in ('text','epub','pdf','cbz'):
            raise KeyError(key)
        if change:
            ident, pos = change
            if pos is None:
                # Remember a removal so a late repeat of the original add cannot resurrect it.
                c.execute("""INSERT INTO reading_bookmarks VALUES(?,?,NULL)
                             ON CONFLICT(work,id) DO UPDATE SET position=NULL""",(key,ident))
            else:
                fmt = row['fmt']
                formats = {'pdf':('pdf',),'cbz':('comic',),'text':('text',),
                           'epub':('comic',) if row['bytes'] else ('text','epub')}
                if pos['mode'] not in formats[fmt] or (fmt!='pdf' and pos['unit']>=max(1,row['units'])):
                    raise ValueError('Invalid bookmark position')
                c.execute("INSERT OR IGNORE INTO reading_bookmarks VALUES(?,?,?)",
                          (key,ident,json.dumps(pos,ensure_ascii=False)))
        marks = [{'id':r['id'],'position':json.loads(r['position'])} for r in c.execute(
            "SELECT id,position FROM reading_bookmarks WHERE work=? AND position IS NOT NULL",(key,))]
        marks.sort(key=lambda m:(m['position']['unit'],m['position']['offset']))
        hidden=c.execute("SELECT 1 FROM reading_resume_hidden WHERE work=? AND rev=?",
                         (key,row['rev'])).fetchone()
        return {**({'resumeHidden':True} if hidden else {}),'position':json.loads(row['position'] or 'null'),'rev':row['rev'] or 0,
                'finished':bool(row['finished']),'touched':row['touched'] or 0,'bookmarks':marks}
