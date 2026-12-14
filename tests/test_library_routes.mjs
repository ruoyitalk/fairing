import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readerPath,returnPath,slicePage,frontPage} from '../reading/web/routes.js';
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
  assert.equal(returnPath({pathname:'/weekly/films',search:''}),'/weekly/films');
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
test('recommendations keep exclusions and put different sources and authors first',()=>{
  const items=Array.from({length:16},(_,i)=>({id:i,title:'作品'+i,kind:i<9?'book':'article',
    suggestible:true,author:i<2?'A':'A'+i,source:i<11?'B':'B'+i}));
  items[3].dismissed=true;
  items[4].finished=true;
  items[5].position={unit:1};
  items[6].suggestible=false;
  items[15].title=items[9].title;
  const first=frontPage([items[0],items[9]],items);
  assert.deepEqual(first.books.map(x=>x.id),[0,2,7,8]);
  assert.deepEqual(first.articles.map(x=>x.id),[9,11,12,13,14]);
  assert.equal(frontPage([],items,1).books[0].id,1);
  assert.equal(frontPage([],items.slice(0,3)).canRotate,false);
  assert.deepEqual(frontPage([],[]).books,[]);
});
test('the feature and the films are separate page bodies',()=>{
  const issue={week:'2026-12-14'};
  assert.match(weeklyPage(issue,false),/id="week-lab"/);
  assert.doesNotMatch(weeklyPage(issue,false),/id="films"/);
  assert.match(weeklyPage(issue,true),/id="films"/);
  assert.doesNotMatch(weeklyPage(issue,true),/id="week-switch"/);
  for(const side of [true,false])assert.match(weeklyPage(issue,side),/href="\/weekly\/films"/)
});
