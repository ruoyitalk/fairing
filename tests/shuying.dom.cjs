// Optional mounted page test. It never connects to a catalogue or model provider.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {JSDOM}=require('jsdom');
const wait=()=>new Promise(resolve=>setImmediate(resolve));
test('the shelf, search and article views keep the shared address and one progress page',async t=>{
  const html=fs.readFileSync(path.join(__dirname,'../reading/web/index.html'),'utf8');
  const base='/cinema/reading';
  const dom=new JSDOM(html,{url:'https://movie.test'+base+'/search',pretendToBeVisual:true});
  const w=dom.window;
  t.after(()=>w.close());
  w.HTMLDialogElement.prototype.close=function(){this.open=false};
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true};
  w.scrollTo=()=>{};
  Object.assign(globalThis,{window:w,document:w.document,history:w.history,location:w.location,
    sessionStorage:w.sessionStorage,matchMedia:()=>({matches:false,addEventListener(){}})});
  const calls=[];
  const id='f'.repeat(32);
  globalThis.fetch=async (url,opts)=>{
    calls.push([url,opts]);
    if(url===base+'/api/v1/library')return Response.json({picks:[id],items:[
      {id,kind:'book',fmt:'epub',title:'远岛',ready:true,author:'方明',favorite:true,cover:true}
    ],sources:[],today:'2026-12-01',market:{}});
    if(url===base+'/api/v1/requests')return Response.json({requests:[]});
    if(url===base+'/api/v1/catalogue')return Response.json({results:[],more:false});
    throw Error('Unexpected route '+url);
  };
  w.sessionStorage.setItem('shuying:book-search','远岛');
  await import('../reading/web/home.js');
  for(let i=0;i<6;i++)await wait();
  assert.equal(w.document.querySelector('#query')?.value,'远岛');
  assert.doesNotMatch(w.document.querySelector('#app').textContent,/书目暂时无法加载/);
  assert.equal(w.sessionStorage.getItem('shuying:book-search'),null);
  assert.equal(w.location.search,'');
  assert.equal(w.document.querySelector('#mast .brand').pathname,'/');
  assert.equal(w.document.querySelectorAll('a[href="/cinema/requests"]').length,1);
  assert.equal(w.document.querySelector('#mast [aria-current=page]').pathname,base+'/');
  assert.ok(w.document.querySelector('#app a[href="/cinema?search=film"]'));
  assert.ok(w.document.querySelector('#open-search[aria-current=page]'));
  for(const route of ['/shelf','/articles','/']){
    w.document.querySelector('.masthead nav a[href="'+base+route+'"]').click();
    await wait();
    assert.equal(w.location.pathname,base+route);
    assert.equal(w.document.querySelector('.masthead nav [aria-current=page]').pathname,base+route);
    assert.ok(w.document.title.endsWith('若呓书影'));
    assert.ok([...w.document.querySelectorAll('#app a')].every(a=>a.pathname.startsWith('/cinema/')));
  }
  assert.ok(calls.every(([url])=>url.startsWith(base+'/api/v1/')));
  assert.ok(calls.every(([,opts])=>opts?.method!=='POST'||opts.headers['X-Reading']==='1'));
  assert.equal(w.document.querySelectorAll('input[type=password]').length,0);
});
