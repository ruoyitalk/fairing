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
  let catalogue=[],rating={stamp:'version',local:{stars:0,review:''}};
  globalThis.fetch=async (url,opts)=>{
    calls.push([url,opts]);
    if(url==='/cinema/v1/people?scope=books'&&(opts?.method||'GET')==='GET')
      return Response.json({following:[],suggestions:[],language:'mixed'});
    if(url===base+'/api/v1/library')return Response.json({picks:[id],items:[
      {id,kind:'book',fmt:'epub',title:'远岛',ready:true,author:'方明',favorite:true,cover:true}
    ],sources:[],today:'2026-12-01',market:{}});
    if(url===base+'/api/v1/works/'+id+'/rating'){
      if(opts.method==='POST')rating.local=JSON.parse(opts.body);
      return Response.json(rating)
    }
    if(url===base+'/api/v1/requests')return Response.json({requests:[]});
    if(url===base+'/api/v1/catalogue')return Response.json({results:catalogue,more:false});
    throw Error('Unexpected route '+url);
  };
  catalogue=[
    {id:'a'.repeat(32),kind:'book',title:'远岛来信',fmt:'listing',edition:true},
    {id:'e'.repeat(32),kind:'book',title:'远岛旧事',fmt:'listing',edition:true,url:''}
  ];
  w.sessionStorage.setItem('shuying:book-search','远岛');
  assert.ok(w.document.querySelector('script[src="/cinema/shared.js"]'));
  if(process.env.SHUYING_SHARED){
    require(process.env.SHUYING_SHARED);
  }else{
    // The private engine only supplies the mount point. Use the actual shared
    // code for integration; a standalone checkout still exercises library routes.
    w.document.querySelector('#mast').insertAdjacentHTML('beforeend','<a data-view="reading" href="/cinema/reading/"></a><a id="open-search" href="/cinema/reading/search"></a>');
    w.Shuying={response:async(url,options)=>(await fetch(url,options)).json(),
      scopes:()=>({outerHTML:'<a href="/cinema?search=film">影视</a>'}),rating:()=>{}};
  }
  await import('../reading/web/home.js');
  for(let i=0;i<6;i++)await wait();
  assert.equal(w.document.querySelector('#query')?.value,'远岛');
  assert.doesNotMatch(w.document.querySelector('#app').textContent,/书目暂时无法加载/);
  assert.equal(w.sessionStorage.getItem('shuying:book-search'),null);
  assert.equal(w.location.search,'');
  assert.equal(w.document.querySelector('#mast .brand').pathname,'/');
  assert.equal(w.document.querySelectorAll('a[href="/cinema/requests"]').length,1);
  assert.equal(w.document.querySelectorAll('#mast [aria-current=page]').length,1);
  assert.equal(w.document.querySelector('#mast [aria-current=page]').pathname,base+'/search');
  assert.ok(w.document.querySelector('#app a[href="/cinema?search=film"]'));
  assert.ok(w.document.querySelector('#open-search[aria-current=page]'));
  for(let i=0;i<40&&!w.document.querySelector('.book-result');i++){
    await new Promise(r=>setTimeout(r,20))
  }
  assert.equal(w.document.querySelectorAll('.book-result [data-do=order]').length,2);
  assert.equal(w.document.querySelectorAll('.book-result [data-do=read]').length,0);
  const find=async term=>{
    const field=w.document.querySelector('#query');
    field.value=term;
    field.dispatchEvent(new w.Event('input',{bubbles:true}));
    for(let i=0;i<50&&w.document.querySelector('#editions')?.textContent.includes('正在查');i++)
      await new Promise(r=>setTimeout(r,20));
    assert.ok(!w.document.querySelector('#editions').textContent.includes('正在查'));
  };
  const button=op=>w.document.querySelector('[data-do="'+op+'"]');
  catalogue=[{id,kind:'book',title:'远岛',fmt:'listing',edition:true,url:''}];
  await find('方明');
  assert.ok(button('read'));
  assert.equal(button('request-title'),null);
  assert.equal(button('order'),null);
  catalogue=[];
  await find('远岛');
  assert.equal(button('request-title'),null);
  await find('海上 <春风>');
  button('request-title').click();
  assert.ok(w.document.querySelector('#panel').open);
  assert.equal(button('title-book').dataset.id,'海上 <春风>');
  assert.equal(button('title-comic').dataset.id,'海上 <春风>');
  w.document.querySelector('#panel [data-do=close]').click();
  assert.ok(!w.document.querySelector('#panel').open);
  assert.ok(!calls.some(([u,opts])=>u.endsWith('/requests')&&opts?.method==='POST'));
  for(const route of ['/shelf','/articles','/']){
    w.document.querySelector('.masthead nav a[href="'+base+route+'"]').click();
    await wait();
    assert.equal(w.location.pathname,base+route);
    if(route==='/shelf'){
      button('detail').click();await wait();
      const panel=w.document.querySelector('#panel');
      assert.equal(panel.querySelector('.reading-more').open,false);
      assert.equal(panel.querySelector('.reading-choices'),null);
      await wait();await wait();
      assert.ok(panel.querySelector('.book-rating'));
      if(process.env.SHUYING_SHARED){
        const draft=panel.querySelector('textarea');
        draft.value='未提交的草稿';
        panel.querySelector('[aria-label="评 4 星"]').click();
        await wait();await wait();
        assert.equal(rating.local.review,'');assert.equal(draft.value,'未提交的草稿');
        assert.equal(rating.local.stars,4);assert.equal(rating.local.stamp,'version');
        panel.querySelector('.save-rating').click();await wait();await wait();
        assert.equal(rating.local.review,draft.value);
      }
      assert.doesNotMatch(panel.textContent,/豆瓣|同步/);
      panel.querySelector('[data-do=close]').click();
    }
    assert.equal(w.document.querySelectorAll('#mast [aria-current=page]').length,1);
    assert.equal(w.document.querySelector('#mast [aria-current=page]').pathname,base+'/');
    assert.equal(w.document.querySelector('.masthead nav [aria-current=page]').pathname,base+route);
    assert.ok(w.document.title.endsWith('若呓书影'));
    assert.ok([...w.document.querySelectorAll('#app a')].every(a=>a.pathname.startsWith('/cinema/')));
  }
  const sharedPrefs=([url,opts])=>url==='/cinema/v1/people?scope=books'&&(opts?.method||'GET')==='GET';
  if(process.env.SHUYING_SHARED)assert.ok(calls.some(sharedPrefs));
  assert.deepEqual(calls.filter(c=>!c[0].startsWith(base+'/api/v1/')&&!sharedPrefs(c)),[]);
  assert.ok(calls.every(([,opts])=>opts?.method!=='POST'||opts.headers['X-Reading']==='1'));
  assert.equal(w.document.querySelectorAll('input[type=password]').length,0);
});

test('shelf filters remain separate from import and reading tools',t=>{
  const html=fs.readFileSync(path.join(__dirname,'../reading/web/index.html'),'utf8');
  const dom=new JSDOM(html);
  t.after(()=>dom.window.close());
  const menu=dom.window.document.querySelector('#options').content;
  const groups=menu.querySelectorAll('[role=group]');
  assert.equal(groups.length,2);
  assert.equal(groups[0].querySelectorAll('a').length,3);
  assert.equal(groups[0].querySelector('button'),null);
  assert.ok(groups[1].querySelector('button[data-do=import]'));
  assert.ok(groups[1].querySelector('button[data-do=sources]'));
});
