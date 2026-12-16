// Exercise the mounted reading UI without any live book, account or network.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {JSDOM}=require('jsdom');
const pause=()=>new Promise(r=>setTimeout(r,10));
async function until(probe){
  for(let n=0;n<100;n++){if(probe())return;await pause()}
  assert.ok(probe(),'reader did not settle')
}
const base='/cinema/reading', id='a'.repeat(32), work='/works/'+id;
function environment(t){
  const dom=new JSDOM(fs.readFileSync(path.join(__dirname,'../reading/web/index.html'),'utf8'),
    {url:'https://movie.test'+base+'/shelf?filter=在读',pretendToBeVisual:true});
  t.after(()=>dom.window.close());
  const w=dom.window;
  w.HTMLDialogElement.prototype.close=function(){this.open=false};
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true};
  w.scrollTo=()=>{};
  Object.assign(globalThis,{window:w,document:w.document,history:w.history,location:w.location,
    sessionStorage:w.sessionStorage,localStorage:w.localStorage,Option:w.Option,AbortController:w.AbortController,
    matchMedia:()=>({matches:false,addEventListener(){}})});
  return s=>document.querySelector(s)
}
const chapters=['出门','等车','回来'];
const read=i=>({text:'故事从巷尾开始。今天小街上很热闹，摊主在新开的店里忙了半天。'+i,toc:chapters,firstText:0});
const position={mode:'text',unit:1,offset:0.2,percent:40,cfi:''};
const book={id,title:'小街',fmt:'epub',units:3,position,ready:true,kind:'book',author:'张三',rev:5};
test('one book opens directly at the fresh position, pins and returns, Back preserves the shelf filter',async t=>{
  const $=environment(t), calls=[];
  let marks=[],libraryCalls=0,revision=7,moved;
  globalThis.fetch=async (url,opts)=>{
    const route=url.slice((base+'/api/v1').length);
    calls.push(route);
    if(route==='/library'){
      libraryCalls++;
      return Response.json({picks:[],items:[{...book,position:{...position,unit:0}}],
        offers:[{kind:'book',title:'只有书目',edition:true,id:'b'.repeat(32),fmt:'listing'}],today:'2026-12-16',sources:[]})
    }
    if(route==='/requests')return Response.json({requests:[]});
    if(route===work+'/place')return Response.json({bookmarks:marks,position,rev:revision,finished:false});
    if(route.startsWith(work+'/read?unit='))return Response.json(read(route.at(-1)));
    assert.equal(opts.headers['X-Reading'],'1');
    const body=JSON.parse(opts.body);
    if(route===work+'/bookmarks'){
      assert.match(body.id,/^[a-f0-9]{32}$/);
      if(body.action==='add')marks.push({id:body.id,position:body.position});
      else marks=marks.filter(mark=>mark.id!==body.id);
      return Response.json({bookmarks:marks,position,rev:revision})
    }
    if(route===work+'/state'){
      assert.equal(body.rev,revision);
      moved=body.position;
      return Response.json({rev:++revision})
    }
    throw Error('Unexpected route')
  };
  await import('../reading/web/home.js?direct');
  await until(()=>$('.book-open'));
  assert.doesNotMatch($('#app').textContent,/只有书目/);
  assert.equal($('.book-open').dataset.do,'read');
  $('.book-open').click();
  await until(()=>$('#prose h2'));
  assert.equal(libraryCalls,1);
  assert.equal($('#prose h2').textContent,'等车');
  assert.equal($('#percent').textContent,'40%');
  assert.ok(calls.includes(work+'/place'));
  assert.equal($('#pin').getAttribute('aria-pressed'),'false');
  $('#pin').click();
  await until(()=>$('#pin').title==='移除书签');
  assert.equal(marks[0].position.offset,0.2);
  assert.equal(revision,7);
  $('#toc').value='2';$('#toc').onchange();
  await until(()=>$('#prose h2')?.textContent==='回来');
  assert.equal($('#return-place').hidden,false);
  $('#return-place').click();
  await until(()=>$('#prose h2')?.textContent==='等车');
  assert.equal($('#percent').textContent,'40%');
  assert.equal($('#return-place').hidden,true);
  $('#next').click();
  await until(()=>$('#prose h2')?.textContent==='回来');
  $('#toc').value='pin-'+marks[0].id;$('#toc').onchange();
  await until(()=>$('#pin').title==='移除书签');
  $('#pin').click();await until(()=>$('#pin').title==='添加书签');
  assert.deepEqual(marks,[]);
  $('#prose p').click();
  assert.ok($('#reader').classList.contains('focus'));
  document.dispatchEvent(new window.KeyboardEvent('keydown',{key:'Escape'}));
  assert.equal($('#reader').classList.contains('focus'),false);
  assert.equal($('#reader').hidden,false);
  history.back();
  await until(()=>$('#reader').hidden&&libraryCalls===2);
  assert.equal(location.pathname,base+'/shelf');
  assert.equal(new URLSearchParams(location.search).get('filter'),'在读');
  assert.equal(moved.unit,1);
  assert.equal(moved.offset,0.2);
  assert.ok(!calls.some(p=>/translation|summary|acquire|catalogue/.test(p)));
});
test('an empty shelf offers a way into reading without counting articles, offers or archived material as owned books',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/shelf');
  const items=[
    {...book,id:'c'.repeat(32),archive:'旧资料'},
    {...book,id:'d'.repeat(32),archive:'验收样例'},
    {...book,id:'e'.repeat(32),dismissed:true},
    {...book,id:'f'.repeat(32),kind:'article',title:'海上的信',source:'报纸',fmt:'text'}
  ];
  globalThis.fetch=async url=>{
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/library'))return Response.json({picks:[],items,
      offers:[{id:'b'.repeat(32),title:'可下载样书',kind:'book',fmt:'listing',edition:true}],today:'2026-12-16',sources:[]});
    throw Error('Unexpected request')
  };
  await import('../reading/web/home.js?empty');
  await until(()=>$('.empty-shelf'));
  assert.equal($('.start-shelf').pathname,base+'/search');
  assert.equal($('.book-open'),null);
  assert.doesNotMatch($('#app').textContent,/可下载样书|海上的信|小街/);
  const links=[...document.querySelectorAll('.shelf-link')];
  assert.deepEqual(links.map(a=>a.innerText||a.textContent).map(s=>s.split(' 项')[0]),['在读1','旧资料1','不感兴趣1']);
  links[1].click();
  await until(()=>$('.book-open'));
  assert.equal(document.querySelectorAll('.book-open').length,1);
  assert.equal($('.book-open').dataset.id,'c'.repeat(32))
});
test('previews never modify progress, bookmarks or the original chapter',async t=>{
  const $=environment(t);
  const {openReader}=await import('../reading/web/reader.js');
  const calls=[];
  await openReader({...book,preview:0},true,async route=>{calls.push(route);return read(0)},assert.fail,()=>{});
  assert.equal($('#pin').hidden,true);
  assert.equal($('#percent').textContent,'试读');
  $('#pin').click();
  $('#next').click();await until(()=>$('#prose h2')?.textContent==='等车');
  $('#exit').click();
  await until(()=>$('#reader').hidden);
  assert.deepEqual(calls,[work+'/read?unit=0',work+'/read?unit=1'])
});
