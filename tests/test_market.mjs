import test from 'node:test';
import assert from 'node:assert/strict';
import {viewFor,viewStatus,noticeLine,noticeAction,arrivalList,catalogueArgs} from '../reading/web/market.js';
import {displayToc,readingPercent} from '../reading/web/parallel.js';
import {frontPage,shelfRows} from '../reading/web/routes.js';

const item={id:'n1',notice:true,fmt:'wanted',kind:'book',title:'故里',author:'叶明',issued:'2026-03',category:'小说'};
const query={query:'  故里  ',kind:'',language:'英文',origin:'pg',category:'小说',offset:18};

test('only editions can resolve a pending order even with stale view filters',()=>{
  assert.deepEqual(catalogueArgs({...query,view:'isbn',resolving:'req'}),
    {q:'故里',kind:'',offset:18,exact:true});
  assert.deepEqual(catalogueArgs({...query,view:'isbn'}),
    {q:'故里',view:'isbn',offset:18,category:'小说'});
  assert.equal(catalogueArgs({...query,view:'recent'}).origin,'pg');
  assert.equal(viewFor('novels'),'popular');
  assert.equal(viewFor('hk'),'news')
});

test('notice action, shelf and home reflect the real availability',()=>{
  const saved={...item,want:true};
  assert.equal(noticeAction(item,null,[]).op,'watch');
  assert.equal(noticeAction(item,saved,[]).text,'取消提醒');
  assert.deepEqual(shelfRows([saved]).get('想读'),[saved]);
  assert.deepEqual(shelfRows([saved]).get('未读'),[]);
  assert.deepEqual(frontPage([],[],0,4,[saved]).books,[]);
  assert.deepEqual(arrivalList([saved],[]),[]);
  saved.shorts=[{id:'short',readable:true}];
  assert.deepEqual(arrivalList([saved],[]),[]);
  assert.equal(noticeAction(item,saved,[]).text,'取消提醒');
  saved.available={id:'e1'};
  assert.equal(noticeAction(item,saved,[]).op,'version');
  assert.deepEqual(arrivalList([saved],[]),[saved]);
  const order={id:'e1',status:'working'};
  assert.deepEqual(arrivalList([saved],[order]),[]);
  assert.equal(noticeAction(item,saved,[order]).op,'requests');
  assert.equal(noticeAction(item,saved,[{...order,status:'ready',work:'w1'}]).id,'w1');
  saved.readable='w1';
  assert.equal(noticeAction(item,saved,[]).op,'read');
  assert.deepEqual(arrivalList([saved,{id:'w1',position:{percent:0}}],[]),[]);
  assert.equal(arrivalList([saved,{...saved,id:'second'}],[]).length,1);
  saved.feedback='没兴趣';
  assert.deepEqual(arrivalList([saved],[]),[saved])
});

test('borrowing figures, announcement date and accession date cannot be confused',()=>{
  assert.match(noticeLine(item),/预计 2026 年 03 月/);
  assert.match(noticeLine({...item,place:3,loans:8123,issued:'2025'}),/2025 年 · 小说第 3 名 · 8,123 次借阅/);
  assert.match(noticeLine({...item,provider:'hk',issued:'2026-11-10'}),/新增馆藏/)
});

test('a failed source cannot hide the rest of the mainland list',()=>{
  const sources={writer:{total:10},scnu:{total:0,failed:true},fudan:{total:9},zsit:{total:18}};
  assert.deepEqual(viewStatus(sources,'mainland'),{total:37,failed:true});
  assert.match(noticeLine({...item,provider:'zsit'}),/图书馆新增/);
  assert.equal(viewFor('mainland'),'news')
  assert.equal(catalogueArgs({...query,view:'mainland',category:'纪实'}).category,'纪实');
  assert.match(noticeLine({...item,provider:'fjnu',issued:'2026-11-19'}),/协和学院图书馆新增/);
});

test('an empty cover does not count as a chapter read',()=>{
  assert.equal(readingPercent(0,0,8,1),0);
  assert.equal(readingPercent(1,0,8,1),0);
  assert.equal(readingPercent(4,.5,8,1),50);
  assert.equal(readingPercent(7,1,8,1),100);
  assert.equal(readingPercent(1,0,8),12.5);
  assert.equal(readingPercent(0,.4,1,0),40)
});

test('a sentence mislabelled as a chapter is hidden only in the display copy',()=>{
  const long='这本书前面的话说得很长，排版的时候把其中一句错当成了标题。';
  const toc=['第 1 节',long,'第 3 节','第四回 江上相逢','THE FULL PROJECT GUTENBERG™ LICENSE'];
  assert.deepEqual(displayToc(toc,1,'旧事'),['封面','旧事','第 2 节','第四回 江上相逢','第 4 节']);
  assert.equal(toc[1],long)
});

test('narrow and wide home shelves mix ready and obtainable works without old or skipped items',()=>{
  const work=i=>({id:'w'+i,kind:'book',title:'小城 '+i,author:'作家 '+i});
  const local=[1,2,3].map(i=>({...work(i),ready:true,suggestible:true}));
  const off=[4,5,6,7,8].map(i=>({...work(i),edition:true}));
  const avoid=[{...local[0],id:'l',archive:'旧资料'},{...local[1],id:'m',dismissed:true}];
  for(const size of [3,4])for(const day of ['2026-12-15','2026-12-16','2026-12-17']){
    const screen=round=>frontPage(avoid,local,round,size,off,day).books;
    const first=screen(0);
    assert.deepEqual(first,screen(0));
    assert.equal(first.length,size);
    assert.equal(new Set(first.map(x=>x.author)).size,size);
    assert(first.some(x=>x.ready)&&first.some(x=>x.edition));
    assert(first.every(x=>!x.archive&&!x.dismissed));
    assert(!screen(1).some(x=>first.includes(x)))
  }
});

test('the same author cannot crowd out the last unread local title',()=>{
  const ready={...item,notice:false,ready:true,suggestible:true};
  const offers=['叶明','作者乙','作者丙','作者丁'].map((author,i)=>(
    {id:'next'+i,title:'巷子 '+i,author,kind:'book',edition:true}));
  for(const day of ['2026-12-15','2026-12-16','2026-12-17']){
    const front=frontPage([], [ready],0,3,offers,day).books;
    assert(front.includes(ready));
    assert.equal(new Set(front.map(x=>x.author)).size,3);
    assert.equal(offers[0].author,'叶明')
  }
});
