import {openReader} from './reader.js';
import {teaser,weeklyPage,mountWeek} from './week.js';
let weekly;
const $=s=>document.querySelector(s), root=$('#app'), panel=$('#panel');
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;");
let items=[], byId={}, picks=[], today='', sources=[], page, filter='全部', topic='全部', query='', count=18, external=[], notice='', timer;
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
  if(res.status===401){location.replace('/');throw Error('请登录')}
  if(!res.ok){const e=await res.json().catch(()=>({}));const err=Error(typeof e.detail==='string'?e.detail:'操作没有完成，请重试');err.status=res.status;throw err}
  return res.json()
}
async function refresh(){
  const d=await api('/library');
  weekly=d.weekly;
  items=d.items;byId=Object.fromEntries(items.map(x=>[x.id,x]));
  picks=d.picks.map(k=>byId[k]);today=d.today;sources=d.sources;
}
const action=(op,text,id='',cls='secondary')=>`<button type="button" class="${cls}" data-do="${op}" data-id="${esc(id)}">${esc(text)}</button>`;
const label=x=>x.image_pages?'图版 · '+x.units+' 页':x.fmt==='wanted'?'仅书目':x.fmt==='listing'?'可尝试获取':x.minutes?x.minutes+' 分钟':x.fmt.toUpperCase();
const title=x=>esc(x.title);
const percent=x=>Math.round(x.position?.percent||0)+'%';
const info=x=>esc([x.author||x.source,x.style||x.topic,label(x)].filter(Boolean).join(' · '));
function cover(x,big=false){
  if(!x.cover)return big?'':`<span class="place">${kinds[x.kind][0]}</span>`;
  return `<img class="${big?'cover':'place'}" loading="lazy" alt="" src="/api/v1/works/${x.id}/image">`
}
const readLabel=x=>x.finished?'再读一次':x.position?'接着读':'开始阅读';
function row(x){
  return `<button class="row" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">${cover(x)}<span><b>${title(x)}</b><small>${x.position?percent(x)+' · ':''}${info(x)}</small></span> ›</button>`
}
function card(x){
  return `<article class="card"><button class="card-link" data-do="detail" data-id="${x.id}">${cover(x,true)}<span class="eyebrow">${kinds[x.kind]} · ${esc(x.topic)}</span><h3>${title(x)}</h3></button>
  <small>${info(x)}</small>${x.excerpt?`<p class="textclip">${esc(x.excerpt)}</p>`:''}
  <div class="bottom"><span class="tag">${x.finished?'读完了':x.position?'已读 '+percent(x):x.favorite?'已收藏':x.want?'想读':esc(x.reason||x.day||x.source)}</span>
  <b>${x.ready?'打开阅读':x.fmt==='listing'?'查看版本':'查看书目'} ›</b></div></article>`
}
const sorted=()=>items.filter(x=>x.position&&!x.finished).sort((a,b)=>b.touched-a.touched);
const heading=(s,right='')=>`<div class="head"><h1>${s}</h1>${right}</div>`;
const sub=(s,right='')=>`<div class="head sub"><h2>${s}</h2>${right}</div>`;
function daily(){
  const x=picks[0], current=sorted().filter(a=>!a.dismissed);
  const hero=x?`<article class="hero"><div class="eyebrow">今日选读 · ${esc(x.topic)} · ${esc(label(x))}</div>
    <h2>${title(x)}</h2><p class="summary">${esc(x.excerpt||x.author||x.source)}</p>
    <div class="actions">${action('read',readLabel(x),x.id,'')}${action('detail','详情与反馈',x.id,'quiet')}</div></article>`:
    '<article class="hero"><h2>今天的精选读完了</h2><a href="#discover">去发现更多内容 →</a></article>';
  const recommend=picks.slice(1);
  const bottom=items.filter(a=>a.kind==='article'&&a.suggestible&&!picks.includes(a)).slice(0,6);
  return heading('今天读什么',`<small>${today.replaceAll('-',' / ')}</small>`)+
    `<section class="lead">${hero}<aside class="aside"><h3>${current.length?'继续阅读':'从书架翻开一本'}</h3>${(current.length?current:items.filter(a=>a.kind==='book'&&a.suggestible&&!picks.includes(a)).sort((a,b)=>Number(b.cover)-Number(a.cover))).slice(0,3).map(row).join('')}</aside></section>`+
    teaser(weekly)+
    (recommend.length?sub('也值得一读','<a class="muted" href="#discover">全部发现 →</a>')+grid(recommend):'')+
    (bottom.length?sub('新到文章')+grid(bottom):'')
}
function grid(data){
  return data.length?`<div class="grid">${data.slice(0,count).map(card).join('')}</div>${data.length>count?'<div class="actions">'+action('more','加载更多')+'</div>':''}`:
    '<p class="empty">这里暂时没有内容。</p>'
}
function tabs(choices,active,op){
  return '<div class="filters">'+choices.map(v=>action(op,v,v,'secondary'+(v===active?' active':''))).join('')+'</div>'
}
function shelf(){
  const saved=items.filter(x=>x.kind!=='article'&&x.ready||x.favorite||x.position||x.want||x.finished);
  const data=({'想读':items.filter(x=>x.want),'在读':sorted(),'读完':items.filter(x=>x.finished),'收藏':items.filter(x=>x.favorite),'本地书籍':items.filter(x=>x.kind!=='article'&&x.ready)})[filter]||saved;
  return heading('我的书架',action('import','导入文件'))+tabs(['全部','想读','在读','收藏','读完','本地书籍'],filter,'filter')+
    '<p class="muted">'+data.length+' 项 · 支持 EPUB、PDF、CBZ</p>'+grid(data)
}
function discover(){
  const data=items.filter(x=>filter==='全部'||kinds[x.kind]===filter);
  return heading('发现','<a href="#week" class="muted">本周探索 →</a>')+tabs(['全部','文章','书籍','漫画'],filter,'filter')+
    tabs(['全部',...new Set(data.map(x=>x.topic))],topic,'topic')+
    grid(data.filter(x=>topic==='全部'||x.topic===topic).sort((a,b)=>Number(b.ready)-Number(a.ready)||b.day.localeCompare(a.day)))
}
function search(){
  return heading('搜索')+`<form id="find"><input id="query" type="search" maxlength="60" aria-label="书名、作者、文章或关键词" placeholder="书名、作者、文章或关键词" value="${esc(query)}"><button>搜索</button></form>
    <p class="muted">默认只查家里。选择查公开书目时，会将搜索词发给维基文库与 Open Library。</p><section id="matches"></section>`
}
function results(){
  const el=$('#matches');if(!el)return;
  const clean=t=>String(t).normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
  const q=clean(query);
  const data=q?items.filter(x=>clean([x.title,x.author,x.topic,x.source,x.excerpt].join(' ')).includes(q)||external.includes(x.id)):[];
  el.innerHTML=q?`<div class="actions">${action('lookup','查公开书目')}${action('wish','记为想读')}${action('import','导入文件')}</div>
    <div class="head sub"><h3>${data.length} 项匹配</h3><small>${esc(notice)}</small></div>`+grid(data):
    sub('可以试试')+tabs(['群像','鲁迅','大败局','人物','心理','商业'],'','suggest')
}
function draw(){
  const next=location.hash.slice(1)||'home';
  if(next!==page){page=next;filter=topic='全部';count=18;window.scrollTo(0,0)}
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('current',a.hash==='#'+page));
  if(page==='week'&&weekly){
    root.innerHTML=weeklyPage();mountWeek(root,weekly,items,row,esc);return
  }
  root.innerHTML=({home:daily,discover,shelf,search}[page]||daily)();if(page==='search')results()
}
function modal(heading,content){
  panel.innerHTML=`<div class="head"><span class="eyebrow">${esc(heading)}</span>${action('close','关闭','','quiet')}</div>${content}<p role="status" class="muted"></p>`;
  if(!panel.open)panel.showModal();panel.scrollTop=0;
}
function detail(x){
  const feedback=['喜欢','收获','没兴趣','太啰嗦','不喜欢文风'];
  const source=x.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(x.url)}">查看来源 ↗</a>`:'';
  modal(kinds[x.kind]+' · '+x.topic,`${cover(x,true)}<h2>${title(x)}</h2><small>${info(x)} · ${x.ready?'本地可读':'尚未入库'}</small>
    <p class="summary">${esc(x.excerpt)}</p>
    <div class="actions">${x.ready?action('read',readLabel(x),x.id,''):x.fmt==='listing'?action('acquire','获取本地正文',x.id,''):action('import','导入已有版本',x.id,'')}
    ${x.fmt==='epub'?action('sample',x.image_pages?'试读图版':'试读一节',x.id):''}${action('want',x.want?'取消想读':'想读',x.id)}${action('favorite',x.favorite?'已收藏':'收藏',x.id)}
    ${x.ready?action('finished',x.finished?'标为未读':'标为读完',x.id):''}</div>
    <hr><small>${x.ready?'读起来怎么样？再次点击可撤销。':'确认语言和正文后才会显示为可读。'}</small>
    <div class="actions">${feedback.map((v,i)=>action('rate'+i,i===1?'有收获':v,x.id,'secondary chip'+(x.feedback===v?' active':''))).join('')}</div>
    <hr><small>${esc(x.source)}　${esc(x.day)}　${source}</small>`)
}
async function handle(el){
  const {do:op,id}=el.dataset,x=byId[id];
  if(op==='close')return panel.close();
  if(op==='options')return modal('阅读设置',`<h2>家中的阅读库</h2><p class="muted">收藏、反馈和阅读位置保存在家中。再次打开作品会自动续读。</p><div class="actions">${action('import','导入书籍或漫画')}${action('logout','退出登录')}</div>
      <hr><h3>内容来源</h3>${sources.map(s=>`<p>${esc(s.source)}　<small>${esc(s.last_run)} · ${esc(s.result)} · 新增 ${s.articles}</small></p>`).join('')}`);
  if(op==='logout'){await fetch('/auth/logout',{method:'POST',headers:{'X-Reading':'1'}});location.replace('/');return}
  if(op==='detail')return detail(x);
  if(op==='import')return $('#pick').click();
  if(['filter','topic','more','suggest'].includes(op)){
    if(op==='more')count+=18;else count=18;
    if(op==='filter'){filter=id;topic='全部'}
    if(op==='topic')topic=id;
    if(op==='suggest')query=id;
    return draw()
  }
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
  if(op==='acquire'){
    await api('/works/'+id+'/acquire',{});await refresh();draw();detail(byId[id]);return
  }
  if(['favorite','finished','want'].includes(op)||op.startsWith('rate')){
    const val=['喜欢','收获','没兴趣','太啰嗦','不喜欢文风'][Number(op.slice(-1))];
    await api('/works/'+id+'/state',op.startsWith('rate')?{feedback:x.feedback===val?'':val}:{[op]:!x[op]});
    await refresh();draw();detail(byId[id])
  }
}
document.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-do]');if(!b)return;
  b.disabled=true;const saved=b.textContent;
  if(['acquire','lookup'].includes(b.dataset.do))b.textContent='查询中…';
  try{await handle(b)}catch(err){warn(err.message)}
  finally{b.disabled=false;b.textContent=saved}
});
$('#pick').onchange=async e=>{
  const f=e.target.files[0];if(!f)return;
  if(f.size>180*1024*1024){warn('文件超过 180 MB');e.target.value='';return}
  const data=new FormData();data.append('file',f);panel.close();warn('正在导入…');
  try{const r=await api('/import',data);await refresh();draw();detail(byId[r.id]);if(r.duplicate)warn('相同文件已在书库，已保留原进度。')}
  catch(err){warn(err.message)}finally{e.target.value=''}
};
root.addEventListener('input',e=>{if(e.target.id==='query'){query=e.target.value;notice='';external=[];count=18;results()}});
root.addEventListener('submit',e=>{e.preventDefault();$('#query')?.blur();results()});
window.addEventListener('hashchange',()=>{panel.close();draw()});
document.addEventListener('visibilitychange',()=>{
  if(document.hidden||document.body.classList.contains('reading')||panel.open||page==='search')return;
  const oldWeek=weekly?.week;
  refresh().then(()=>{if(page!=='week'||oldWeek!==weekly?.week)draw()}).catch(()=>{})
});
try{
  if(!location.hash&&sessionStorage.getItem('open-week')==='yes')history.replaceState(null,'','#week');
  sessionStorage.removeItem('open-week')
}catch{}
refresh().then(draw).catch(()=>{root.innerHTML='<p class="empty">无法读取书架，<a href="/">重新连接</a></p>'});
