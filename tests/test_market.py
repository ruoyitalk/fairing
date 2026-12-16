"""Public data is synthetic in the suite. The web client never supplies file URLs."""
import csv
from datetime import datetime
import gzip
import io
import threading
from urllib.parse import quote
from zipfile import ZipFile

import pytest

from reading import book_news, catalogue, guide, market, orders, ranking, shelf, sources, store
from reading.library import Archive
from tests.test_orders import queue, populate
from tests.test_reading import instance

SEARCH='/api/v1/catalogue'
LIBRARY='/api/v1/library'


def as_csv(rows):
    out=io.StringIO()
    w=csv.DictWriter(out,fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode('utf-8-sig')


def plan(i,**changes):
    return {'申請書名':f'街坊的故事 {i}','作者':'張三著; 陳七譯','出版機構':'示範出版社',
            '預訂出版日':'2026-12-00','ISBN':str(9780000000000+i),'分級註記':'普遍級',
            '適讀對象':'成人(一般)','建議上架分類':'小說','作品語文':'繁體中文','資料類型':'圖書'} | changes


def plans():
    return market.announcements(as_csv([plan(i) for i in range(105)]))


def chart(i):
    return {'項目':str(i),'館藏編目號碼':str(100000+i),'書名':f'島嶼 {i} = The Island {i}',
            '著者':'葉明 1987-','2025 年借閱量':str(7000-i)}


def test_announcements_group_formats_but_keep_separate_volumes():
    data=market.announcements(as_csv([
        plan(1),plan(2,申請書名='街坊的故事 1',資料類型='數位平台電子書'),
        plan(3,建議上架分類='漫畫書'),plan(4,作者='張三著',申請書名='街坊的故事 1. 第二冊'),
        plan(5,分級註記='限制級'),plan(6,建議上架分類='考試用書'),plan(7,ISBN='junk'),
        plan(8,適讀對象='成人(學術)'),plan(9,預訂出版日='2026-14-00')]))
    assert len(data)==3
    assert data[0]['author']=='张三' and data[0]['issued']=='2026-12'
    assert set(data[0]['forms'].split('、'))=={'纸书','电子书'}
    assert data[1]['kind']=='comic'
    assert all(market.public(x)['notice'] and 'origin' not in market.public(x) for x in data)
    comic=plan(21,申請書名='街坊的故事 1',建議上架分類='漫畫書')
    assert len(market.announcements(as_csv([plan(1),comic])))==2


def test_borrowed_places_and_source_are_factual(queue):
    a,_=queue
    entries=market.borrowed(as_csv([chart(i) for i in reversed(range(1,101))]+[chart(2)|{'項目':'註'}]),'novels','2025')
    market.install('novels','2025',entries)
    page=a.post(SEARCH,json={'view':'novels'}).json()
    first=page['results'][0]
    assert first['title']=='岛屿 1' and first['author']=='叶明'
    assert first['loans']==6999 and first['issued']=='2025' and first['place']==1
    assert first['url']==market.CHAMO+'100001'
    assert page['more'] and len(page['results'])==18
    assert a.post(SEARCH,json={'view':'novels','offset':18}).json()['results'][0]['place']==19
    assert a.get(LIBRARY).json()['market']['novels']['year']=='2025'
    assert a.post(SEARCH,json={'view':'unknown'}).status_code==422


def test_local_search_and_watch_never_imply_an_order(queue,monkeypatch):
    a,_=queue
    market.install('isbn','release-01',plans())
    monkeypatch.setattr(catalogue.requests,'get',lambda *a,**kw:pytest.fail('unexpected external request'))
    before=len(store.catalogue())
    notice=a.post(SEARCH,json={'q':'街坊的故事 1'}).json()['notices'][0]
    assert notice['title']=='街坊的故事 1' and notice['isbn']=='9780000000001'
    assert a.post(SEARCH,json={'q':'9780000000001'}).json()['notices'][0]==notice
    assert a.post(SEARCH,json={'q':'张三','view':'isbn','category':'小说'}).json()['results']
    assert not a.post(SEARCH,json={'q':'张三','view':'isbn','category':'漫画'}).json()['results']
    assert len(store.catalogue())==before
    key=notice['id']
    assert a.post('/api/v1/requests',json={'edition':key}).status_code==404
    assert not a.post(SEARCH,json={'q':notice['title'],'exact':True,'view':'isbn'}).json()['results']
    save='/api/v1/works/'+key+'/state'
    assert a.post(save,json={'want':True}).status_code==200
    assert a.post('/api/v1/requests',json={'work':key}).status_code==409
    assert not orders.active()
    def saved():
        data=a.get(LIBRARY).json()
        assert key not in data['picks']+data['readingOrder']+[r['id'] for r in data['offers']]
        return next(r for r in data['items'] if r['id']==key)
    assert saved()['notice'] and not saved()['ready'] and saved()['want']
    assert not a.get('/api/v1/works/'+key+'/read').is_success
    populate(catalogue.item('pg','771',notice['title'],'另一人','中文',13))
    assert 'available' not in saved()
    found=catalogue.item('pg','772',notice['title'],'張三','中文',14)
    populate(found)
    assert saved()['available']['id']==found['id']
    assert a.post(save,json={'want':False}).status_code==200
    assert not saved()['want'] and 'available' not in saved()
    assert not orders.active()


def test_notice_feedback_and_arrival_respect_archive(queue):
    a,_=queue
    market.install('isbn','v1',plans())
    target=a.post(SEARCH,json={'view':'isbn'}).json()['results'][0]
    key=target['id']
    save='/api/v1/works/'+key+'/state'
    assert a.post(save,json={'want':True,'feedback':'没兴趣'}).status_code==200
    assert target in a.post(SEARCH,json={'view':'isbn'}).json()['results']
    assert a.post(save,json={'feedback':''}).status_code==200
    entry=dict(kind='book',fmt='text',title=target['title'],author=target['author'],body='一篇文章')
    with store.db() as c:
        store.upsert(c,dict(entry,id='a'*32,source='家庭藏书'))
    assert 'readable' not in a.post(SEARCH,json={'view':'isbn'}).json()['results'][0]
    with store.db() as c:
        store.upsert(c,dict(entry,id='b'*32,source='手动导入'))
    assert a.post(SEARCH,json={'view':'isbn'}).json()['results'][0]['readable']=='b'*32
    assert not orders.active()


def test_incomplete_list_preserves_prior_data_and_marks_stale(queue,monkeypatch):
    a,_=queue
    market.install('isbn','previous',plans())
    with catalogue.database() as c:
        c.execute("UPDATE updated SET stamp=12 WHERE origin='isbn'")
    catalogue.check_source('isbn',lambda:market.install('isbn','broken',plans()[:1]))
    current=a.get(LIBRARY).json()['market']['isbn']
    assert current['failed'] and current['updated']==12 and current['total']==105
    with catalogue.database() as c:
        assert c.execute("SELECT version FROM lists WHERE provider='isbn'").fetchone()[0]=='previous'
    catalogue.check_source('isbn',lambda:market.install('isbn','previous',None))
    catalogue.check_source('isbn',lambda:pytest.fail('already checked'))
    assert not market.overview()['isbn']['failed']


def test_daily_check_does_not_drift_past_morning(queue,monkeypatch):
    yesterday=datetime(2026,12,14,22,tzinfo=store.TZ)
    monkeypatch.setattr(store,'today',lambda:'2026-12-15')
    assert not catalogue.checked_today(yesterday.timestamp())
    assert catalogue.checked_today(yesterday.replace(day=15,hour=1).timestamp())


def test_validated_public_sources_only(queue,monkeypatch):
    link='https://www.ncl.edu.tw/OpenDataFile/0000/01234567-1234-1234-1234-123456789abc'
    assert market.latest_csv(f'<a href="{link}">CSV</a><a href="https://example.invalid/x"></a>'.encode())==link
    with pytest.raises(ValueError):
        market.latest_csv(b'<a href="file:///some.csv">CSV</a>')
    assert market.latest_year((market.BORROWED+'2024/CALF.csv '+market.BORROWED+'2025/CALF.csv').encode())=='2025'
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        status_code=302
        headers={'Location':'https://untrusted.example/hidden'}
    monkeypatch.setattr(catalogue,'fetch_index',lambda _:b'{"timestamps":["20261130-2359"]}')
    monkeypatch.setattr(market.requests,'get',lambda *a,**kw:Reply())
    with pytest.raises(ValueError,match='Invalid open-data download'):
        market.report('novels','2025')


def test_additions_validate_ids():
    raw=("<rss><channel><item><title>島嶼 / 余冬著</title><description>余冬</description>"
         "<link>"+market.CHAMO+"222&amp;theme=WEB</link><pubDate>Mon, 14 Dec 2026 19:09:12 GMT</pubDate></item>"
         "<item><title>未知</title><link>https://other.example/2</link></item></channel></rss>")
    rows=market.additions(raw.encode())
    assert len(rows)==1 and rows[0]['title']=='岛屿' and rows[0]['issued']=='2026-12-15'


def test_live_catalogue_not_limited_to_editorial_selection(queue):
    a,rows=queue
    d=catalogue.item('pg','139298','巷口谜团','徐宁','中文',55)
    e=catalogue.item('pg','139299','巷口謎團','徐宁','中文',56)
    populate(d,e)
    data=a.get(LIBRARY).json()
    hits=[x for x in data['offers'] if x['title']=='巷口谜团']
    assert len(hits)==1 and hits[0]['topic']=='反转推理'
    a.post('/api/v1/works/'+hits[0]['id']+'/state',json={'feedback':'没兴趣'})
    assert sum(x['title']=='巷口谜团' for x in a.get(LIBRARY).json()['offers'])==1
    assert a.post(SEARCH,json={'q':'巷口谜团'}).json()['results']
    assert not orders.active()


def test_subjects_and_release_sort(queue):
    a,_=queue
    raw=gzip.compress(as_csv([{'Text#':'71234','Type':'Text','Issued':'2026-12-12','Authors':'Anne',
        'Title':'The Room','Language':'en','Bookshelves':'Category: Novels','Subjects':'Detective and mystery stories; Short stories'}]))
    d=next(catalogue.parse('pg',raw))
    assert d['short'] and d['subject']=='反转推理' and d['issued']=='2026-12-12'
    populate(d)
    with catalogue.database() as c:
        c.execute('INSERT INTO book_hints VALUES(:id,:issued,:subject,:short)',d)
    assert a.post(SEARCH,json={'view':'recent'}).json()['results'][0]['id']==d['id']
    assert a.post(SEARCH,json={'q':'反转推理'}).json()['results'][0]['id']==d['id']


def test_wikisource_contents_only_then_acquire(queue,monkeypatch):
    a,_=queue
    entries=[f'片段{n}' for n in range(6)]
    directory='<title>彷徨</title><div class="mw-parser-output"><ul>'+''.join(
        f'<li><a href="/wiki/{quote(x)}">{x}</a></li>' for x in entries)+(
        '<li><a href="/wiki/Author:someone">伪造</a></li><li><a href="/wiki/全集/目录">目录</a></li></ul></div>')
    monkeypatch.setattr(sources,'COLLECTIONS',{'彷徨':'鲁迅'})
    calls=[]
    def fake(url,hosts):
        calls.append(url)
        assert hosts=={'zh.wikisource.org'}
        if '/wiki/' in url:return directory.encode()
        return ('<div class="mw-parser-output"></div><div class="mw-parser-output">'+
                '<p>有人从村口一路走到集市，手里拿着一张写满字的纸。</p>'*42+'</div>').encode()
    monkeypatch.setattr(sources,'fetch',fake)
    sources.refresh_shorts()
    assert len(calls)==1
    short=a.post(SEARCH,json={'origin':'wiki'}).json()['results']
    assert len(short)==6 and not orders.active()
    save='/api/v1/works/'+short[0]['id']+'/state'
    assert a.post(save,json={'want':True,'favorite':True}).status_code==200
    assert a.post('/api/v1/requests',json={'edition':short[0]['id']}).status_code==202
    orders.process_one(threading.Event())
    done=orders.active()[0]
    assert done['status']=='ready' and len(calls)==2
    response=a.get('/api/v1/works/'+done['work']+'/read').json()
    assert 'publicRevision' in response and '村口' in response['text']
    owned=next(x for x in a.get(LIBRARY).json()['items'] if x['id']==done['work'])
    assert owned['favorite'] and not owned['want']
    assert not any(x['id']==done['work'] for x in a.get(LIBRARY).json()['offers'])
    with catalogue.database() as c:
        assert c.execute("SELECT count(*) FROM editions WHERE origin='wiki'").fetchone()[0]==0
    with store.db() as c:
        assert '"origin": "wiki"' not in c.execute("SELECT selection FROM reading_requests").fetchone()[0]
        c.execute("DELETE FROM reading_requests")
    assert a.post('/api/v1/requests',json={'edition':short[0]['id']}).status_code==202
    orders.process_one(threading.Event())
    assert orders.active()[0]['work']==done['work'] and len(calls)==2


def test_columns_keep_dated_signed_entries_only():
    link='/n1/2026/1124/c001-400.html'
    writer=(f'<a href="{link}">《一条巷子》 <span>林 夕  著</span></a>'
            f'<a href="{link}">《隔壁》<span>新书发布会</span></a>'
            f'<a href="//example.invalid{link}">《无名书》 <span>李明 著</span></a>')
    entries=book_news.column('writer',writer.encode())
    assert [(x['title'],x['author'],x['issued']) for x in entries]==[('一条巷子','林 夕','2026-11-24')]
    assert market.public(entries[0])['url']==book_news.WRITER+link
    listing='<a href="/news/peixunjiangzuo/2026/1124/123.html">本期新书导读｜《街坊》</a>'
    assert book_news.column('scnu',listing.encode())[0]['title']=='街坊'


def test_monthly_booklist_uses_latest_dated_link_and_validates_records():
    html=('<a href="/ab/c1/c42831a42/page.htm">2026年1月中文新书推荐</a>'
          '<a href="/02/0c/c42831a10/page.htm">2026年11月中文新书推荐</a>'
          '<a href="//example.invalid/0f/aa/c42831a20/page.htm">2027年1月中文新书推荐</a>')
    path,month=book_news.monthly_link(html.encode())
    assert path=='/02/0c/c42831a10/page.htm' and month=='2026-11'
    content='''<div class="wp_articlecontent"><p><strong>一条巷子</strong></p><p>林 夕（著）</p>
      <p>【ISBN】978-7-100-00000-0</p><p><strong>不完整的条目</strong></p>
      <p>【ISBN】978-7-100-00000-1</p></div>'''
    rows=book_news.monthly(content.encode(),month)
    assert len(rows)==1 and market.public(rows[0])['isbn']=='9787100000000'
    assert rows[0]['author']=='林 夕'


def test_accessions_are_not_publication_dates(queue,monkeypatch):
    a,_=queue
    index=('''<a href="../../info/1079/567.htm">2026年9月新书<span>[2026-09-01]</span></a>
        <a href="//invalid.example/info/1079/555.htm">2027年1月新书[2027-01-01]</a>''').encode()
    data='<table>'+''.join(f'<tr><td>{i}</td><td>{code}/212</td><td>巷口 {i}</td>'
        f'<td>林桑著</td><td>示例出版社</td><td>一楼</td></tr>'
        for i,code in enumerate(['I247.5','K825','I267','TP18','I207','R1']))+'</table>'
    calls=[]
    def fake(url):
        calls.append(url)
        if url==book_news.BULLETINS['zsit'][1]:return index
        assert url==book_news.ZSIT+'/info/1079/567.htm'
        return data.encode()
    monkeypatch.setattr(catalogue,'fetch_index',fake)
    book_news.update('zsit','')
    book_news.update('zsit','2026-09-01')
    assert len(calls)==3
    result=a.post(SEARCH,json={'view':'mainland'}).json()['results']
    assert len(result)==3
    assert {r['category'] for r in result}=={'小说','散文','人物'}
    assert all(r['issued']=='2026-09-01' and r['notice'] and r['author']=='林桑' for r in result)
    assert all(r['url']==book_news.ZSIT+'/info/1079/567.htm' for r in result)
    assert not orders.active()


def test_edition_rejection_is_reversible_and_searchable(queue):
    client,(book,_)=queue
    path='/api/v1/works/'+book['id']+'/state'
    assert client.post(path,json={'feedback':'没兴趣'}).status_code==200
    assert client.post(SEARCH,json={'kind':'book'}).json()['results'][0]['id']==book['id']
    assert client.post(SEARCH,json={'q':'三国演义'}).json()['results'][0]['id']==book['id']
    assert client.post(path,json={'feedback':''}).status_code==200
    assert client.post(SEARCH,json={'kind':'book'}).json()['results'][0]['id']==book['id']


def test_authorless_or_multiple_arrivals_require_a_choice(queue):
    first=catalogue.item('pg','3201','小巷子','王四','中文',5)
    other=catalogue.item('pg','3202','小巷子','王五','中文',4)
    populate(first,other)
    n=market.public(market.entry('scnu','/foo','小巷子','','书讯','2026-12-10'))
    shelf.match_notices([n],[])
    assert {v['author'] for v in n['options']}=={'王四','王五'}
    assert not n.get('readable') and not orders.active()


def test_pg_original_is_unchanged_and_only_empty_cover_is_discounted():
    title='风雪'
    start='The Project Gutenberg eBook of 風雪\n\nLanguage: Chinese\n\n風雪\n\n'
    text=start+'天 上下著 雪。\n\n'*18+'\n\nTHE FULL PROJECT GUTENBERG™ LICENSE\n\nLegal'
    simple=guide.simplified_edition(title,text)
    assert '天上' in simple and 'GUTENBERG' not in simple and 'Legal' not in simple
    assert text.startswith(start)
    assert guide.simplified_edition('English','This is an English book.')==''
    for front,expected in [('',1),('作者有几句话想和读者说。',0)]:
        raw=io.BytesIO()
        with ZipFile(raw,'w') as z:
            z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
            z.writestr('book.opf','<package><manifest><item id="a" href="a.xhtml"/><item id="b" href="b.xhtml"/>'
                       '</manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
            z.writestr('a.xhtml','<p>'+front+'</p>')
            z.writestr('b.xhtml','<p>清晨的菜市场很热闹。</p>'*90)
        with ZipFile(raw) as z:
            edition=Archive(z)
            assert edition.first_text(1)==expected


def test_daily_refresh_preserves_an_offline_catalogue(queue,monkeypatch):
    _,rows=queue
    calls=[]
    def offline(url):
        calls.append(url)
        raise ValueError('offline')
    monkeypatch.setattr(catalogue,'fetch_index',offline)
    monkeypatch.setattr(sources,'fetch',lambda url,hosts:offline(url))
    catalogue.refresh()
    assert catalogue.overview()['wiki']['failed'] and catalogue.overview()['pg']['failed']
    assert all(x['failed'] for x in market.overview().values())
    assert catalogue.get(rows[0]['id'])['title']==rows[0]['title']
    assert any(catalogue.PG in url for url in calls)
    assert not orders.active()


def test_title_page_and_bad_line_breaks_only_affect_the_reading_copy():
    front='The Project Gutenberg eBook of 風雪\n\nLanguage: Chinese\n\n《甲乙︰風雪》\n\n'
    title='《風雪》自序\n\n'
    raw=front+title*2+('風'*36+'\n\n吹了很久。\n\n')*18+'二\n\n「雨停了！」'
    body=guide.simplified_edition('风雪',raw)
    assert body.startswith('《风雪》自序\n\n'+'风'*36+'吹了很久。')
    assert body.endswith('二\n\n「雨停了！」') and raw.startswith(front+title*2)
    assert guide.simplified_edition('另一部书',raw).startswith('The Project Gutenberg')
    verse=('風'*8+'\n\n'+'雲'*12+'\n\n')*12
    assert guide.simplified_edition('风雪',verse).count('\n\n')==24


def test_manual_wish_is_local_until_an_explicit_order(queue,monkeypatch):
    a,_=queue
    monkeypatch.setattr(catalogue.requests,'get',lambda *a,**kw:pytest.fail('unexpected external request'))
    for _ in range(2):
        key=a.post('/api/v1/want',json={'q':'山那边的镇子','kind':'book'}).json()['id']
    saved=[x for x in a.get(LIBRARY).json()['items'] if x['id']==key]
    assert len(saved)==1 and saved[0]['notice'] and saved[0]['requestable'] and saved[0]['want']
    assert not orders.active() and not saved[0]['ready']
    assert a.post('/api/v1/requests',json={'work':key}).status_code==202
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='waiting'


def test_ambiguous_household_match_cannot_select_an_edition(queue):
    base=dict(kind='book',title='归来',author='方明',fmt='epub',source='手动导入')
    kept=[dict(base,id=str(i)) for i in range(2)]
    notice=market.public(market.entry('writer','/n1/foo','归來','方明','书讯','2026-12-10'))
    shelf.match_notices([notice],kept+[dict(base,id='9',source='家庭藏书')])
    assert {x['id'] for x in notice['options']}=={'0','1'}
    assert 'readable' not in notice and not orders.active()


def test_one_prolific_writer_does_not_dominate_the_front_page():
    def entry(i,author,subject):
        return dict(id=str(i),kind='book',fmt='listing',source='维基文库',author=author,
                    title=f'街坊 {i}',subject=subject,language='中文')
    candidates=[entry(i,'多产作者','群像人生') for i in range(30)]
    candidates.extend(entry(i+30,f'作者{i}',topic) for i,topic in enumerate(
        ['反转推理','人物纪实','历史社会','群像人生','行业现场']))
    def daily(day):
        rows=[x.copy() for x in candidates]
        ranking.recommend([dict(candidates[2],feedback='没兴趣')],f'2026-12-{day:02}',offers=rows)
        assert len(rows)==len(candidates) and next(i for i,x in enumerate(rows) if x['id']=='2')>=5
        return rows
    assert daily(1)==daily(1)
    heads=[daily(i)[0] for i in range(1,15)]
    assert len({x['author'] for x in heads})>=4
    assert len({x['topic'] for x in heads})>=3


def test_upgrading_a_saved_catalogue_is_idempotent(queue):
    a,rows=queue
    saved=a.post('/api/v1/want',json={'q':'过冬','kind':'book'}).json()['id']
    assert a.post('/api/v1/requests',json={'work':saved}).status_code==202
    def library():
        with store.db() as c:
            return {t:list(map(tuple,c.execute('SELECT * FROM '+t+' ORDER BY 1')))
                    for t in ('files','works','state','sources','reading_requests')}
    before=library()
    with catalogue.database() as c:
        # Simulate the old two-table index in the isolated test directory.
        c.execute("DROP VIEW available_editions")
        for name in ('notices','lists','book_hints','short_editions','index_revisions','checks'):
            c.execute('DROP TABLE '+name)
        c.execute("INSERT INTO updated VALUES('pg',123)")
    for _ in range(2):
        orders.setup()
        assert catalogue.get(rows[0]['id'])['title']==rows[0]['title']
        assert a.get(LIBRARY).json()['catalogue']['pg']['updated']==123
        assert library()==before
        with catalogue.database() as c:
            assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'


def test_same_day_upgrade_fills_missing_dates_without_repeating_the_download(queue):
    a,rows=queue
    raw=gzip.compress(as_csv([{'Text#':str(i),'Type':'Text','Issued':'2026-12-12',
        'Authors':'Anne','Title':f'The Room {i}','Language':'en','Subjects':'Detective stories'}
        for i in range(5000)]))
    with catalogue.database() as c:
        c.execute("INSERT OR REPLACE INTO updated VALUES('pg',?)",(int(datetime.now().timestamp()),))
    assert not a.post(SEARCH,json={'view':'recent'}).json()['results']
    calls=[]
    def load():
        calls.append('pg')
        with catalogue.database() as c:
            catalogue.install(c,'pg',raw)
    catalogue.check_source('pg',load)
    assert calls==['pg']
    assert a.post(SEARCH,json={'view':'recent'}).json()['results'][0]['subject']=='反转推理'
    catalogue.check_source('pg',load)
    assert calls==['pg']
    # Even an unchanged publisher file must repair an incomplete local index.
    with catalogue.database() as c:
        c.execute('DELETE FROM book_hints WHERE id=(SELECT min(id) FROM book_hints)')
    catalogue.check_source('pg',load)
    assert calls==['pg','pg']
    with catalogue.database() as c:
        assert c.execute('SELECT count(*) FROM book_hints').fetchone()[0]==5000
    assert catalogue.get(rows[1]['id'])['origin']=='pepper'


def test_more_than_one_bulletin_per_day_and_no_retrieval_when_unchanged(queue,monkeypatch):
    a,_=queue
    host=book_news.FJNU
    path='/tsg/2026/1119/c561a42/page.htm'
    path2=path.replace('a42','a43')
    index=[f'<a href="{path}">图书馆2026年11月新书71册(上)</a>',
           f'<a href="https://example.invalid{path}">图书馆2026年11月新书340册</a>']
    requests=[]
    def fetch(url):
        if url==book_news.BULLETINS['fjnu'][1]:
            return ''.join(index).encode()
        assert url in (host+path,host+path2)
        requests.append(url)
        work='街上' if url==host+path else '巷里'
        codes=('I247.5','I712.4','I253','I267','K827','I207','TP15')
        return ('<table>'+''.join(f'<tr><td>{i}</td><td>{code}/98</td><td>{work} {i}</td>'
                   f'<td>许宁著</td><td>示例出版社</td></tr>' for i,code in enumerate(codes))+'</table>').encode()
    monkeypatch.setattr(catalogue,'fetch_index',fetch)
    def sync():
        with catalogue.database() as c:
            previous=dict(c.execute('SELECT * FROM lists')).get('fjnu','')
        book_news.update('fjnu',previous)
    sync()
    index.append(f'<a href="{path2}">图书馆2026年11月新书67册(下)</a>')
    sync()
    sync()
    assert requests==[host+path,host+path2]
    rows=a.post(SEARCH,json={'view':'mainland','category':'小说'}).json()['results']
    assert len(rows)==4 and {x['url'] for x in rows}==set(requests)
    assert all(x['issued']=='2026-11-19' and x['notice'] for x in rows)
    assert len(market.find(view='mainland',category='纪实'))==2
    assert len(market.find(view='mainland'))==10


def test_author_sections_exclude_translations_and_preserve_older_short_stories(queue,monkeypatch):
    name='Author:夏丏尊'
    def section(group,prefix,n):
        return '<h2 id="'+group+'">'+group+'</h2><ul>'+''.join(
            f'<li><a href="/wiki/{quote(prefix+str(i))}">{prefix}{i}</a></li>' for i in range(n))+'</ul>'
    body=('<title>作者:夏丏尊</title><div class="mw-parser-output">'+section('翻譯','译文',10)+
          section('文','旧文',4)+'</div>').encode()
    rows=sources.short_entries(body,name)
    assert len(rows)==4 and all(r['title'].startswith('旧文') for r in rows)
    monkeypatch.setattr(sources,'COLLECTIONS',{name:'夏丏尊'})
    monkeypatch.setattr(sources,'fetch',lambda url,hosts:body)
    sources.refresh_shorts()
    monkeypatch.setattr(sources,'fetch',lambda url,hosts:b'<html>no contents</html>')
    with pytest.raises(ValueError,match='Incomplete'):
        sources.refresh_shorts()
    assert len(catalogue.find(origin='wiki'))==4


def test_metadata_keeps_the_date_it_first_appeared_locally(queue,monkeypatch):
    monkeypatch.setattr(store,'today',lambda:'2026-11-21')
    rows=plans()
    rows[0]=market.announcements(as_csv([plan(0,申請書名='活著的人')]))[0]
    market.install('isbn','one',rows)
    monkeypatch.setattr(store,'today',lambda:'2026-12-15')
    for item in rows:
        item.update(first_seen=store.today(),issued='2027-01')
    market.install('isbn','two',rows)
    for term in ['活著的人','活着的人']:
        changed=market.find(term)[0]
        assert changed['firstSeen']=='2026-11-21' and changed['issued']=='2027-01'


def test_story_with_the_same_title_does_not_complete_a_book_request(queue,monkeypatch):
    a,_=queue
    story=catalogue.item('wiki','小店','小店','徐宁','中文',19)
    story['id']=sources.wiki_item('小店','小店')['id']
    with catalogue.database() as c:
        c.execute("""INSERT INTO short_editions VALUES(
            :id,:origin,:ref,:title,:author,:language,:kind,:rank,:exact,:alias,:keywords)""",story)
    entries=plans()
    entries[0]=market.entry('isbn','9780000000001','小店','徐宁','散文','2026-11')
    market.install('isbn','one',entries)
    watch=entries[0]['id']
    assert a.post('/api/v1/works/'+watch+'/state',json={'want':True}).is_success
    def check_watch(owned=False):
        item=next(x for x in a.get(LIBRARY).json()['items'] if x['id']==watch)
        assert item['want'] and not item.get('available') and not item.get('readable')
        assert len(item['shorts'])==1
        assert bool(item['shorts'][0].get('readable'))==owned
    check_watch()
    monkeypatch.setattr(sources,'fetch',lambda *a:pytest.fail('must not automatically download a story'))
    key=a.post('/api/v1/requests',json={'title':'小店'}).json()['id']
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='choose'
    page=('<div class="mw-parser-output">'+'<p>车站旁边有个卖报的小店。</p>'*50+'</div>').encode()
    monkeypatch.setattr(sources,'fetch',lambda *a:page)
    assert a.post('/api/v1/requests',json={'edition':story['id'],'resolves':key}).status_code==202
    orders.process_one(threading.Event())
    assert orders.active()[0]['status']=='ready'
    assert a.post('/api/v1/works/'+story['id']+'/state',json={'finished':True}).is_success
    check_watch(True)
    book=catalogue.item('pg','454','小店','徐宁','中文',1)
    populate(book)
    saved=next(x for x in a.get(LIBRARY).json()['items'] if x['id']==watch)
    assert saved['available']['id']==book['id'] and saved['shorts'][0]['readable']


def test_original_cover_is_retained_when_generated_artwork_is_hidden(queue):
    for i,filename in enumerate(('OEBPS/3372_789-cover.png','OEBPS/first-edition-cover.jpg')):
        key=store.uid(filename)
        with ZipFile(store.imports()/(key+'.epub'),'w') as z:
            z.writestr(filename,b'cover')
        row=dict(source='自动获取',fmt='epub',id=key,cover=1)
        assert shelf.has_placeholder(row,'789')==(i==0)
        assert not shelf.has_placeholder(row,'321')
        assert not shelf.has_placeholder(dict(row,source='手动导入'),'789')
        with ZipFile(store.imports()/(key+'.epub')) as z:
            assert z.read(filename)==b'cover'


def test_import_cannot_cancel_another_authors_reminder(queue):
    a,_=queue
    market.install('isbn','watch',plans())
    notice=market.find('街坊的故事 1')[0]
    key=notice['id']
    assert a.post('/api/v1/works/'+key+'/state',json={'want':True}).is_success
    def save(author):
        content=io.BytesIO()
        with ZipFile(content,'w') as z:
            z.writestr('META-INF/container.xml','<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
            z.writestr('book.opf','<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
                       f'<dc:title>{notice["title"]}</dc:title><dc:creator>{author}</dc:creator></metadata>'
                       '<manifest><item id="a" href="a.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>')
            z.writestr('a.xhtml','<p>街坊们一起布置好了晚上的露天电影。</p>'*45)
        uploaded=a.post('/api/v1/import',files={'file':('test.epub',content.getvalue())}).json()
        watch=next(x for x in a.get(LIBRARY).json()['items'] if x['id']==key)
        assert watch['want']
        return uploaded['id'],watch
    _,watch=save('另一人')
    assert 'readable' not in watch and 'available' not in watch
    ident,watch=save(notice['author'])
    assert watch['readable']==ident
    assert not orders.active()


def test_browsing_book_notices_never_reads_the_full_private_library(queue,monkeypatch):
    a,_=queue
    market.install('isbn','browse',plans())
    monkeypatch.setattr(store,'catalogue',lambda:pytest.fail('article excerpts or reading positions loaded'))
    assert a.post(SEARCH,json={'view':'isbn'}).json()['results']
    assert a.post(SEARCH,json={'q':'街坊的故事 1'}).json()['notices']
    assert all(not set(r).intersection({'body','position','excerpt','location'})
               for r in shelf.notice_candidates())
