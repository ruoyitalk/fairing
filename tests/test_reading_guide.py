"""Every model call is simulated. Never upload a title, a passage or user state."""
import json
import re
from bs4 import BeautifulSoup

from reading import guide, store, translation
from reading.ranking import local_history, recommend
from tests.test_reading import instance, browser, public_browser, HEADERS


def story(i,title,excerpt='',**fields):
    return dict(id=str(i),kind='article',fmt='text',title=title,excerpt=excerpt,
                source='source '+str(i),day='',**fields)


def test_reject_promotions_and_medicine_without_rejecting_personal_stories():
    rows=[
        story(0,'从新药研发看一家药企如何调整方向','一个时代的开始。'),
        story(1,'手机旗舰版用光重塑人像质感','采访和访谈里，他们用工具拍人物。'),
        story(2,'奖金邀请你参赛，写作大赛启动'),
        story(3,'市场格局之变','药物剂量、适应症和不良反应。'),
        story(4,'模型内核和架构'),
        story(5,'老街的最后一家药店','三代人的故事。她说父亲偶尔会忘记吃药。'),
        story(6,'What a family remembers','A memoir about childhood, medicine, and friendship.'),
        story(7,'一个时代','时代。'),
        story(8,'Anthropic 开始给开发者打分'),
        story(9,'How to find your way through a cancer diagnosis')
    ]
    order=[]
    recommend(rows,reading_order=order)
    assert set(order)=={'5','6','7'}
    assert rows[0]['topic']=='医药资讯' and rows[1]['topic']=='产品推广'
    assert rows[5]['topic']=='群像人生' and rows[7]['topic']!='群像人生'
    assert rows[6]['topic']!='其他'
    assert all(x['ready'] for x in rows)


def test_negative_feedback_changes_related_rank_and_can_be_reversed():
    a=story(1,'小村庄的故事')
    b=story(2,'一家人的命运')
    c=story(3,'失踪案件')
    rows=[a,b,c]
    def order():
        ids=[]
        recommend(rows,'2026-12-14',reading_order=ids)
        return ids
    a['position']={'percent':100}
    before=order()
    assert before.index('2')<before.index('3')
    a['feedback']='没兴趣'
    assert order()==['3','2']
    a['feedback']=''
    assert order()==before
    a['position']={'percent':1}
    assert order()==before
    c['feedback']='喜欢'
    assert order()[0]=='3'
    a['feedback']='没兴趣'
    rows.append(story(4,'小村庄的故事！'))
    assert order()==['3','2','4']


def test_history_uses_latest_explicit_labels_and_never_calls_a_model(monkeypatch,tmp_path):
    monkeypatch.setenv('DATA_DIR',str(tmp_path))
    assert local_history()==()
    dest=tmp_path/'data'/'feedback.jsonl'
    dest.parent.mkdir()
    records=[dict(url='a',title='小城往事',label=1),dict(url='a',title='小城往事',label=-1),
             dict(url='b',title='夏天',label=-1,annotator='assistant')]
    dest.write_text('\n'.join(json.dumps(row) for row in records)+'\n{')
    old=local_history()
    assert len(old)==1 and old[0][2]==-1
    rows=[story(1,'故事一',url='a'),story(2,'故事二',url='b')]
    assert recommend(rows,history=old)==['2','1']
    rows[0]['feedback']='喜欢'
    assert '1' in recommend(rows,history=old)


def test_local_intro_keeps_a_sentence_and_ignores_credits():
    body='文丨测试编辑\n\n扫码关注公众号，第一时间获取所有独家新闻和独家资讯。\n\n小城的最后一家书店关门后，三位店员决定把旧公交车改成流动图书馆。'
    assert guide.extract('小城里的流动图书馆',body)==body.split('\n\n')[-1]
    text='Subscribe to our newsletter for exclusive articles.\n\nThe library moved because the railway station had closed.'
    assert guide.extract('Moving the library',text).startswith('The library moved')
    assert not guide.extract('短标题','短标题')
    body='本文为论坛的文字整理，主持人为特聘教授，几位嘉宾分享了不同观点。\n\n年轻人重新开了一家书店，让街坊有了地方聊天。'
    assert guide.extract('街坊的书店',body).startswith('年轻人')
    body='Although it was raining, the library was full. A group of neighbours had turned the old station into a library.'
    assert guide.extract('Who rebuilt the library?',body).startswith('A group')


def test_asset_paths_bind_all_imports_and_icons_to_one_release(instance,tmp_path):
    from reading.content import asset_base,ASSETS
    client=browser(instance)
    for session,page in [(client,'/search'),(client,'/')]:
        res=session.get(page)
        doc=BeautifulSoup(res.text,'html.parser')
        urls=[x.get('src') or x.get('href') for x in doc.select('head script,head link')]
        # The shared header assets and Douban dialog are stamped with the web revision by the Go gateway.
        shared = {'/cinema/logo.svg','/cinema/mast.css','/cinema/shared.js'}
        assert shared.issubset(urls)
        local = [url for url in urls if url not in shared]
        assert local and all(url.startswith('/cinema/reading'+ASSETS+'/') and
                             session.get(url.removeprefix('/cinema/reading')).status_code==200 for url in local)
        assert 'no-store' in res.headers['cache-control']
        for icon in doc.select('svg'):
            assert icon['width']==icon['height']=='20' and icon['fill']=='none'
    for module in ('home','reader','week','routes','lab','passage'):
        payload=client.get(ASSETS+'/'+module+'.js')
        assert payload.status_code==200
        assert '本周探索' not in payload.text and '今天读什么' not in payload.text
        for name in re.findall(r"from '\./([^']+)'",payload.text):
            assert client.get(ASSETS+'/'+name).status_code==200
    assert client.get('/static/r-0000000000000000/home.js').status_code==404
    (tmp_path/'dep.js').write_text('one')
    previous=asset_base(tmp_path)
    (tmp_path/'dep.js').write_text('two')
    assert previous!=asset_base(tmp_path)


def test_guide_summary_and_hint_require_action_and_verified_public_text(instance,monkeypatch):
    received=[]
    monkeypatch.setattr(translation.translator,'translation_available',lambda:True)
    def model(prompt):
        received.append(prompt)
        return '这是一句模拟的中文结果。'
    monkeypatch.setattr(translation.translator,'_call_gateway',model)
    client=browser(instance)
    url='https://aeon.co/essays/guide-test'
    text='Although it was raining, the library was full.'+'X'*7100+' This is the conclusion.'
    key=store.uid(url)
    with store.db() as c:
        store.upsert(c,dict(id=key,kind='article',fmt='text',source='Aeon',title='Test article',
                            url=url,body=text,excerpt=text[:48]))
    library=client.get('/api/v1/library').json()
    assert next(d for d in library['items'] if d['id']==key)['intro'].startswith('Although')
    route='/api/v1/works/'+key
    digest=client.get(route+'/read').json()['publicRevision']
    summary=route+'/summary'
    valid={'revision':digest}
    assert public_browser().post(summary,json=valid,headers=HEADERS).status_code==404
    assert client.post(summary,json={'revision':'0'*64}).status_code==409
    assert client.post(summary,json=dict(valid,text='arbitrary')).status_code==422
    private=next(i for i in library['items'] if i['fmt']=='epub')
    for_private='/api/v1/works/'+private['id']
    assert client.post(for_private+'/summary',json=valid).status_code==403
    hint=dict(valid,mode='hint',unit=0,start=0,end=8)
    assert client.post(for_private+'/translation',json=hint).status_code==403
    assert client.post(route+'/translation',json=dict(hint,mode='summary')).status_code==422
    assert received==[]
    assert 'hint' in client.post(route+'/translation',json=hint).json()
    assert received[-1]==translation._HINT+'"Although"'
    assert 'translation' in client.post(route+'/translation',json=dict(hint,mode='translate')).json()
    assert received[-1]==translation._PROMPT+'"Although"'
    assert client.post(summary,json=valid).json()['cached'] is False
    selected=json.loads(received[-1].removeprefix(translation._SUMMARY))
    assert selected.startswith('Although') and selected.endswith('conclusion.')
    assert sum(map(len,selected.split('\n[…]\n')))==6000
    assert 'Test article' not in selected and 'https:' not in selected
    assert client.post(summary,json=valid).json()['cached'] is True
    assert client.post(route+'/translation',json=hint).json()['cached'] is True
    assert len(received)==3


def test_topic_and_column_diversity_preserves_article_tail():
    rows=[story(i,'人物访谈 '+str(i)) for i in range(14)]
    for row in rows:
        row['source']='同一专栏'
    rows.append(story(14,'历史故事'))
    ids=[]
    recommend(rows,reading_order=ids)
    assert ids[1]=='14'
    assert len(ids)==len(set(ids))==len(rows)


def test_sentence_spans_preserve_quotes_abbreviations_and_unicode():
    from reading.sentences import layout,batches
    pieces=['“Stop!” she said.', 'Dr. Wu spent $3.14 in the U.S. today.', '🌍 A new day!']
    text=' '.join(pieces)+'\n\n'+'Long passage '*370
    rows=layout(text)
    assert [text[r['start']:r['end']] for r in rows[:3]]==pieces
    assert all(g[-1]['end']-g[0]['start']<=1400 for g in batches(rows))
    assert ''.join(text.split())==''.join(''.join(text[r['start']:r['end']].split()) for r in rows)
    assert not layout('本书是中文书。')


def test_parallel_round_trip_and_context(instance,monkeypatch):
    calls=[]
    answers=iter(['{"0":"漏了"}','{"0":"重复","0":"重复","1":"错位"}',
                  '{"1":"我们回家了。","0":"下雨了。"}','回家。这里 went 是 go 的过去式。'])
    def model(prompt):
        calls.append(prompt)
        return next(answers)
    monkeypatch.setattr(translation.translator,'translation_available',lambda:True)
    monkeypatch.setattr(translation.translator,'_call_gateway',model)
    client=browser(instance)
    url='https://aeon.co/essays/parallel-test'
    text='🌧 It rained. We went home.'
    key=store.uid(url)
    with store.db() as c:
        store.upsert(c,dict(id=key,kind='article',fmt='text',source='Aeon',title='Test article',
                            url=url,body=text,excerpt=text))
    route='/api/v1/works/'+key
    def read():
        return client.get(route+'/read').json()
    chapter=read()
    body=dict(unit=0,start=0,end=len(text),mode='parallel',revision=chapter['publicRevision'])
    def send(**fields):
        return client.post(route+'/translation',json=dict(body,**fields))
    assert len(chapter['sentences'])==2 and not calls
    assert send(end=4).status_code==409 and send(revision='0'*64).status_code==409
    assert send().status_code==502 and send().status_code==502
    assert read()['sentences']==chapter['sentences']
    result=send().json()
    assert result['cached'] is False
    assert [r['zh'] for r in result['lines']]==['下雨了。','我们回家了。']
    assert read()['sentences']==result['lines'] and send().json()['cached']
    assert len(calls)==3
    at=text.index('went')
    assert send(start=at,end=at+4,mode='explain').json()['hint'].startswith('回家')
    assert json.loads(calls[-1].splitlines()[-1])==dict(focus='went',context=text)
