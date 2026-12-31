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
  if(process.env.SHUYING_SHARED){
    delete require.cache[require.resolve(process.env.SHUYING_SHARED)];
    require(process.env.SHUYING_SHARED);
  }else{
    // Standalone reader tests have no gateway. Stub only its document boundary.
    w.document.querySelector('#mast').insertAdjacentHTML('beforeend','<a data-view="reading" href="/cinema/reading/"></a><a id="open-search" href="/cinema/reading/search"></a>');
    w.Shuying={response:async(url,options)=>(await fetch(url,options)).json(),
      notice(box,msg,undo){
        box.hidden=false;box.textContent=msg;
        if(undo){const b=w.document.createElement('button');b.onclick=undo;box.append(b)}
      }};
  }
  return s=>document.querySelector(s)
}
const chapters=['出门','等车','回来'];
const read=i=>({text:'故事从巷尾开始。今天小街上很热闹，摊主在新开的店里忙了半天。'+i,toc:chapters,firstText:0});
const position={mode:'text',unit:1,offset:0.2,percent:40,cfi:''};
const book={id,title:'小街',fmt:'epub',units:3,position,ready:true,kind:'book',author:'张三',rev:5};
test('article summary labels follow the action and disclose excerpt scope',async t=>{
  environment(t);
  const {articleGuide}=await import('../reading/web/passage.js');
  let calls=0;
  const api=async()=>{
    if(++calls===1)throw Error('暂不可用');
    return {summary:'文章提要'}
  };
  const signal=new AbortController().signal;
  const guide=articleGuide({}, {text:'文'.repeat(6001),publicRevision:'r'},api,work,signal);
  const button=guide.querySelector('button');
  assert.equal(button.textContent,'AI 总结');
  assert.equal(calls,0);
  await button.onclick();
  assert.equal(button.textContent,'重试 AI 总结');
  assert.equal(button.disabled,false);
  await button.onclick();
  assert.equal(guide.querySelector('small').textContent,'AI 根据三段节选整理');
  assert.equal(button.hidden,true);
  const short=articleGuide({}, {text:'全文',publicRevision:'r'},api,work,signal);
  await short.querySelector('button').onclick();
  assert.equal(short.querySelector('small').textContent,'AI 根据正文整理');
  const local=articleGuide({intro:'本机摘句'}, {text:'私人文章'},api,work,signal);
  assert.equal(local.querySelector('button').hidden,true)
});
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
    {...book,id:'c'.repeat(32),archive:'旧资料',position:null},
    {...book,id:'d'.repeat(32),archive:'验收样例'},
    {...book,id:'e'.repeat(32),finished:true,feedback:'没兴趣'},
    {...book,id:'f'.repeat(32),kind:'article',title:'海上的信',source:'报纸',fmt:'text',position:null}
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
  const links=[...document.querySelectorAll('.shelf-tools a')];
  assert.deepEqual(links.map(a=>a.textContent),['在读','未读','读完记录']);
  assert.equal($('.shelf-tools select'),null);
  links[2].click();
  await until(()=>$('.book-open'));
  assert.equal(document.querySelectorAll('.book-open').length,1);
  assert.equal($('.book-open').dataset.id,'e'.repeat(32))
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

test('full article keeps local images in position, then finish, undo and reread are explicit',async t=>{
  const $=environment(t);
  let rev=4,finished=false,place={...position,unit:0,percent:100,offset:1};
  const calls=[];
  const article={...book,kind:'article',title:'一条河',source:'报纸',fmt:'text',units:1,feedback:'没兴趣',added:1,day:'2026-12-16'};
  const paragraph='绕过那棵树 🌿，前面就是老桥了。';
  const body=paragraph+'\n\n河对岸的渔船靠岸。';
  globalThis.fetch=async(url,opts={})=>{
    const route=url.slice((base+'/api/v1').length);
    calls.push(route);
    if(route==='/requests')return Response.json({requests:[]});
    if(route==='/library')return Response.json({items:[{...article,position:place,rev,finished}],offers:[],picks:[],sources:[]});
    if(route===work+'/place')return Response.json({rev,finished,position:place,bookmarks:[]});
    if(route.startsWith(work+'/read?'))return Response.json({text:body,toc:['正文'],figures:[
      {id:'b'.repeat(32),at:Array.from(paragraph).length+2,caption:'<桥边>',alt:'一艘船',width:720,height:360},
      {id:'/absolute?url=https://elsewhere.invalid',at:7}
    ]});
    if(route===work+'/state'){
      const data=JSON.parse(opts.body);
      assert.equal(data.rev,rev);
      if(data.position)place=data.position;
      if(data.action==='finish')finished=true;
      if(data.action==='undo')finished=false;
      if(data.action==='restart'){finished=false;place=null}
      return Response.json({rev:++rev})
    }
    throw Error('unexpected '+route)
  };
  await import('../reading/web/home.js?article');
  await until(()=>$('.headline'));
  $('.headline').click();
  await until(()=>$('.story-image img'));
  assert.equal($('#prose h2').textContent,article.title);
  assert.equal($('#reader strong').textContent,article.source);
  assert.equal(document.querySelectorAll('figure').length,1);
  const figure=$('.story-image');
  assert.equal(figure.previousElementSibling.textContent,paragraph);
  assert.equal(figure.nextElementSibling.textContent,'河对岸的渔船靠岸。');
  assert.equal(Number(figure.nextElementSibling.dataset.start),paragraph.length+2);
  assert.equal(figure.querySelector('figcaption').textContent,'<桥边>');
  assert.equal(figure.querySelector('img').getAttribute('src'),base+'/api/v1'+work+'/image?figure='+'b'.repeat(32));
  assert.equal(finished,false);
  $('.finish-book').click();
  await until(()=>$('#reader').hidden&&$('#toast button'));
  assert.equal(finished,true);
  assert.equal($('.headline'),null);
  $('#toast button').click();
  await until(()=>!finished&&$('.headline'));
  assert.equal(place.percent,100);
  $('.headline').click();
  await until(()=>$('.finish-book'));
  $('.finish-book').click();
  await until(()=>$('#reader').hidden&&finished);
  $('.past').click();
  await until(()=>$('.headline'));
  $('.headline').click();
  await until(()=>$('#panel').open);
  assert.equal(finished,true);
  const last=rev;
  $('#panel [data-do=review]').click();
  await until(()=>$('.story-image'));
  assert.equal($('.finish-book'),null);
  $('#exit').click();
  await until(()=>$('#reader').hidden&&$('.headline'));
  assert.equal(finished,true);
  assert.equal(rev,last);
  $('.headline').click();
  await until(()=>$('#panel').open);
  $('#panel [data-do=read]').click();
  await until(()=>$('.story-image')&&!finished);
  $('#exit').click();
  await until(()=>$('#reader').hidden);
  assert.equal(place?.percent,0);
  assert(!calls.some(p=>/translation|summary|acquire/.test(p)));
});

test('continue has a distinct remove button, undo keeps the same place',async t=>{
  const $=environment(t);
  history.replaceState({},'',base+'/');
  let hidden=false;
  const writes=[];
  globalThis.fetch=async(url,opts)=>{
    const route=url.slice((base+'/api/v1').length);
    if(route==='/library')return Response.json({picks:[],items:[{...book,resumeHidden:hidden},
      {...book,id:'b'.repeat(32),position:{...position,percent:100}}],today:'2026-12-12',sources:[]});
    if(route==='/requests')return Response.json({requests:[]});
    if(route===work+'/state'){
      const data=JSON.parse(opts.body);
      writes.push(data);
      hidden=data.action==='hideResume';
      return Response.json({rev:5})
    }
    throw Error('unexpected read or write')
  };
  await import('../reading/web/home.js?continue-hide');
  await until(()=>$('.resume-tile .dots'));
  $('.resume-tile .dots').click();
  assert.equal(document.querySelectorAll('.resume-tile').length,1);
  assert.equal($('.remove-resume').parentElement.tagName,'DIV');
  $('.remove-resume').click();
  await until(()=>!$('.continue') && $('#toast button'));
  $('#toast button').click();
  await until(()=>$('.continue'));
  assert.deepEqual(writes,[{action:'hideResume',rev:5},{action:'showResume',rev:5}])
});

test('reading front uses a local opening once, falls back without artwork and keeps offers separate',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  const figure={id:'f'.repeat(32),width:830,height:520,at:0};
  const phrase='女儿回来以后，父亲第一次把船票交到了她手里。';
  const current={...book,title:'一本名字很长、没有封面的书，靠正文也能继续读下去',position,recall:phrase};
  const article={...book,id:'b'.repeat(32),position:null,suggestible:true,fmt:'text',kind:'article',
    title:'一条河',passage:phrase,frontFigure:figure};
  let hide=false;
  globalThis.fetch=async(url,opts)=>{
    const route=url.slice((base+'/api/v1').length);
    if(route==='/library')return Response.json({items:[{...current,resumeHidden:hide},article],picks:[article.id],
      readingOrder:[article.id],offers:[{id:'c'.repeat(32),title:'海边',kind:'book',fmt:'listing',edition:true,
        intro:'这是只有版本信息的书目。'}],sources:[]});
    if(route==='/requests')return Response.json({requests:[]});
    assert.equal(route,work+'/state');
    assert.equal(JSON.parse(opts.body).action,'hideResume');
    hide=true;return Response.json({rev:book.rev})
  };
  await import('../reading/web/home.js?opening');
  await until(()=>$('.open-feature'));
  assert.equal($('.open-feature img'),null);
  assert.equal($('.open-feature strong').textContent,current.title);
  assert.equal($('.fragment').textContent,'…'+phrase);
  assert.equal($('.suggestion-open').dataset.do,'detail');
  assert.match($('.suggestion-open').textContent,/可获取/);
  assert.doesNotMatch($('.front').textContent,/可下载|查看版本/);
  assert.equal($('.reading-progress progress').value,40);
  $('.resume-tile .dots').click();
  $('.remove-resume').click();
  await until(()=>$('.open-feature .panorama'));
  assert.equal($('.panorama').getAttribute('src'),base+'/api/v1/works/'+article.id+'/image?figure='+figure.id);
  assert.equal($('.fragment').textContent,phrase);
  assert.equal($('.front').textContent.split(phrase).length,2);
  $('.panorama').dispatchEvent(new window.Event('error'));
  assert.equal($('.panorama').hidden,true);
  assert.equal($('.open-feature').dataset.do,'read');
  assert.match($('[data-section-id=stories] a').textContent,/^全部文章/)
});
test('reader follows system until the user explicitly picks paper and does not alter position',async t=>{
  const $=environment(t);
  let update;
  const query={matches:true,addEventListener(name,fn){update=fn}};
  globalThis.matchMedia=()=>query;
  const {openReader}=await import('../reading/web/reader.js?system');
  const api=async route=>{
    assert.match(route,/\/read\?unit=/);
    return read(1)
  };
  await openReader(book,true,api,assert.fail,()=>{});
  assert($('#reader').classList.contains('night'));
  query.matches=false;update();
  assert(!$('#reader').classList.contains('night'));
  $('#night').click();update();
  assert($('#reader').classList.contains('night'));
  $('[data-paper=auto]').click();
  assert(!$('#reader').classList.contains('night'));
  $('#typeface').click();
  assert($('#reader').classList.contains('sans'));
  assert.equal($('#prose').querySelector('p').textContent,read(1).text);
  $('#exit').click()
});

test('English sentences keep scalar IDs, figures, consent, cached modes and contextual help',async t=>{
  const $=environment(t),calls=[];
  const {prose,illustrate}=await import('../reading/web/parallel.js');
  const sc=document.createElement('div'),content=document.createElement('article');
  content.id='prose';document.body.append(sc);sc.append(content);
  const data={toc:['Story'],text:'🌍 It rained. We left.',publicRevision:'a'.repeat(64),
    sentences:[{start:0,end:12,batch:0},{start:13,end:21,batch:0}],
    figures:[{id,at:13,width:10,height:10}]};
  const lines=data.sentences.map((r,i)=>({...r,zh:['下雨了。','我们离开了。'][i]}));
  const api=async(path,args)=>{calls.push(args);return {lines,hint:'主干是 We left。'}};
  window.confirm=()=>false;
  const setup=()=>{prose(content,sc,data,0,api,work,new AbortController().signal);illustrate(content,data,work)};
  setup();
  const choose=view=>content.querySelector('button[data-view="'+view+'"]').click();
  choose('both');assert.equal(calls.length,0);
  window.confirm=()=>true;choose('both');
  await until(()=>$('.line-zh')?.textContent);
  assert.equal(calls[0].end,21);assert.equal(calls[0].mode,'parallel');
  assert.equal($('.line-zh').textContent,'下雨了。');
  const en=$('p[data-start="14"]');
  assert.equal(en.textContent,'We left.');en.click();
  await until(()=>$('.sentence-note')?.textContent.includes('主干'));
  assert.equal(calls[1].mode,'explain');assert.equal(calls[1].start,13);
  choose('zh');assert.ok(en.hidden);assert.equal($('figure').nextSibling,en.parentNode);
  choose('en');assert.equal($('.line-zh').hidden,true);
  choose('both');content.replaceChildren();data.sentences=lines;setup();
  assert.equal(content.dataset.view,'both');assert.equal(calls.length,2)
});

test('visible batch and an intervening explanation precede earlier text without losing the anchor',async t=>{
  const $=environment(t),calls=[];
  const {sentences}=await import('../reading/web/sentences.js');
  const sc=document.createElement('div'),content=document.createElement('article');
  document.body.append(sc);sc.append(content);
  const lines=[0,1,2].map(batch=>({start:batch*6,end:batch*6+5,batch}));
  const data={toc:['One'],text:'One!! Two!! End!!',publicRevision:'a'.repeat(64),sentences:lines};
  let release;
  const gate=new Promise(r=>release=r);
  const api=async(path,args)=>{
    calls.push([args.mode,args.start]);
    if(calls.length===1)await gate;
    if(args.mode==='explain')return {hint:'主干与语境'};
    return {lines:[{...lines[args.start/6],zh:'译文'}]};
  };
  const controller=new AbortController();
  window.confirm=()=>true;
  sentences(content,sc,data,0,api,work,controller.signal);
  const blocks=[...content.querySelectorAll('.line-pair')];
  Object.defineProperty(sc,'clientHeight',{value:60});
  blocks.forEach((el,i)=>{el.getBoundingClientRect=()=>({top:i*80-sc.scrollTop,bottom:(i+1)*80-sc.scrollTop})});
  sc.scrollTop=90;
  content.querySelector('button[data-view=both]').click();
  await until(()=>calls.length);
  assert.deepEqual(calls,[['parallel',6]]);
  assert.equal(content.querySelector('small').textContent,'0 / 3');
  blocks[1].querySelector('p').click();
  assert.equal(calls.length,1);
  release();
  await until(()=>blocks.every(b=>b.querySelector('.line-zh').textContent));
  assert.deepEqual(calls,[['parallel',6],['explain',6],['parallel',12],['parallel',0]]);
  assert.match($('.sentence-note').textContent,/主干与语境/);
  assert.equal(sc.scrollTop,90);
  controller.abort();
});

test('cold reading shows the current work before the rest of the shelf arrives',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  const row={id,title:'回到这一页',kind:'book',fmt:'epub',source:'手动导入',ready:true,rev:4,
    position:{mode:'text',unit:1,offset:0.4,percent:53},touched:50};
  let release;
  const gate=new Promise(r=>release=r);
  global.fetch=async url=>{
    if(url.endsWith('/continue?detail=true'))return Response.json({item:row});
    if(url.endsWith('/library')){
      await gate;
      return Response.json({snapshot:'record',picks:[],items:[row],readingOrder:[],sources:[],today:'2026-01-05'});
    }
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    return Response.json({});
  };
  await import('../reading/web/home.js?progressive');
  await until(()=>$('.continue .open-feature'));
  assert.match($('.continue').textContent,/回到这一页/);
  assert.match($('.continue').textContent,/53%/);
  assert.ok(!$('.suggestions'));
  release();
  await until(()=>$('.suggestions'));
  assert.equal(document.querySelectorAll('.continue').length,1);
});

test('a slow library failure keeps the fast resume card and reconnects without writes or moving the shelf',
  {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  let calls=0,online=true,hidden=false,release;
  const writes=[];
  const offers=Array.from({length:8},(_,i)=>({id:(i+1).toString().repeat(32),title:'风景'+i,
    author:'作者'+i,kind:'book',edition:true,fmt:'listing',versionLabel:i%2?'英文版':'中文'}));
  const article={id:'e'.repeat(32),title:'河岸',kind:'article',fmt:'text',suggestible:true,ready:true,minutes:6,source:'月刊'};
  const full={items:[book,article],readingOrder:[article.id],picks:[article.id],offers,snapshot:'abc',sources:[]};
  Object.defineProperty(window.navigator,'onLine',{get:()=>online});
  Object.defineProperty(document,'hidden',{get:()=>hidden});
  const signal=name=>window.dispatchEvent(new window.Event(name));
  globalThis.fetch=async(url,opts={})=>{
    if(opts.method&&opts.method!=='GET')writes.push(url);
    if(url.endsWith('/continue?detail=true'))return Response.json({item:book});
    if(url.includes('/library')){
      calls++;
      if(calls===1){await new Promise(resolve=>release=resolve);throw Error('slow')}
      if(calls===2)return Response.json(full);
      assert.ok(url.endsWith('/library?since=abc'));
      if(calls===3)return Response.json({unchanged:true,snapshot:'abc'});
      return Response.json({...full,items:[{...book,position:{...book.position,percent:51}},article],snapshot:'def'});
    }
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('people?scope=books'))return Response.json({following:[],suggestions:[],language:'mixed'});
    throw Error('unexpected '+url);
  };
  await import('../reading/web/home.js?recovery');
  await until(()=>$('.continue .open-feature'));
  release();await until(()=>$('.sy-refresh:not([hidden])'));
  assert.equal($('.reading-progress progress').value,40);
  assert.equal($('.suggestions'),null);
  online=false;signal('offline');
  hidden=true;online=true;signal('online');
  assert.equal(calls,1);
  hidden=false;document.dispatchEvent(new window.Event('visibilitychange'));signal('online');
  await until(()=>$('.pick-shelf'));await pause();
  assert.equal(calls,2);
  assert.deepEqual([...document.querySelectorAll('.front>section')].map(e=>e.dataset.sectionId),['continue','stories','books']);
  assert.equal(document.querySelectorAll('.pick-shelf > button').length,6);
  assert.equal($('.pick-shelf button').dataset.do,'detail');
  assert.match($('.story-open').textContent,/月刊 · 6 分钟/);
  assert.equal(new URL($('[data-section-id=stories] a').href).searchParams.get('topic'),'全部文章');
  const shelf=$('.pick-shelf');
  shelf.scrollLeft=150;
  signal('online');await pause();
  assert.equal(calls,3);assert.equal($('.pick-shelf'),shelf);
  $('.pick-options').click();assert.ok($('#panel').open);
  assert.ok($('#panel [data-do=rotate]'));
  assert.equal($('#panel [data-id=mixed]').getAttribute('aria-pressed'),'true');
  signal('online');await pause();assert.equal(calls,3);
  $('#panel').close();$('#panel').dispatchEvent(new window.Event('close'));
  await until(()=>$('.reading-progress progress').value===51);
  assert.equal(calls,4);assert.equal($('.pick-shelf').scrollLeft,150);
  assert.deepEqual(writes,[]);
});

test('a new local pick opens the introduction without starting a reading session',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  const other={...book,id:'c'.repeat(32),title:'海上的字',intro:'关于港口的一本小书。',position:null,suggestible:true};
  const calls=[];
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.method||'GET']);
    if(url.endsWith('/library'))return Response.json({items:[book,other],picks:[other.id],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/rating'))return Response.json({stamp:'a',local:{stars:0}});
    return Response.json({});
  };
  await import('../reading/web/home.js?new-pick');
  await until(()=>$('.pick-shelf [data-ready=true]'));
  assert.equal($('.continue .open-feature').dataset.do,'read');
  $('.pick-shelf button').click();
  await until(()=>$('#panel[open] .summary'));
  assert.match($('#panel .summary').textContent,/关于港口/);
  assert.equal($('#panel [data-do=read]').dataset.id,other.id);
  assert.ok($('#reader').hidden);
  assert.ok(calls.every(([url,method])=>method==='GET'&&!/\/(place|chapter|state|acquire)\b/.test(url)));
});

test('latest readable headlines lead the book shelf, default articles include the entire day, and picks stay separate',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  const row=(id,day,title,over={})=>({id,title,day,kind:'article',fmt:'text',source:'月刊',ready:true,suggestible:true,minutes:6,...over});
  const today='2026-12-31';
  const items=[
    row('ended',today,'已读稿',{finished:1,suggestible:false,added:9}),
    row('hidden',today,'过滤稿',{suggestible:false,added:8}),
    row('down',today,'降权稿',{feedback:'没兴趣',added:7}),
    row('n1',today,'地铁的最后一班车',{added:6}),
    row('copy',today,'地铁的最后一班车！',{added:5}),
    row('n2',today,'河岸边的鹭鸟',{added:4}),
    row('n3','2026-12-30','今年第一场雪'),
    row('o3','2026-01-21','机器人与生物实验',{passage:'旧稿开头'}),
    row('o2','2026-01-13','山村悬疑'), row('o1','2026-01-01','家族命运'),
    ...[1,2,3,4].map(i=>row('a'+i,'2025-12-15','旧闻'+i,{topic:'时事'}))
  ];
  globalThis.fetch=async url=>{
    if(url.endsWith('/library'))return Response.json({today,items,picks:['o1','o2','o3'],readingOrder:['o1','o2','o3','n1','copy','n3','n2','down','a1','a2','a3','a4'],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.includes('people?scope=books'))return Response.json({following:[],suggestions:[]});
    return Response.json({item:null})
  };
  await import('../reading/web/home.js?news');
  await until(()=>$('.front'));
  const ids=selector=>Array.from(document.querySelectorAll(selector),x=>x.dataset.id);
  assert.deepEqual(ids('.story-open'),['n1','n2','n3']);
  assert.match($('.story-open').textContent,/今天 · 月刊/);
  assert.match($('[data-section-id=stories]').textContent,/12月30日/);
  assert.doesNotMatch($('.front').textContent,/旧稿开头/);
  assert.equal($('.front>section').dataset.sectionId,'stories');
  const visit=path=>{history.pushState(null,'',base+path);window.dispatchEvent(new window.PopStateEvent('popstate'))};
  visit('/articles');
  assert.equal($('[data-filter=topic]').value,'全部文章');
  assert.deepEqual(ids('.headline').slice(0,5),['ended','hidden','down','n1','copy']);
  const select=value=>{
    const menu=$('[data-filter=topic]');menu.value=value;
    menu.dispatchEvent(new window.Event('change',{bubbles:true}));
    assert.equal($('[data-filter=topic]').value,value);
  };
  select('推荐');
  assert.deepEqual(ids('.headline').slice(0,3),['o1','o2','o3']);
  $('.pages a:last-child').click();
  assert.equal($('[data-filter=topic]').value,'推荐');
  assert.deepEqual(ids('.headline'),['a3','a4']);
  select('时事');
  assert.equal(new URL(location.href).searchParams.has('page'),false);
  assert.deepEqual(ids('.headline'),['a1','a2','a3','a4']);
  select('全部文章');
  assert.deepEqual(ids('.headline').slice(0,3),['ended','hidden','down']);
  $('.pages a:last-child').click();
  assert.deepEqual(ids('.headline'),['a1','a2','a3','a4']);
  $('.pages a:first-child').click();
  assert.equal($('.headline').dataset.id,'ended');
});
test('article list stays reachable with no eligible headlines',async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/');
  globalThis.fetch=async url=>{
    if(url.endsWith('/library'))return Response.json({items:[{id:'x',kind:'article',title:'昨日',ready:true,fmt:'text',finished:true,suggestible:false}],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    return Response.json({item:null,following:[],suggestions:[]})
  };
  await import('../reading/web/home.js?no-headlines');
  await until(()=>$('.front'));
  assert.equal($('.story-open'),null);
  assert.match($('[data-section-id=stories] a').textContent,/^全部文章/);
});

test('book descriptions never enter a catalogue request or a wish, and hits open the ordinary edition', {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/search');
  const calls=[];
  const card={id:'a'.repeat(32),title:'Treasure Island',shortTitle:'金银岛',kind:'book',author:'作者',source:'古腾堡计划',fmt:'listing',edition:true,intro:'一个少年找到藏宝图。'};
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.body]);
    if(url.endsWith('/library'))return Response.json({items:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/catalogue'))return Response.json({results:[],more:false});
    if(url.endsWith('/clues'))return Response.json({items:[{book:card,reason:'少年、藏宝图'}]});
    if(url.endsWith('/about'))return Response.json({edition:{...card,url:'https://www.gutenberg.org/ebooks/120'},people:[],adaptations:[{key:'movie:6646',kind:'movie',title:'金银岛',date:'1950'}]});
    throw Error(url);
  };
  await import('../reading/web/home.js?by-clue');
  await until(()=>$('.sy-clue-toggle'));
  $('.sy-clue-toggle').click();
  const input=$('.sy-clues input');
  input.value='一个少年拿到了藏宝图';
  input.dispatchEvent(new window.Event('input',{bubbles:true}));
  assert.equal($('#matches').hidden,true);
  input.form.requestSubmit();
  await until(()=>$('.sy-clue-hit'));
  assert.match($('.sy-clue-hit').textContent,/金银岛.*藏宝图/);
  assert.doesNotMatch($('.sy-clues').textContent,/按完整书名请求|想读|查公开书目/);
  $('.sy-clue-hit').click();
  await until(()=>$('#panel .sy-cross a'));
  assert.equal($('#panel .sy-cross a').getAttribute('href'),'/cinema?work=movie%3A6646');
  const source=$('#panel a[rel=noreferrer]');
  assert.equal(source?.href,'https://www.gutenberg.org/ebooks/120');
  assert.match(source.textContent,/古腾堡计划/);
  assert.match($('#panel .sy-cross').textContent,/影视改编.*金银岛.*1950/);
  assert.equal($('#query').value,'');
  assert.deepEqual(calls.filter(([,body])=>body?.includes('藏宝图')).map(([url])=>url),[base+'/api/v1/clues']);
  assert.ok(calls.every(([url])=>!/\/(lookup|want|acquire|rating|state)$/.test(url)));
  assert.equal(location.search,'');
});

test('an edition handoff opens once with two adaptations and only uses a manual search for ambiguous books', {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t),edition='e'.repeat(32);
  history.replaceState(null,'',base+'/?edition='+edition);
  const calls=[];
  const card={id:edition,title:'三国演义',author:'罗贯中',kind:'book',fmt:'listing',edition:true};
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.method||'GET']);
    if(url.endsWith('/library'))return Response.json({items:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/about'))return Response.json({edition:card,publicTitle:'三国演义',people:[],
      adaptations:[{key:'tv:18604',kind:'tv',title:'三国',date:'2010'},{key:'tv:72645',kind:'tv',title:'三国演义',date:'1994'}]});
    return Response.json({item:null,following:[],suggestions:[]});
  };
  await import('../reading/web/home.js?linked-edition');
  await until(()=>$('#panel .sy-cross a'));
  assert.equal(document.querySelectorAll('#panel .sy-cross a').length,2);
  assert.match($('#panel .sy-cross').textContent,/三国 · 2010.*三国演义 · 1994/);
  assert.doesNotMatch($('#panel').textContent,/搜同名影视/);
  assert.equal(calls.filter(([url])=>url.endsWith('/about')).length,1);
  assert.ok(calls.every(([,method])=>method==='GET'));
  assert.equal(location.search,'');
  globalThis.fetch=async()=>Response.json({edition:card,publicTitle:'三国演义',people:[]});
  window.Shuying.openBook(card);
  await until(()=>$('#panel .sy-cross a'));
  assert.equal($('#panel .sy-cross a').textContent,'搜同名影视');
  assert.equal($('#panel .sy-cross a').getAttribute('href'),'/cinema?search=film');
});

for(const leave of [false,true])test('an original loaded in the background '+(leave?'never reclaims a different page':'opens once when visible'),{skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t),edition='e'.repeat(32);
  history.replaceState(null,'',base+'/?edition='+edition);
  const card={id:edition,title:'三国演义',kind:'book',fmt:'listing',edition:true};
  let release,details=0,hidden=false,reads=0;
  Object.defineProperty(document,'hidden',{get:()=>hidden,configurable:true});
  globalThis.fetch=async url=>{
    if(url.endsWith('/library')){
      if(++reads===1)await new Promise(resolve=>{release=resolve});
      return Response.json({items:[],picks:[],readingOrder:[],sources:[]})
    }
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/about')){
      details++;
      return Response.json({edition:card,people:[],adaptations:[{key:'tv:18604',kind:'tv',title:'三国',date:'2010'}]})
    }
    return Response.json({item:null,following:[],suggestions:[]})
  };
  const visible=value=>{
    hidden=!value;document.dispatchEvent(new window.Event('visibilitychange'))
  };
  await import('../reading/web/home.js?background-original='+leave);
  await until(()=>release);
  visible(false);release();await pause();
  assert.equal(details,0);
  if(leave){
    history.pushState(null,'',base+'/articles');
    window.dispatchEvent(new window.PopStateEvent('popstate'));
    visible(true);await pause();
    assert.equal($('#app').dataset.view,'articles');
    assert.equal(details,0);
    return
  }
  visible(true);await until(()=>$('.front'));await pause();
  assert.equal(details,1);
  assert.ok($('#panel .sy-cross a'));
  $('#panel').close();visible(false);visible(true);await pause();
  assert.equal(details,1)
});

test('a missing or mismatched original edition falls back to a deliberate title search', {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/?edition='+'a'.repeat(32));
  sessionStorage.setItem('shuying:book-search','三国演义');
  const calls=[];
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.method||'GET']);
    if(url.endsWith('/library'))return Response.json({items:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/about'))return Response.json({edition:{id:'b'.repeat(32),title:'三国演义',author:'其他作者',kind:'book',fmt:'listing',edition:true}});
    if(url.endsWith('/catalogue'))return Response.json({results:[],more:false});
    return Response.json({item:null,following:[],suggestions:[]});
  };
  await import('../reading/web/home.js?edition-unavailable');
  await until(()=>$('#query'));
  assert.equal($('#panel').open,false);
  assert.equal($('#query').value,'三国演义');
  assert.equal(location.pathname,base+'/search');
  assert.equal(sessionStorage.getItem('shuying:book-search'),null);
  assert.ok(calls.every(([url,method])=>method==='GET'||url.endsWith('/catalogue')));
});

test('choosing a pending edition cannot attach an unrelated description result to that request', {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t);
  const job={id:'target',status:'choose',title:'红楼梦',kind:'book'};
  history.replaceState(null,'',base+'/search?resolve='+job.id);
  const calls=[];
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.method||'GET']);
    if(url.endsWith('/library'))return Response.json({items:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[job]});
    if(url.endsWith('/catalogue'))return Response.json({results:[],more:false});
    return Response.json({item:null});
  };
  await import('../reading/web/home.js?choosing');
  await until(()=>$('#query')?.value===job.title);
  assert.match($('#matches').textContent,/请选择需要的版本/);
  assert.equal($('.sy-clue-toggle'),null);
  $('#query').value='金银岛';
  $('#query').dispatchEvent(new window.Event('input',{bubbles:true}));
  assert.doesNotMatch($('#matches').textContent,/请选择需要的版本/);
  assert.equal(document.querySelectorAll('.sy-clue-toggle').length,1);
  assert.ok(calls.every(([url,method])=>method==='GET'||url.endsWith('/catalogue')));
});

for(const leave of [false,true])test('a delayed edition choice '+(leave?'cannot claim a separate description download':'offers only its original request'),{skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t),posts=[];
  const job={id:'c'.repeat(32),status:'choose',title:'红楼梦',kind:'book'};
  const book={id:'d'.repeat(32),title:leave?'金银岛':job.title,kind:'book',fmt:'listing',edition:true};
  history.replaceState(null,'',base+'/search?resolve='+job.id);
  let release;
  globalThis.fetch=async(url,opts={})=>{
    if(url.endsWith('/library'))return Response.json({items:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests')){
      if(opts.body){
        posts.push(JSON.parse(opts.body));
        return Response.json({},{status:409}) // Keep the test on this page.
      }
      await new Promise(resolve=>{release=resolve});
      return Response.json({requests:[job]})
    }
    if(url.endsWith('/catalogue'))return Response.json({results:JSON.parse(opts.body).exact?[book]:[],more:false});
    if(url.endsWith('/clues'))return Response.json({items:[{book,reason:'藏宝图'}]});
    if(url.endsWith('/about'))return Response.json({edition:book,people:[]});
    throw Error(url)
  };
  await import('../reading/web/home.js?slow-choice='+leave);
  await until(()=>release);
  if(leave){
    history.pushState(null,'',base+'/search');
    window.dispatchEvent(new window.PopStateEvent('popstate'));
    await until(()=>$('.sy-clue-toggle'));
    $('.sy-clue-toggle').click();
    const input=$('.sy-clues input');
    input.value='少年找到藏宝图';input.form.requestSubmit();
    await until(()=>$('.sy-clue-hit'));
    $('.sy-clue-hit').click();
    await until(()=>$('#panel [data-do=order]'));
    release();await pause();
    const download=$('#panel [data-do=order]');
    assert.equal(download.textContent,'下载');download.click();
    await until(()=>posts.length);await pause();
    assert.equal(posts[0].edition,book.id);
    assert.ok(!posts[0].resolves,JSON.stringify(posts[0]));
    assert.equal($('#query').value,'');
  }else{
    const mounted=!!$('.sy-clue-toggle');
    release();
    await until(()=>$('#editions .offer button'));
    const choice=$('#editions .offer button');
    assert.equal(choice.textContent,'选这个版本');choice.click();
    await until(()=>posts.length);await pause();
    assert.deepEqual(posts,[{edition:book.id,resolves:job.id}]);
    assert.equal(mounted,false);
  }
});

test('a thin readable hit must resolve on the shelf before opening or changing progress', {skip:!process.env.SHUYING_SHARED},async t=>{
  const $=environment(t);
  history.replaceState(null,'',base+'/search');
  const hit={id:'3'.repeat(32),title:'小城里的人',kind:'book',fmt:'epub',ready:true};
  let available=false;
  const calls=[];
  globalThis.fetch=async(url,opts={})=>{
    calls.push([url,opts.method||'GET']);
    if(url.endsWith('/library'))return Response.json({items:available?[{...hit,position,rev:12,units:3}]:[],picks:[],readingOrder:[],sources:[]});
    if(url.endsWith('/requests'))return Response.json({requests:[]});
    if(url.endsWith('/catalogue'))return Response.json({results:[],more:false});
    return Response.json({});
  };
  await import('../reading/web/home.js?stale-card');
  await until(()=>$('#query'));
  window.Shuying.openBook(hit);
  await until(()=>$('#panel button.retry-match'));
  assert.equal($('#panel [data-do=read]'),null);
  assert.equal($('#panel [data-do=order]'),null);
  available=true;
  $('#panel .retry-match').click();
  await until(()=>$('#panel [data-do=read]'));
  assert.match($('#panel').textContent,/继续阅读/);
  assert.ok(calls.every(([url,method])=>method==='GET'||url.endsWith('/catalogue')));
});
