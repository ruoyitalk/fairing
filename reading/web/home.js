import {openReader} from './reader.js';
import {weeklyPage,mountWeek} from './week.js';
import {pages,readerPath,restorePath,frontPage,slicePage} from './routes.js';
let weekly;
const $=s=>document.querySelector(s), root=$('#app'), panel=$('#panel');
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;");
let items=[], byId={}, picks=[], ranked=[], today='', sources=[], page, filter='全部', topic='全部', query='',  external=[], notice='', timer;
const kinds={article:'文章',book:'书籍',comic:'漫画'};
const warn=msg=>{
  if(panel.open){const note=panel.querySelector('[role=status]');if(note){note.textContent=msg;return}}
  const box=$('#toast');box.textContent=msg;box.hidden=false;clearTimeout(timer);timer=setTimeout(()=>box.hidden=true,3500)
};
async function api(route,body,options={}){
  const request={...options};
  if(body!==undefined){
    request.method='POST';request.headers={'X-Reading':'1'};
    if(body instanceof FormData)request.body=body;
    else{request.headers['Content-Type']='application/json';request.body=JSON.stringify(body)}
  }
  const res=await fetch('/api/v1'+route,request);
  if(res.status===401){location.reload();throw Error('请登录')}
  if(!res.ok){const e=await res.json().catch(()=>({}));const err=Error(typeof e.detail==='string'?e.detail:'操作没有完成，请重试');err.status=res.status;throw err}
  return res.json()
}
async function refresh(){
  const d=await api('/library');
  weekly=d.weekly;
  items=d.items;byId=Object.fromEntries(items.map(x=>[x.id,x]));
  picks=d.picks.map(k=>byId[k]);
  ranked=d.readingOrder?d.readingOrder.map(k=>byId[k]):items;
  today=d.today;sources=d.sources;
}
const action=(op,text,id='',cls='secondary')=>`<button type="button" class="${cls}" data-do="${op}" data-id="${esc(id)}">${esc(text)}</button>`;
const label=x=>x.image_pages?'图版 · '+x.units+' 页':x.fmt==='wanted'?'仅书目':x.fmt==='listing'?'可尝试获取':x.minutes?x.minutes+' 分钟':x.fmt.toUpperCase();
const percent=x=>Math.max(0,Math.min(100,Math.round(x.position?.percent||0)))+'%';
const visibleTitle=x=>String(x.title).replace(/\s*[(（\[][^()（）\[\]]*?(?:z-library|z-lib\.org|libgen)[^()（）\[\]]*[)）\]]\s*$/i,'').trim()||x.title;
const title=x=>esc(visibleTitle(x));
const credit=x=>x.kind==='article'?x.source:x.author||x.source;
const info=x=>esc([...new Set([credit(x),x.kind==='article'?x.author:'',label(x)].filter(Boolean))].join(' · '));
const readLabel=x=>x.finished?'重读':x.position?'继续阅读':'开始阅读';
const sorted=()=>items.filter(x=>x.position&&!x.finished).sort((a,b)=>b.touched-a.touched);
const heading=(s,right='')=>`<div class="head"><h1>${s}</h1>${right}</div>`;
const sub=(s,right='')=>`<div class="head sub"><h2>${s}</h2>${right}</div>`;
const link=(url,name)=>`<a class="more" href="${esc(url)}">${esc(name)}<span aria-hidden="true"> ›</span></a>`;
const state=x=>x.finished?'已读完':x.position?'已读 '+percent(x):x.favorite?'已收藏':x.want?'想读':!x.ready?'未入库':'';
const moreButton=x=>`<button type="button" data-do="detail" data-id="${x.id}" class="quiet dots" aria-label="${title(x)}的详情与反馈">···</button>`;
const paper=x=>x.kind==='article';
let round=0;
function cover(x){
  const tone=(parseInt(x.id.slice(0,3),16)||0)%6;
  return `<span class="binding tone-${tone}"><span class="type-cover" aria-hidden="true">${title(x)}</span>${x.cover?
    `<img loading="lazy" alt="" src="/api/v1/works/${x.id}/image">`:''}</span>`
}
root.addEventListener('error',e=>{
  if(e.target.matches?.('.binding img'))e.target.hidden=true
},true);
function book(x){
  const note=state(x);
  return `<article class="book"><button class="book-open" data-do="detail" data-id="${x.id}" title="${esc(x.title)}">
    ${cover(x)}<strong>${title(x)}</strong><small>${esc(credit(x))}</small>
    ${note?`<span class="note">${esc(note)}</span>`:''}</button></article>`
}
const covers=data=>`<div class="covers">${data.map(book).join('')}</div>`;
function row(x){
  return `<button class="row" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">
    ${paper(x)?'':cover(x)}<span class="row-body"><b>${title(x)}</b><small>${x.position?percent(x)+' · ':''}${info(x)}</small></span></button>`
}
function resume(x){
  return `<article class="resume"><div class="resume-line">${paper(x)?'':cover(x)}<div>
    <h3>${title(x)}</h3><small>${esc(credit(x))}</small></div></div>
    <div class="progress"><progress max="100" aria-label="已读" value="${parseInt(percent(x))}"></progress><small>${percent(x)}</small></div>
    <div class="resume-buttons">${action('read','接着读',x.id,'')}${moreButton(x)}</div></article>`
}
function article(x){
  const date=x.day&&x.day!==today?' · '+x.day.replaceAll('-','.') : '';
  let excerpt=(x.excerpt||'').trim();
  if(excerpt.startsWith(x.title))excerpt=excerpt.slice(x.title.length);
  return `<article class="story"><div class="story-meta"><small>${info(x)}${esc(date)}</small>
    ${state(x)?`<small class="note">${esc(state(x))}</small>`:''}${moreButton(x)}</div>
    <h3><button class="headline" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">${title(x)}</button></h3>
    ${excerpt?`<p>${esc(excerpt)}</p>`:''}</article>`
}
const stories=data=>`<div class="stories">${data.map(article).join('')}</div>`;
function daily(){
  const front=frontPage(picks,ranked,round);
  const current=sorted().filter(a=>!a.dismissed);
  const fresh=items.filter(a=>!paper(a)&&a.suggestible&&!front.books.includes(a))
    .sort((a,b)=>b.added-a.added).slice(0,4);
  const swap=front.canRotate?action('rotate','换一组','','quiet swap'):'';
  const column=current.length?
    `<section class="reading-now">${sub('继续阅读',link('/shelf?filter=在读','在读'))}${resume(current[0])}${current.slice(1,3).map(row).join('')}</section>`:'';
  const recent=fresh.length?`<section class="new-arrivals">${sub('最近入库',link('/shelf','全部藏书'))}${fresh.map(row).join('')}</section>`:'';
  return `<h1 class="sr-only">推荐</h1><div class="front">
    <section class="featured">${sub('推荐书目',swap)}
      ${front.books.length?covers(front.books):`<p class="empty">暂无未读推荐。${link('/search','找书和漫画')}</p>`}</section>
    ${column||recent||`<aside>${sub('书架')}${link('/shelf','查看书架')}</aside>`}
    <section class="front-news">${sub('文章选读',link('/articles','全部文章'))}
    ${front.articles.length?stories(front.articles):link('/articles','浏览文章')}</section>
    ${column?recent:''}
  </div>`
}
function group(data){
  if(!data.length)return '<p class="empty">暂无内容</p>';
  const books=data.filter(x=>!paper(x)), news=data.filter(paper);
  return (books.length?covers(books):'')+(news.length?stories(news):'')
}
function tabs(choices,active,op){
  return '<div class="filters">'+choices.map(v=>`<button class="quiet" aria-pressed="${v===active}" data-do="${op}" data-id="${esc(v)}">${esc(v)}</button>`).join('')+'</div>'
}
function pageLink(number,tab=filter,subject=topic){
  const params=new URLSearchParams();
  if(tab!=='全部')params.set('filter',tab);
  if(subject!=='全部')params.set('topic',subject);
  if(number>1)params.set('page',number);
  return location.pathname+(params.size?'?'+params:'')
}
function paged(data,size){
  const {index,total,rows}=slicePage(data,new URLSearchParams(location.search).get('page'),size);
  const numbers=Array.from({length:total},(_,i)=>i+1).filter(n=>n===1||n===total||Math.abs(n-index)<=1);
  const go=(n,name)=>`<a href="${pageLink(n)}" ${index===n?'aria-current="page"':''}>${name}</a>`;
  return group(rows)+(total<2?'':`<nav aria-label="分页" class="pages">${index>1?go(index-1,'上一页'):''}
    ${numbers.map((n,i)=>(n-numbers[i-1]>1?'<span>…</span>':'')+go(n,n)).join('')}
    ${index<total?go(index+1,'下一页'):''}</nav>`)
}
function shelf(){
  const owned=items.filter(x=>!paper(x)&&x.ready);
  const saved=items.filter(x=>!paper(x)&&x.ready||x.favorite||x.position||x.want||x.finished);
  const tabsData=new Map([['全部',saved],['在读',sorted()],['想读',items.filter(x=>x.want)],['收藏',items.filter(x=>x.favorite)],
    ['读完',items.filter(x=>x.finished)],['书籍',owned.filter(x=>x.kind==='book')],['漫画',owned.filter(x=>x.kind==='comic')]]);
  const data=tabsData.get(filter)||saved;
  return heading('我的书架',`<div class="shelf-tools">${action('import','导入文件','','quiet')}${link('/search','找书和漫画')}</div>`)+
    tabs([...tabsData.keys()],filter,'filter')+paged(data,18)
}
function articles(){
  const articles=items.filter(x=>paper(x)&&x.ready).sort((a,b)=>b.day.localeCompare(a.day)||b.added-a.added);
  const topics=[...new Set(articles.map(x=>x.topic).filter(Boolean))];
  const data=articles.filter(x=>topic==='全部'||x.topic===topic);
  return heading('文章')+tabs(['全部',...topics],topic,'topic')+paged(data,10)
}
let requests=[], editions=[], moreEditions=false, lookupSeq=0, orderSeq=0;
let catalogueKind='', catalogueOrigin='', resolving='', inputTimer, pollTimer;
const waiting=()=>requests.filter(x=>x.status!=='ready').length;
const formatTime=stamp=>new Date(stamp*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
const verbs={queued:'排队中',working:'获取中',ready:'可以阅读',waiting:'等待资源',choose:'需要选版本',retry:'稍后重试'};
const keyById=id=>requests.find(x=>x.id===id);
function requestPage(){
  const list=[...requests].sort((a,b)=>Number(a.status==='ready')-Number(b.status==='ready'));
  return heading('我的请求','<a class="order-link" href="/search">继续选书</a>')+
    '<p class="muted">下载在家中进行。暂时缺书时，每天再查一次。</p>'+
    (list.length?'<div class="order-list">'+list.map(o=>`<article class="order">
      <div><span class="eyebrow">${verbs[o.status]} · ${kinds[o.kind]}</span><h3>${title(o)}</h3>
      <small>${esc(o.source)}${o.note?' · '+esc(o.note):''}${['waiting','retry'].includes(o.status)?' · 下次查找 '+formatTime(o.due):''}</small></div>
      <div class="actions">${o.status==='ready'?action('read','打开阅读',o.work,''):
        (o.status==='choose'?action('choose','选择版本',o.id,''):['waiting','retry'].includes(o.status)?action('retry','现在查找',o.id):'')+action('cancel-request','取消请求',o.id,'quiet')}</div>
    </article>`).join('')+'</div>':'<p class="empty">还没有请求。<a href="/search">去找书</a></p>')
}
function offer(d){
  if(resolving)return action('order','选这个版本',d.id,'');
  const req=keyById(d.id);
  const owned=items.find(i=>i.ready&&i.url===d.url);
  if(owned||req?.status==='ready')return action('read','打开阅读',owned?.id||req.work,'');
  if(req)return `<a class="order-link" href="/requests">${verbs[req.status]} →</a>`;
  return action('order','请求获取',d.id,'')
}
function drawEditions(){
  const el=$('#editions');if(!el)return;
  const active=!resolving&&Boolean(query.trim());
  const exact=active?`<div class="request-title"><small>没有这个版本？留下书名，每天再查。</small><div class="actions">
    ${catalogueKind!=='comic'?action('title-book','按书名请求'):''}${catalogueKind!=='book'?action('title-comic','按漫画名请求'):''}</div></div>`:'';
  el.innerHTML=(editions.length?'<div class="market">'+editions.map(d=>`<article class="edition">
    <div><h3>${title(d)}</h3><small>${esc([d.author,d.language,d.format].filter(Boolean).join(' · '))}</small></div>
    <a target="_blank" rel="noreferrer" class="muted" href="${esc(d.url)}">${esc(d.source)} ↗</a><div class="offer">${offer(d)}</div>
    </article>`).join('')+'</div>':'<p class="empty">当前目录里没有匹配的版本。</p>')+
    (moreEditions?'<div class="actions">'+action('next-editions','更多版本')+'</div>':'')+exact;
}
async function loadEditions(append=false){
  const tag=++lookupSeq;
  const q=query.trim(),offset=append?editions.length:0;
  try{
    const data=await api('/catalogue',{q,kind:catalogueKind,origin:catalogueOrigin,offset,exact:Boolean(resolving)});
    if(tag!==lookupSeq||page!=='search'||!$('#editions'))return;
    editions=append?[...editions,...data.results]:data.results;moreEditions=data.more;
    drawEditions()
  }catch(e){
    if(tag===lookupSeq&&$('#editions'))$('#editions').innerHTML='<p class="empty">书目暂时无法加载。'+action('catalogue-reload','重试')+'</p>'
  }
}
function search(){
  return heading('找书和漫画')+`<form id="find"><input id="query" type="search" maxlength="60" aria-label="书名、作者、文章或关键词" placeholder="书名、作者、文章或漫画" value="${esc(query)}"><button>搜索</button></form>
    <p class="muted">搜索本地书架和可下载的书目</p>
    <section id="matches"></section>`
}
function results(){
  const el=$('#matches');if(!el)return;
  const clean=t=>String(t).normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
  const q=clean(query);
  const data=q?items.filter(x=>clean([x.title,x.author,x.topic,x.source,x.excerpt].join(' ')).includes(q)||external.includes(x.id)):[];
  const home=data.filter(x=>x.ready), extras=data.filter(x=>!x.ready);
  const labels={'':'全部',book:'书籍',comic:'漫画'};
  const labelsOrigin={'':'全部来源',pg:'古腾堡计划',pepper:'小辣椒与萝卜头',xkcd:'xkcd',ia:'早期漫画'};
  el.innerHTML=(home.length?sub('书架上已有')+group(home):'')+
    sub('可选版本')+tabs(Object.values(labels),labels[catalogueKind],'edition-type')+
    (catalogueKind!=='book'?tabs(Object.values(labelsOrigin).filter(x=>catalogueKind!=='comic'||x!=='古腾堡计划'),labelsOrigin[catalogueOrigin],'edition-source'):'')+
    '<section id="editions"><p class="muted">正在查本地目录…</p></section>'+
    (q?`<div class="actions">${action('lookup','查公开书目')}${action('wish','记为想读')}${action('import','导入文件')}</div>
        <p class="muted">点「查公开书目」才会把搜索词发给维基文库和 Open Library。书目信息不代表有可下载的版本。${esc(notice)}</p>`:'')+
    (extras.length?sub('相关书目')+group(extras):'');
  clearTimeout(inputTimer);lookupSeq++;inputTimer=setTimeout(loadEditions,140)
}
async function updateOrders(){
  clearTimeout(pollTimer);
  const seq=++orderSeq;
  try{
    const data=await api('/requests');
    if(seq!==orderSeq)return;
    const old=JSON.stringify(requests);
    requests=data.requests;
    $('#waiting').hidden=!waiting();$('#waiting').textContent=String(waiting());
    if(JSON.stringify(requests)!==old){
      if(requests.some(r=>r.status==='ready'&&!byId[r.work]))await refresh();
      if(page==='requests')root.innerHTML=requestPage();
      if(page==='search'&&editions.length&&$('#editions')?.querySelector('.market'))drawEditions();
      if(page==='home'&&!document.body.classList.contains('reading'))draw()
    }
  }finally{
    if(seq===orderSeq&&requests.some(r=>r.status!=='ready'))
      pollTimer=setTimeout(()=>updateOrders().catch(()=>{}),requests.some(r=>['working','queued'].includes(r.status))?2000:60000)
  }
}
async function requestEdition(body){
  const result=await api('/requests',body);
  panel.close();history.pushState(null,'','/requests');draw();window.scrollTo(0,0);
  await updateOrders();
  warn(result.status==='ready'?'已在书架上':'已加入请求')
}
const views={'/':daily,'/articles':articles,'/shelf':shelf,'/search':search,'/requests':requestPage};
function visit(href){
  history.pushState(null,'',href);
  navigate()
}
function navigate(){
  panel.close();draw();window.scrollTo(0,0);
  updateOrders().catch(()=>{})
}
function draw(){
  const path=readerPath(location.pathname,location.hash);
  if(location.hash)history.replaceState(null,'',path);
  page=path==='/'?'home':path.startsWith('/weekly')?'week':path.slice(1);
  if(page!=='search'){resolving='';lookupSeq++;clearTimeout(inputTimer)}
  const params=new URLSearchParams(location.search);
  filter=params.get('filter')||'全部';topic=params.get('topic')||'全部';
  document.title=pages[path]+' · 若呓阅读';
  root.dataset.view=page;
  document.querySelectorAll('.masthead nav a,#orders-link').forEach(a=>{
    if(a.pathname===path||(a.pathname==='/weekly'&&page==='week'))a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current')
  });
  if(page==='week'&&weekly){
    const films=path.endsWith('/films');
    root.innerHTML=weeklyPage(weekly,films);mountWeek(root,weekly,items,row,esc,films);return
  }
  root.innerHTML=(views[path]||daily)();
  if(page==='search')results()
}
function modal(heading,content){
  panel.innerHTML=`<div class="head"><span class="eyebrow">${esc(heading)}</span>${action('close','关闭','','quiet')}</div>${content}<p role="status" class="muted"></p>`;
  if(!panel.open)panel.showModal();panel.scrollTop=0;
}
function detail(x){
  const feedback=['喜欢','收获','没兴趣','太啰嗦','不喜欢文风'];
  const source=x.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(x.url)}">查看来源 ↗</a>`:'';
  modal(kinds[x.kind]+' · '+x.topic,`${paper(x)?'':cover(x)}<h2>${title(x)}</h2><small>${info(x)} · ${x.ready?'已入库':'未入库'}</small>
    <p class="summary">${esc(x.excerpt)}</p>
    <div class="actions">${x.ready?action('read',readLabel(x),x.id,''):action('order-work','请求获取',x.id,'')}
    ${x.fmt==='epub'?action('sample',x.image_pages?'试读图版':'试读一节',x.id):''}${action('want',x.want?'取消想读':'想读',x.id)}${action('favorite',x.favorite?'已收藏':'收藏',x.id)}
    ${x.ready?action('finished',x.finished?'标为未读':'标为读完',x.id):''}</div>
    <hr><small>${x.ready?'阅读反馈':'偏好'}</small>
    <div class="actions">${feedback.map((v,i)=>action('rate'+i,i===1?'有收获':v,x.id,'secondary chip'+(x.feedback===v?' active':''))).join('')}</div>
    <hr><small>${esc(x.source)}　${esc(x.day)}　${source}</small>`)
}
async function handle(el){
  const {do:op,id}=el.dataset,x=byId[id];
  if(op==='rotate'){round++;draw();$('.swap')?.focus({preventScroll:true});return}
  if(op==='order')return requestEdition({edition:id,resolves:resolving});
  if(op==='order-work')return requestEdition({work:id});
  if(op==='title-book'||op==='title-comic')return requestEdition({title:query.trim(),kind:op==='title-book'?'book':'comic'});
  if(op==='cancel-request'||op==='retry'){
    await api('/requests/'+id+'/'+(op==='retry'?'retry':'cancel'),{});await updateOrders();return
  }
  if(op==='choose'){
    const o=keyById(id);resolving=id;query=o.title;catalogueKind=o.kind;catalogueOrigin='';external=[];notice='';visit('/search');return
  }
  if(op==='edition-type'){resolving='';catalogueKind={'全部':'','书籍':'book','漫画':'comic'}[id];catalogueOrigin='';return results()}
  if(op==='edition-source'){catalogueOrigin={'全部来源':'','古腾堡计划':'pg','小辣椒与萝卜头':'pepper',xkcd:'xkcd','早期漫画':'ia'}[id];return results()}
  if(op==='next-editions'||op==='catalogue-reload')return loadEditions(op==='next-editions');
  if(op==='close')return panel.close();
  if(op==='options')return modal('阅读设置',`<h2>我的阅读</h2><p class="muted">阅读进度和收藏保存在家中。</p><div class="actions">${action('import','导入书籍或漫画')}${action('logout','退出登录')}</div>
      <hr><h3>内容来源</h3>${sources.map(s=>`<p>${esc(s.source)}　<small>${esc(s.last_run)} · ${esc(s.result)} · 新增 ${s.articles}</small></p>`).join('')}`);
  if(op==='logout'){await fetch('/auth/logout',{method:'POST',headers:{'X-Reading':'1'}});location.replace('/');return}
  if(op==='detail')return detail(x);
  if(op==='import')return $('#pick').click();
  if(op==='filter')return visit(pageLink(1,id,'全部'));
  if(op==='topic')return visit(pageLink(1,'全部',id));
  if(op==='read'||op==='sample'){
    panel.close();await refresh();
    return openReader(byId[id],op==='sample',api,warn,async()=>{await refresh();draw()})
  }
  if(op==='lookup'||op==='wish'){
    const q=query.trim();if(!q)return;
    const data=await api(op==='lookup'?'/lookup':'/want',{q});
    if(q!==query.trim())return;
    external=data.ids||[data.id];notice=op==='wish'?'已加入想读':data.failed?'部分来源连接失败':'已查公开书目';
    await refresh();return results()
  }
  if(['favorite','finished','want'].includes(op)||op.startsWith('rate')){
    const val=['喜欢','收获','没兴趣','太啰嗦','不喜欢文风'][Number(op.slice(-1))];
    await api('/works/'+id+'/state',op.startsWith('rate')?{feedback:x.feedback===val?'':val}:{[op]:!x[op]});
    await refresh();draw();detail(byId[id])
  }
}
document.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-do]');if(!b)return;
  b.disabled=true;const saved=['order','order-work','lookup'].includes(b.dataset.do)?b.textContent:null;
  if(saved!==null)b.textContent='查询中…';
  try{await handle(b)}catch(err){warn(err.message)}
  finally{b.disabled=false;if(saved!==null)b.textContent=saved}
});
$('#pick').onchange=async e=>{
  const f=e.target.files[0];if(!f)return;
  if(f.size>180*1024*1024){warn('文件超过 180 MB');e.target.value='';return}
  const data=new FormData();data.append('file',f);panel.close();warn('正在导入…');
  try{const r=await api('/import',data);await refresh();draw();detail(byId[r.id]);if(r.duplicate)warn('相同文件已在书库，已保留原进度。')}
  catch(err){warn(err.message)}finally{e.target.value=''}
};
root.addEventListener('input',e=>{if(e.target.id==='query'){resolving='';query=e.target.value;notice='';external=[];results()}});
root.addEventListener('submit',e=>{e.preventDefault();$('#query')?.blur();results()});
document.addEventListener('click',e=>{
  const a=e.target.closest('a[href]');
  if(!a||a.target||a.hasAttribute('download')||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
  if(a.origin!==location.origin||!Object.hasOwn(pages,a.pathname))return;
  e.preventDefault();visit(a.pathname+a.search)
});
window.addEventListener('popstate',navigate);
document.addEventListener('visibilitychange',()=>{
  if(!document.hidden)updateOrders().catch(()=>{});
  if(document.hidden||document.body.classList.contains('reading')||panel.open||page==='search')return;
  const oldWeek=weekly?.week;
  refresh().then(()=>{if(page!=='week'||oldWeek!==weekly?.week)draw()}).catch(()=>{})
});
history.replaceState(null,'',restorePath());
refresh().then(()=>{draw();updateOrders().catch(()=>{})}).catch(()=>{root.innerHTML='<p class="empty">无法读取书架，<a href="/">重新连接</a></p>'});
