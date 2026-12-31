import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readerPath,returnPath,slicePage,frontPage,latestArticles} from '../reading/web/routes.js';
import {weeklyPage} from '../reading/web/week.js';

test('restore links from an actual Location shape after login, reload and back',()=>{
  const first={pathname:'/shelf',hash:'',search:'?filter=书籍'};
  const second={...first,search:'?filter=书籍&page=2&unused=abc'};
  for(const [location,expectedPage] of [[first,null],[second,'2'],[first,null]]){
    const page=new URL(returnPath(location),'https://reading.test');
    assert.equal(page.pathname,'/shelf');
    assert.equal(page.searchParams.get('filter'),'书籍');
    assert.equal(page.searchParams.get('page'),expectedPage);
    assert.equal(page.searchParams.has('unused'),false);
  }
  assert.equal(returnPath({pathname:'/articles',search:'?page=3'}),'/articles?page=3');
  assert.equal(returnPath({pathname:'/search',search:'?q=private'}),'/search');
  assert.equal(returnPath({pathname:'/weekly/films',search:''}),'/');
  for(const [alias,path] of Object.entries({week:'/weekly',home:'/',search:'/search',requests:'/requests',shelf:'/shelf',discover:'/articles'})){
    assert.equal(readerPath('/','#'+alias),path)
  }
  assert.equal(readerPath('//outside.example/'),'/');
  assert.equal(readerPath('/','#__proto__'),'/');
});
test('shelf and article pages do not skip rows after a filter changes',()=>{
  const rows=Array.from({length:35},(_,i)=>i);
  assert.deepEqual(slicePage(rows,1,18).rows.concat(slicePage(rows,2,18).rows),rows);
  assert.equal(slicePage(rows,-1,18).index,1);
  assert.equal(slicePage(rows,'bad',10).index,1);
  assert.equal(slicePage(rows,12,10).index,4);
  assert.equal(slicePage([],2,10).total,1);
  assert.deepEqual(slicePage(rows.slice(0,4),2,10).rows,rows.slice(0,4));
});
test('book recommendations still spread authors while unread news keeps library order',()=>{
  const items=Array.from({length:16},(_,i)=>({id:i,title:'作品'+i,kind:i<9?'book':'article',
    suggestible:true,author:i<2?'A':'A'+i,source:i<11?'B':'B'+i}));
  items[3].dismissed=true;
  items[4].finished=true;
  items[5].position={unit:1};
  items[6].suggestible=false;
  items[15].title=items[9].title;
  const first=frontPage([items[0],items[9]],items);
  assert.deepEqual(first.books.map(x=>x.id),[0,2,7,8]);
  const recent=items.map(x=>({...x,ready:true}));
  assert.deepEqual(latestArticles(recent).map(x=>x.id),[9,10,11]);
  assert.deepEqual(latestArticles([recent[9],recent[15]]).map(x=>x.id),[9]);
  assert.equal(frontPage([],items,1).books[0].id,1);
  assert.equal(frontPage([],items.slice(0,3)).canRotate,false);
  assert.deepEqual(frontPage([],[]).books,[]);
});
test('reading tools stay independent of the film catalogue',()=>{
  assert.match(weeklyPage(),/id="week-lab"/);
  assert.doesNotMatch(weeklyPage(),/film|片单|Seerr/i);
});

import {displayTitle} from '../reading/web/routes.js';
import {passageRange,textParts,englishClue} from '../reading/web/passage.js';

test('narrow rows rotate in threes and keep full titles for details',()=>{
  const title='桥下人家（来自不同城市的五个年轻人在大城市生活的纪实故事）';
  const books=[title,'桥下人家','集市（第二卷）','云上','清晨','木头','车站'].map(title=>({title,kind:'book',suggestible:true}));
  assert.equal(displayTitle(books[0]),'桥下人家');
  assert.equal(books[0].title,title);
  assert.equal(displayTitle({kind:'article',title}),title);
  assert.equal(displayTitle(books[2]),books[2].title);
  assert.deepEqual(frontPage([],books,0,3).books,[books[0],books[2],books[3]]);
  assert.deepEqual(frontPage([],books,1,3).books,books.slice(4))
});

test('selection spans paragraphs and sends character offsets, not UTF-16 offsets',()=>{
  const body='☀️🌤\n\nHello 😊.\nNext line\n\n第二段';
  const parts=textParts(body);
  assert.equal(parts.length,3);
  assert.equal(parts[1].text,'Hello 😊.\nNext line');
  const range=passageRange(body,parts[1].offset,parts[2].offset+2);
  assert.equal(range.piece,'Hello 😊.\nNext line\n\n第二');
  assert.equal(Array.from(body).slice(range.start,range.end).join(''),range.piece);
  assert.equal(passageRange('🌷'.repeat(1600),0,3200).end,1600);
  assert.throws(()=>passageRange('a'.repeat(1601),0,1601),/1600/);
  assert.throws(()=>passageRange(body,0,0))
});

test('English reading starts with a local prompt, never a revealed translation',()=>{
  assert.match(englishClue('Although it rained, we still left the house.'),/让步/);
  assert.match(englishClue('The train stopped because the bridge was closed.'),/原因/);
  assert.match(englishClue('shadows'),/放回原句/);
  assert.equal(englishClue('开门的那一刻，有人走了进来。'),'');
  assert.equal(englishClue('これは日本語です。'),'');
  assert.equal(readerPath('/search','#week'),'/weekly')
});
