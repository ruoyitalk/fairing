import {openReader} from './reader.js';
import {weeklyPage,mountWeek} from './week.js';
import {base,localPath,readerURL,pages,readerPath,restorePath,frontPage,latestArticles,slicePage,displayTitle,shelfRows,resumeRows} from './routes.js';
import {views as directories,origins,bookSource,isbnCategories,mainlandCategories,viewFor,viewStatus,noticeLine,noticeAction,arrivalList,catalogueArgs} from './market.js';
let weekly, offers=[], catalogue={}, market={};
const $=s=>document.querySelector(s), root=$('#app'), panel=$('#panel');
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;");
let items=[], byId={}, picks=[], ranked=[], today='', sources=[], page, filter='全部', topic='全部', query='',  external=[], notice='';
const kinds={article:'文章',book:'书籍',comic:'漫画'};
const warn=(msg,undo)=>{
  if(panel.open){const note=panel.querySelector('[role=status]');if(note){note.textContent=msg;return}}
  window.Shuying.notice($('#toast'),msg,undo);
};
async function api(route,body,options={}){
  const request={...options};
  if(body!==undefined){
    request.method='POST';request.headers={'X-Reading':'1'};
    if(body instanceof FormData)request.body=body;
    else{request.headers['Content-Type']='application/json';request.body=JSON.stringify(body)}
  }
  const timeout=body instanceof FormData?0:/^\/(library|continue|requests)\b/.test(route)&&body===undefined?18000:60000;
  try{return await window.Shuying.response(base+'/api/v1'+route,request,timeout)}
  catch(e){
    if(e.status===401&&!signedOut){
      signedOut=true;updates?.stop();window.clearTimeout(pollTimer);
      panel.close();root.replaceChildren();$('#reader').replaceChildren();
      location.reload();
    }
    throw e
  }
}
let snapshot='', libraryFlight,updates,signedOut=false,dirty=false,loaded=false;
// Background reads can join. A mutation must see a read started after it finished.
function refresh(afterChange=true){
  if(libraryFlight){
    if(!afterChange)return libraryFlight;
    return libraryFlight.catch(()=>{}).then(()=>refresh(false));
  }
  libraryFlight=readLibrary().finally(()=>{libraryFlight=null});
  return libraryFlight;
}
async function readLibrary(){
  const d=await api('/library'+(snapshot?'?since='+encodeURIComponent(snapshot):''));
  if(signedOut||d.unchanged&&snapshot&&d.snapshot===snapshot)return false;
  if(!Array.isArray(d.items)||!Array.isArray(d.picks))throw Error('书库响应不完整');
  snapshot=d.snapshot||'';
  weekly=d.weekly;discovery=d.discover;
  items=d.items;offers=d.offers||[];catalogue=d.catalogue||{};market=d.market||{};
  byId=Object.fromEntries([...offers,...items].map(x=>[x.id,x]));
  picks=d.picks.map(k=>byId[k]).filter(Boolean);
  ranked=d.readingOrder?d.readingOrder.map(k=>byId[k]).filter(Boolean):items;
  today=d.today;sources=d.sources;
  return true;
}
const action=(op,text,id='',cls='secondary')=>`<button type="button" class="${cls}" data-do="${op}" data-id="${esc(id)}">${esc(text)}</button>`;
const label=x=>x.fmt==='text'&&x.kind==='book'?(x.source==='维基文库'?'单篇':'正文'):x.image_pages?'图版 · '+x.units+' 页':x.notice?(x.readable?'已到书架':x.options?'待核对版本':x.available?'可获取':x.want?'已设到书提醒':'仅书目'):
  x.fmt==='wanted'?'仅书目':x.edition?[lang(x.language),x.format,'可获取'].filter(Boolean).join(' · '):x.fmt==='listing'?'待获取正文':x.minutes?x.minutes+' 分钟':x.fmt.toUpperCase();
const percent=x=>x.position?.percent>=100?'已到末页':Math.max(0,Math.min(99,Math.round(x.position?.percent||0)))+'%';
const title=x=>esc(displayTitle(x));
const credit=x=>x.kind==='article'?x.source:x.author||x.source;
const detailInfo=x=>paper(x)?esc([x.source,x.day,label(x)].filter(Boolean).join(' · ')):x.people?.length?esc(label(x)):info(x);
const info=x=>esc([...new Set([credit(x),x.kind==='article'?x.author:'',label(x)].filter(Boolean))].join(' · '));
const readLabel=x=>x.finished?'从头重读':x.position?'继续阅读':'开始阅读';
const heading=(s,right='')=>`<div class="head"><h1>${s}</h1>${right}</div>`;
const sub=(s,right='')=>`<div class="head sub"><h2>${s}</h2>${right}</div>`;
const link=(url,name)=>`<a class="more" href="${esc(readerURL(url))}">${esc(name)}<span aria-hidden="true"> ›</span></a>`;
const lang=value=>({en:'英文',eng:'英文',fr:'法文',de:'德文',es:'西班牙文',ja:'日文'}[value]||value);
const state=x=>x.finished?'已读完':x.position?percent(x):x.favorite?'已收藏':x.want?'想读':!x.ready?'未入库':'';
const moreButton=x=>`<button type="button" data-do="detail" data-id="${x.id}" class="quiet dots" aria-label="${title(x)}的详情与反馈">···</button>`;
const paper=x=>x.kind==='article';
let round=0, discovery, preferences={language:'mixed',following:[]}, followed=[], prefTicket=0;
const showLanguage=x=>preferences.language==='mixed'||(preferences.language==='en'?['en','eng','英文'].includes(x.language):x.language==='中文');
const personLabel=x=>x.people?.map(p=>p.name).join('、')||credit(x);
const seriesTitle=x=>esc(x.series||displayTitle(x));
const prefValues={mixed:'中英',zh:'中文',en:'英文'};
async function updatePreferences(redraw=true){
  if(!window.Shuying.people)return;
  const ticket=++prefTicket;
  try{
    const state=await window.Shuying.people.request('?scope=books');
    if(ticket!==prefTicket||!state.following)return;
    const suggestions=(state.suggestions||[]).filter(w=>w.book);
    const changed=state.language!==preferences.language||JSON.stringify(suggestions)!==JSON.stringify(followed);
    preferences=state;followed=suggestions;
    if(changed&&redraw&&page==='home')repaint()
  }catch{}
}
function openSuggested(x,facts){
  const local=localEdition(x);
  if(local)return detail(local);
  // A discovery card omits the reading position and revision. Never insert
  // one as a readable book if our shelf still predates the search result.
  if(x.ready){
    modal('作品详情','<p class="shelf-check">正在核对书架…</p>');
    const status=panel.querySelector('.shelf-check');
    refresh(false).catch(()=>{}).then(()=>{
      if(!panel.open||!status.isConnected)return;
      if(byId[x.id]?.ready)return detail(byId[x.id]);
      status.textContent='暂时没在书架找到这本书。';
      const retry=document.createElement('button');
      retry.type='button';retry.className='quiet retry-match';retry.textContent='重新核对';
      retry.onclick=()=>openSuggested(x);status.after(retry)
    });
    return
  }
  if(!byId[x.id])byId[x.id]=x;
  previewBook(x,facts)
}
window.Shuying.openBook=openSuggested;
window.addEventListener('sy-follow',()=>updatePreferences());
function bookAbout(x,initial){
  if(!window.Shuying.people)return;
  const lead=panel.querySelector('.summary');
  if(!lead)return;
  const creditBox=document.createElement('div');creditBox.className='book-credits';
  const links=people=>creditBox.replaceChildren(window.Shuying.people.credits(people));
  lead.after(creditBox);links(x.people||[]);
  if(paper(x)){if(!x.people?.length)creditBox.remove();return}
  Promise.resolve(initial||api('/works/'+encodeURIComponent(x.id)+'/about')).then(facts=>{
    if(!lead.isConnected)return;
    if(facts.people?.length)links(facts.people);
    const source=panel.querySelector('.edition-source');
    if(source&&facts.edition?.id===x.id&&facts.edition.url)source.innerHTML=editionCredit(facts.edition);
    if(x.notice&&!x.available&&!x.readable&&!x.options&&(facts.edition?.available||facts.edition?.readable)){
      previewBook({...x,...facts.edition});return
    }
    if(facts.summary)lead.textContent=facts.summary;
    if(facts.score&&facts.count){
      const rating=document.createElement('p');rating.className='public-rating';
      rating.textContent=facts.provider+' '+facts.score.toFixed(1)+' / '+facts.scale+' · '+count(facts.count)+' 人评价';
      const heading=panel.querySelector('.book-heading');
      if(heading)heading.append(rating);else lead.before(rating)
    }
    if(facts.adaptations?.length||facts.publicTitle){
      const links=document.createElement('div');links.className='sy-cross';
      if(facts.adaptations?.length){
        links.append('影视改编');
        for(const film of facts.adaptations){
          const a=document.createElement('a');
          a.href='/cinema?work='+encodeURIComponent(film.key);
          a.textContent=film.title+' · '+film.date+' · '+(film.kind==='tv'?'剧集':'电影');
          links.append(a)
        }
      }else{
        const a=document.createElement('a');
        a.href='/cinema?search=film';a.textContent='搜同名影视';
        a.onclick=e=>{
          if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.defaultPrevented)return;
          try{sessionStorage.setItem('shuying:film-search',facts.publicTitle.slice(0,120))}catch{}
        };
        links.append(a)
      }
      creditBox.after(links)
    }
    if(facts.otherWorks?.length&&window.Shuying.people.moreBooks){
      const others=window.Shuying.people.moreBooks(facts.otherWorks);
      panel.querySelector('[role=status]').before(others)
    }
    if(facts.chapters?.length){
      const chapters=document.createElement('details'),caption=document.createElement('summary');
      chapters.className='series-list';caption.textContent=facts.hasMoreChapters?'选集 · 更多可在找书中查看':'选集 · 共 '+facts.chapters.length+' 集';chapters.append(caption);
      for(const part of facts.chapters){
        const button=document.createElement('button');button.className='sy-credit';
        button.textContent=(x.id===part.id?'✓ ':'')+part.title.split(' · ').at(-1);
        button.onclick=()=>openSuggested(part);chapters.append(button)
      }
      creditBox.after(chapters)
    }
  }).catch(()=>{})
}
function jacket(x){
  return window.Shuying.people?.jacket?.(x).outerHTML||cover(x)
}
function bookHeading(x,meta){
  const label='<h2>'+title(x)+'</h2><small>'+meta+'</small>';
  return paper(x)?label:'<div class="book-banner">'+jacket(x)+'<div class="book-heading">'+label+'</div></div>'
}
function cover(x){
  const tone=(parseInt(x.id.slice(-3),16)||0)%6;
  return `<span class="binding tone-${tone}"><span class="type-cover" aria-hidden="true">${title(x)}</span>
    ${!x.cover?`<span class="imprint" aria-hidden="true">${esc(credit(x))}</span>`:''}${x.cover?
    `<img loading="lazy" alt="" src="${base}/api/v1/works/${x.id}/image">`:''}</span>`
}
root.addEventListener('error',e=>{
  if(e.target.matches?.('.binding img,.front img'))e.target.hidden=true
},true);
function book(x,featured){
  const request=keyById(x.id);
  const note=x.ready?(x.archive==='验收样例'?x.archive:x.finished?'已读完':x.position?percent(x):'可直接读'):
    request?verbs[request.status]:x.edition?[lang(x.language),'可下载'].filter(Boolean).join(' · '):label(x);
  const direct=x.ready&&!x.finished&&x.archive!=='验收样例';
  return `<article class="book"><button class="book-open" data-do="${direct?'read':'detail'}" data-id="${x.id}" title="${esc(x.title)}" aria-label="${title(x)} · ${direct?readLabel(x):esc(note)}">
    ${cover(x)}${x.cover?`<strong>${title(x)}</strong><small>${esc(credit(x))}</small>`:''}
    <span class="note">${esc(note)}</span></button>
    ${featured?skipButton(x):moreButton(x)}</article>`
}
function skipButton(x){
  return action('rate2',x.feedback==='没兴趣'?'撤销反馈':'不感兴趣',x.id,'quiet skip')
}
const covers=(data,featured=false)=>`<div class="covers">${data.map(x=>book(x,featured)).join('')}</div>`;
function row(x){
  return `<button class="row" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">
    ${paper(x)?'':cover(x)}<span class="row-body"><b>${title(x)}</b><small>${x.position?percent(x)+' · ':''}${info(x)}</small></span></button>`
}
function artwork(x,wide=false){
  const fig=x.frontFigure;
  const photo=paper(x)&&fig&&/^[a-f0-9]{32}$/.test(fig.id)&&fig.width>=540&&fig.height>=265
    &&fig.width/fig.height>=1.27&&fig.width/fig.height<=2.25;
  if(!photo&&(!x.cover||!x.ready||paper(x)))return '';
  const src=base+'/api/v1/works/'+encodeURIComponent(x.id)+'/image'+(photo?'?figure='+fig.id:'');
  return `<img class="${photo&&wide?'panorama':'jacket'}" src="${esc(src)}" alt="" decoding="async" ${wide?'':'loading="lazy"'}>`
}
function resumeCard(x){
  const cue=x.chapterName||(x.recall?'…'+Array.from(x.recall).slice(-64).join(''):credit(x));
  const value=Math.max(0,Math.min(100,Number(x.position?.percent)||0));
  return `<div class="resume-tile"><button class="quiet open-feature" data-do="read" data-id="${x.id}">
    ${paper(x)?artwork(x):jacket(x)}<span class="passage-text">
      <strong dir="auto">${title(x)}</strong>
      ${cue?`<span class="fragment" dir="auto">${esc(cue)}</span>`:''}
      <span class="reading-progress"><progress max="100" value="${value}" aria-label="阅读进度"></progress>${esc(percent(x))}</span>
    </span></button><button class="quiet dots" data-do="resume-actions" data-id="${x.id}" aria-label="《${title(x)}》的操作">···</button></div>`
}
function continuing(current){
  const all=current.length>1?link('/shelf?filter=在读','全部在读'):'';
  return `<section class="continue" data-section-id="continue" aria-label="继续读">${sub('继续读',all)}
    <div class="recent-work" data-scroll-id="continue">${current.slice(0,3).map(resumeCard).join('')}</div></section>`
}
function articleDate(x){
  if(!paper(x)||!x.day)return '';
  if(x.day===today)return '今天';
  const [year,month,day]=x.day.split('-');
  if(!Number(month)||!Number(day))return x.day;
  return (year===today?.slice(0,4)?'':year+'年')+Number(month)+'月'+Number(day)+'日'
}
function feature(x){
  const sample=!paper(x), cue=x.passage||x.intro;
  const meta=[articleDate(x),credit(x),x.minutes?x.minutes+' 分钟':''].filter(Boolean).join(' · ');
  return `<section data-section-id="sample" class="lead-tile"><button class="quiet open-feature" data-do="${sample?'sample':'read'}" data-id="${x.id}">
    ${artwork(x,true)}<span class="passage-text"><small>${esc(meta)}</small>
    <strong dir="auto">${title(x)}</strong>
    ${cue&&cue!==x.title?`<span class="fragment" dir="auto">${esc(cue)}</span>`:''}
    <span class="read-now">${sample?'试读一段':'阅读全文'}<span aria-hidden="true">→</span></span></span></button>${moreButton(x)}</section>`
}
function bookPick(x){
  const local=localEdition(x);
  const note=local?'可直接读':x.notice?label(x):x.edition?'可获取':'书目简介';
  const author=personLabel(x);
  return `<button class="quiet suggestion-open" data-do="detail" data-ready="${!!local}" data-id="${local?.id||x.id}">
    ${jacket(x)}<strong dir="auto">${seriesTitle(x)}</strong>
    ${author?`<small>${esc(author)}</small>`:''}<small class="pick-state">${esc(note)}</small></button>`
}
function teaser(x){
  const line=x.intro||x.passage;
  const meta=[articleDate(x),x.source||personLabel(x),x.minutes?x.minutes+' 分钟':''].filter(Boolean).join(' · ');
  return `<article class="suggestion"><button class="quiet story-open" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">
    <span class="snippet"><small>${esc(meta)}</small><strong dir="auto">${title(x)}</strong>
    ${line&&line!==x.title?`<span dir="auto" class="snippet-text">${esc(line)}</span>`:''}</span>${artwork(x)}</button>
    ${moreButton(x)}</article>`
}
function article(x){
  const date=x.day?' · '+articleDate(x):'';
  const intro=x.intro?`<span class="intro" dir="auto">${esc(x.intro)}</span>`:'';
  const category=x.topic&&x.topic!=='其他'?esc(x.topic)+' · ':'';
  return `<article class="story"><button class="headline" data-do="${x.ready?'read':'detail'}" data-id="${x.id}">
    <strong>${title(x)}</strong>${intro}</button>
    <div class="story-line"><small>${category}${info(x)}${esc(date)}${state(x)?' · '+esc(state(x)):''}</small>
    ${skipButton(x)}${moreButton(x)}</div></article>`
}
const stories=data=>`<div class="stories">${data.map(article).join('')}</div>`;
function daily(){
  const chosen=discovery?discovery.map(id=>byId[id]).filter(Boolean):offers;
  const front=frontPage(picks,ranked,0,36,chosen.filter(x=>!keyById(x.id)&&showLanguage(x)),today);
  const current=resumeRows(items);
  const arrivals=arrivalList(items,requests).slice(0,3);
  const used=new Set(current.concat(arrivals).map(x=>localEdition(x)?.id||x.id));
  const suggestions=followed.filter(w=>!used.has(localEdition(w.book)?.id||w.book.id)&&!localEdition(w.book)?.position&&!keyById(w.book.id)).slice(0,3);
  const followRows=suggestions.map(w=>{
    used.add(localEdition(w.book)?.id||w.book.id);
    return '<button class="sy-credit follow-book" data-do="follow-book" data-id="'+esc(w.book.id)+'">'+jacket(w.book)+'<span>'+seriesTitle(w.book)+'<small>'+esc([w.reason,w.book.versionLabel].filter(Boolean).join(' · '))+'</small></span></button>'
  }).join('');
  const arrivalRows=arrivals.map(book=>'<button class="sy-credit follow-book" data-do="preview-book" data-id="'+esc(book.id)+'">'+jacket(book)+'<span>'+seriesTitle(book)+'<small>'+(book.options?'核对版本':book.readable?'可阅读':'可获取')+'</small></span></button>').join('');
  front.books=front.books.filter(x=>showLanguage(x)&&!used.has(localEdition(x)?.id||x.id));
  const headlines=latestArticles(items);
  const sample=current.length?null:front.books.find(x=>x.ready&&!x.dismissed&&!x.image_pages&&['text','epub'].includes(x.fmt));
  const lead=!current.length&&!sample&&headlines[0]?.passage?headlines[0]:null;
  const books=front.books.filter(x=>x.id!==sample?.id);
  const start=round*6%Math.max(books.length,1);
  const pool=books.slice(start).concat(books.slice(0,start));
  if(preferences.language==='mixed'){
    const cn=pool.find(x=>x.versionLabel==='中文'),en=pool.find(x=>x.versionLabel==='英文版');
    if(cn&&en)pool.splice(0,pool.length,cn,en,...pool.filter(x=>x!==cn&&x!==en));
  }
  const menu=`<button type="button" class="quiet pick-options" data-do="pick-options" data-rotate="${books.length>6}" aria-label="推荐选项" aria-haspopup="dialog">···</button>`;
  return `<h1 class="sr-only">阅读</h1><div class="front">
    ${current.length?continuing(current):''}
    ${arrivalRows?`<section data-section-id="arrivals">${sub('到书提醒',link('/shelf?filter=想读','想读'))}${arrivalRows}</section>`:''}
    <section data-section-id="stories">${sub(headlines.length?'最新未读':'文章',link('/articles?topic=全部文章','全部文章'))}
      ${headlines.map(x=>x===lead?feature(x):teaser(x)).join('')}</section>
    ${sample?feature(sample):''}
    <section class="suggestions" data-section-id="books">${sub('发现好书',menu)}
      ${pool.length?`<div class="pick-shelf" data-scroll-id="books">${pool.slice(0,6).map(bookPick).join('')}</div>`:
        `<p class="muted">暂时没有符合语言偏好的新书。${link('/search','找书和漫画')}</p>`}</section>
    ${followRows?`<section data-section-id="following">${sub('关注的人')}${followRows}</section>`:''}
  </div>`
}
function group(data){
  if(!data.length)return '<p class="empty">暂无内容</p>';
  const books=data.filter(x=>!paper(x)), news=data.filter(paper);
  return (books.length?covers(books):'')+(news.length?stories(news):'')
}
function choices(labels,active,op,name){
  const opts=labels.map(v=>`<option ${v===active?'selected':''}>${esc(v)}</option>`).join('');
  return `<select data-filter="${op}" aria-label="${name}">${opts}</select>`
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
  const rows=shelfRows(items), primary=['在读','未读'];
  if(!rows.has(filter))filter=rows.get('在读').length?'在读':'未读';
  const data=rows.get(filter);
  const reading=primary.includes(filter);
  const top=reading?heading('书架',link('/search','找书')):
    heading(filter==='读完'?'读完记录':filter,link('/shelf','返回书架'));
  const controls=reading?`<nav class="shelf-tools" aria-label="书架筛选">
    ${primary.map(name=>`<a href="${pageLink(1,name)}" ${name===filter?'aria-current="page"':''}>${name}</a>`).join('')}
    <a class="past" href="${pageLink(1,'读完')}">读完记录</a></nav>`:'';
  if(data.length)return top+controls+paged(data,18);
  if(!reading)return top+'<p class="empty">'+(filter==='读完'?'读完的作品会留在这里，可以随时重读。':'这里还没有内容。')+'</p>';
  const current=filter==='在读', unread=rows.get('未读').length;
  const browse=current&&unread;
  return top+controls+`<section class="empty-shelf">
    <h2>${current?'暂时没有在读的作品':'还没有未读的书'}</h2>
    <p>${current?'打开一本书或一篇文章，下次从这里继续。':'书和漫画下载完成后会自动出现在这里。'}</p>
    <a class="start-shelf" href="${browse?pageLink(1,'未读'):readerURL('/search')}">${browse?'去看未读':'找书和漫画'}</a>
  </section>`
}
function articles(){
  const articles=items.filter(x=>paper(x)&&x.ready&&!x.archive);
  const topics=[...new Set(articles.map(x=>x.topic).filter(Boolean))];
  const selected=topic==='全部'?'全部文章':topic;
  const data=selected==='推荐'?ranked.filter(paper):
    articles.filter(x=>selected==='全部文章'||x.topic===selected);
  return heading('文章',choices(['全部文章','推荐',...topics],selected,'topic','文章分类'))+
    (data.length?paged(data,10):`<p class="empty">${selected==='全部文章'?'暂时没有文章。':'这一栏暂无文章。'+link('/articles?topic=全部文章','全部文章')}</p>`)
}
let marketView='',marketCategory='',notices=[],shownLocal=new Set();
let requests=[], editions=[], moreEditions=false, lookupSeq=0, orderFlight,orderFailures=0;
let catalogueKind='', catalogueOrigin='', catalogueLanguage='', resolving='', inputTimer, pollTimer;
const formatTime=stamp=>new Date(stamp*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
const verbs={queued:'排队中',working:'获取中',ready:'可以阅读',waiting:'等待资源',choose:'需要选版本',retry:'稍后重试'};
const keyById=id=>requests.find(x=>x.id===id);
function localEdition(d){
  const ready=byId[d.id];
  if(ready?.ready)return ready;
  const job=keyById(d.id);
  if(job?.status==='ready'&&byId[job.work]?.ready)return byId[job.work];
  if(!d.url?.trim())return;
  return items.find(i=>i.ready&&!i.archive&&i.url===d.url)
}
function offer(d,caption='下载'){
  if(d.notice){
    const button=noticeAction(d,byId[d.id],requests);
    return button.op==='requests'?link('/requests',button.text):
      action(button.op,button.text,button.id,button.op==='watch'?'secondary':'')
  }
  if(resolving)return action('choose-edition','选这个版本',d.id,'');
  const req=keyById(d.id);
  const owned=localEdition(d);
  if(owned)return action('read','打开阅读',owned.id,'');
  if(req)return `<a class="order-link" href="${readerURL('/requests')}">${verbs[req.status]} →</a>`;
  return action('order',caption,d.id,'')
}
const count=n=>Number(n).toLocaleString('zh-CN');
function sourceList(){
  const stats=(s,unit)=>[count(s.total)+' '+unit,s.updated?formatTime(s.updated)+' 检查成功':'尚未同步',
    s.failed?[(s.checked?formatTime(s.checked):''),s.updated?'更新未完成，保留原目录':'首次更新未完成'].filter(Boolean).join(' '):''].filter(Boolean).join(' · ');
  const rows=Object.entries(catalogue).map(([k,s])=>`<p>${esc(origins[k])}<br><small>${stats(s,k==='pg'?'个图书版本':k==='wiki'?'篇':'期')} · 中文 ${count(s.zh)}${s.latest?' · 最新收录 '+esc(s.latest):''}</small></p>`).join('');
  const lists=Object.values(market).map(s=>`<p><a target="_blank" rel="noreferrer" href="${esc(s.url)}">${esc(s.name)} ↗</a><br><small>${s.year?esc(s.year)+' 年 · ':''}${stats(s,'本')}</small></p>`).join('');
  return `<h3>能获取的版本</h3>${rows}<p class="muted">点下载后才获取正文。旧资料来自以前的 Book Fetcher。</p>
    <hr><h3>书目信息</h3>${lists}<p class="muted">新书预告可能包含再版，借阅榜按馆方统计。到书提醒只在家里匹配可读版本。</p>
    <hr><h3>文章</h3>${sources.map(s=>`<p>${esc(s.source)}　<small>${esc(s.last_run)} · ${esc(s.result)} · 新增 ${s.articles}</small></p>`).join('')}`
}
function editionRow(d){
  const saved=localEdition(d)||byId[d.id]||d;
  const rank=d.place?`<span class="rank">${String(d.place).padStart(2,'0')}</span>`:'';
  const desc=d.notice?noticeLine(d):[d.subject,d.format,d.issued&&marketView==='recent'?d.issued+' 收录':''].filter(Boolean).join(' · ');
  const meta=[personLabel(d),!d.notice?d.versionLabel||lang(d.language):'',desc].filter(Boolean).join(' · ');
  const origin=['isbn','hk','novels','nonfiction'].includes(d.provider)?d.source:'';
  const status=!marketView&&d.notice?[origin,label({...d,want:saved.want})].filter(Boolean).join(' · '):'';
  return `<article class="edition book-result">
    <div>${rank}<button type="button" class="quiet result-name" data-do="preview-book" data-id="${d.id}">${!query&&!catalogueOrigin&&!resolving&&!catalogueKind?seriesTitle(d):title(d)}</button>
    ${d.shortTitle&&d.shortTitle!==d.title?`<small class="origin-title">${esc(d.title)}</small>`:''}
    <small>${esc(meta)}</small>${d.intro?`<span class="edition-note">${esc(d.intro)}</span>`:''}${status?`<small>${esc(status)}</small>`:''}
    ${d.shorts?action('version','查看同名单篇',d.id,'quiet related-story'):''}</div>
    <div class="offer">${d.series&&!query&&!catalogueOrigin&&!resolving&&!catalogueKind?action("preview-book","选集",d.id,"quiet"):offer(d)}${skipButton(saved)}</div></article>`
}
function drawEditions(){
  const el=$('#editions');if(!el)return;
  const active=!resolving&&Boolean(query.trim());
  const directory=viewFor(marketView)==='available';
  const rows=editions.filter(d=>d.notice||resolving||!shownLocal.size||!shownLocal.has(localEdition(d)?.id));
  const canRequest=active&&directory&&!marketView&&!catalogueLanguage&&!catalogueOrigin&&!moreEditions&&
    !shownLocal.size&&!rows.length&&/[\p{L}\p{N}]/u.test(query);
  const exact=canRequest?`<div class="request-title"><small>没有可下载的版本。家里可以每天按完整书名再查。</small>
    <div class="actions">${action('request-title','按完整书名请求')}</div></div>`:'';
  const status=viewStatus(market,marketView);
  const empty=!directory&&!status?.total?(status?.failed?'暂时连不上这个书源。下一次同步会重试。':'本地还没有这份书目。'):
    resolving?'没有找到可选的版本，请返回下载页重新查找。':'没有符合条件的书。';
  el.innerHTML=(rows.length?'<div class="market">'+rows.map(editionRow).join('')+'</div>':
      notices.length||shownLocal.size||moreEditions||exact?'':`<p class="empty">${esc(empty)}</p>`)+
    (moreEditions?'<div class="actions">'+action('next-editions','显示更多')+'</div>':'')+
    (notices.length?sub('相关书目')+notices.map(editionRow).join(''):'')+exact;
}
async function loadEditions(append=false){
  const tag=++lookupSeq;
  const offset=append?editions.length:0;
  try{
    const body=catalogueArgs({view:marketView,kind:catalogueKind,origin:catalogueOrigin,
      language:catalogueLanguage,category:marketCategory,query,offset,resolving});
    const data=await api('/catalogue',body);
    if(tag!==lookupSeq||page!=='search'||!$('#editions'))return;
    editions=append?[...new Map([...editions,...data.results].map(x=>[x.id,x])).values()]:data.results;
    moreEditions=data.more;
    if(!append)notices=data.notices||[];
    resultAuthors(items.filter(x=>shownLocal.has(x.id)));
    drawEditions()
  }catch(e){
    if(tag===lookupSeq&&$('#editions'))$('#editions').innerHTML='<p class="empty">书目暂时无法加载。'+action('catalogue-reload','重试')+'</p>'
  }
}
function browseControls(){
  if(resolving)return `<div class="shelf-info"><small>请选择需要的版本</small>${link('/requests','返回进度')}</div>`;
  const section=viewFor(marketView);
  const s=viewStatus(market,marketView);
  const tabs=Object.entries(directories).map(([key,name])=>{
    const label=key==='available'&&query.trim()?'综合':name;
    return `<button class="quiet" data-do="directory" data-id="${key}" aria-pressed="${section===key}">${label}</button>`
  }).join('');
  let filters='',note='';
  if(section==='available'){
    const names={'':'全部',book:'书籍',comic:'漫画'};
    const entries=Object.entries(origins).filter(([id])=>!catalogueKind||bookSource(id)===(catalogueKind==='book'));
    const recent=marketView==='recent';
    const sort=choices(['默认排序','最近收录'],recent?'最近收录':'默认排序','edition-sort','排序');
    filters=(recent?'':choices(Object.values(names),names[catalogueKind],'edition-type','类别'))+
      choices(['全部语言','中文','英文'],catalogueLanguage||'全部语言','edition-language','书目语言')+
      (recent?'':choices(['全部来源',...entries.map(([,v])=>v)],origins[catalogueOrigin]||'全部来源','edition-source','书目来源'))+
      (catalogueKind==='comic'||catalogueOrigin&&catalogueOrigin!=='pg'||query.trim()?'':sort);
    if(recent)note='古腾堡电子版收录日期'+(catalogue.pg?.latest?'，最新到 '+catalogue.pg.latest:'')+'。'
  }else if(section==='news'){
    filters=choices(['大陆书讯','台湾出版预告','香港新增馆藏'],{mainland:'大陆书讯',hk:'香港新增馆藏',isbn:'台湾出版预告'}[marketView],'news-type','书讯类型');
    if(marketView==='isbn')filters+=choices(isbnCategories,marketCategory||'全部题材','category','题材');
    if(marketView==='mainland')filters+=choices(mainlandCategories,marketCategory||'全部题材','category','题材');
    note=marketView==='mainland'?'按书讯发布日期排列，含图书馆新入藏的旧作。':
      marketView==='hk'?'香港公共图书馆近期新增的中文小说。':'台湾出版预告，含再版。预计出版时间可能有变。'
  }else{
    filters=choices(['小说','非小说'],marketView==='nonfiction'?'非小说':'小说','chart-type','榜单分类');
    note='香港公共图书馆'+(s?.year?' '+s.year+' 年':'')+'中文借阅榜。'
  }
  if(s?.failed&&s.total)note+=marketView==='mainland'?' 部分来源未更新。':' 上次同步未成功，显示之前的书目。';
  return `<div class="market-nav"><div role="group" aria-label="浏览书目">${tabs}</div>${action('sources','来源','','quiet')}</div>
    <div class="filters">${filters}</div>${note?`<small class="market-info">${esc(note)}</small>`:''}`
}
function search(){
  return window.Shuying.scopes('book').outerHTML+`<form id="find"><input id="query" type="search" maxlength="60" aria-label="书名、作者、文章或关键词" placeholder="书名、作者或关键词" value="${esc(query)}"><button>搜索</button></form>
    <section id="matches"></section>`
}
function resultAuthors(data){
  const box=$('#search-authors');
  if(!box||resolving||!window.Shuying.people)return;
  box.replaceChildren();
  const compact=s=>(s||'').normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
  const term=compact(query);
  if(!term)return;
  const matches=new Map();
  for(const x of [...data,...editions,...notices]){
    for(const p of x.people||[]){
      if(compact(p.name).includes(term)&&!matches.has(p.key))matches.set(p.key,p);
    }
  }
  if(matches.size)box.append(window.Shuying.people.credits([...matches.values()].slice(0,3)));
}
function results(){
  const el=$('#matches');if(!el)return;
  // Choosing an edition belongs to one pending request. Only mount the
  // independent description form once the reader leaves that selection.
  if(!resolving&&!$('.sy-clues'))window.Shuying.people?.clueSearch?.($('#find'),el,null,()=>location.reload());
  const clean=t=>String(t).normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
  const q=clean(query);
  const data=q&&!resolving&&viewFor(marketView)==='available'?items.filter(x=>x.archive!=='验收样例'&&!x.edition&&!x.notice&&
    (!catalogueKind||x.kind===catalogueKind)&&(clean([x.title,x.shortTitle,x.author,x.topic,x.source,x.excerpt].join(' ')).includes(q)||external.includes(x.id))):[];
  const home=data.filter(x=>x.ready), extras=data.filter(x=>!x.ready);
  shownLocal=new Set(home.map(x=>x.id));
  el.innerHTML='<div id="search-authors"></div>'+(home.length?sub('可直接读')+group(home):'')+browseControls()+
    '<section id="editions"><p class="muted">正在查本地目录…</p></section>'+
    (q&&!resolving&&viewFor(marketView)==='available'?`<div class="actions">${action('lookup','查公开书目')}${action('wish','记为想读')}${action('import','导入文件')}</div>
        <p class="muted">点「查公开书目」才会把搜索词发给维基文库和 Open Library。书目信息不代表有可下载的版本。${esc(notice)}</p>`:'')+
    (extras.length?sub('相关书目')+group(extras):'');
  editions=[];notices=[];moreEditions=false;
  resultAuthors(data);
  clearTimeout(inputTimer);lookupSeq++;inputTimer=setTimeout(loadEditions,query?140:0)
}
const occupied=()=>panel.open||!!document.querySelector('dialog[open]')||document.body.classList.contains('reading');
function repaint(){
  if(signedOut)return;
  if(document.hidden||occupied()){dirty=true;return}
  if(page==='search'){if(editions.length||notices.length)drawEditions();return}
  if(window.Shuying.preserve)window.Shuying.preserve(root,draw);
  else draw();
}
function scheduleOrders(){
  window.clearTimeout(pollTimer);
  if(signedOut||document.hidden||occupied()||!window.navigator.onLine)return;
  const active=requests.some(r=>['working','queued'].includes(r.status));
  if(!orderFailures&&!requests.some(r=>r.status!=='ready'))return;
  const wait=orderFailures?Math.min(120000,5000*2**Math.min(5,orderFailures-1)):active?4000:60000;
  pollTimer=window.setTimeout(()=>updateOrders().catch(()=>{}),wait)
}
function updateOrders(){
  if(orderFlight)return orderFlight;
  window.clearTimeout(pollTimer);
  if(signedOut||document.hidden||occupied()||!window.navigator.onLine)return Promise.resolve();
  orderFlight=readOrders().catch(e=>{orderFailures++;throw e}).finally(()=>{
    orderFlight=null;scheduleOrders();
  });
  return orderFlight;
}
async function readOrders(){
  const data=await api('/requests');
  if(signedOut||!Array.isArray(data.requests))return;
  orderFailures=0;
  const before=JSON.stringify(requests.map(r=>[r.id,r.status,r.work]));
  requests=data.requests;
  if(JSON.stringify(requests.map(r=>[r.id,r.status,r.work]))===before)return;
  if(requests.some(r=>r.status==='ready'&&!byId[r.work]?.ready))await refresh(false);
  if(['home','shelf','search'].includes(page))repaint();
}
async function requestEdition(body){
  await api('/requests',body);
  panel.close();
  location.assign(readerURL('/requests'))
}
const views={'/':daily,'/articles':articles,'/shelf':shelf,'/search':search};
function visit(href){
  if(href==='/requests'){location.assign(readerURL(href));return}
  history.pushState(null,'',readerURL(href));
  navigate()
}
function navigate(){
  if(document.body.classList.contains('reading'))return;
  panel.close();draw();window.scrollTo(0,0);
  updateOrders().catch(()=>{});
  if(page==='home')updatePreferences();
  updates?.wake();
}
function draw(){
  if(signedOut)return;
  dirty=false;
  const path=readerPath(localPath(location.pathname),location.hash);
  if(location.hash)history.replaceState(null,'',readerURL(path));
  page=path==='/'?'home':path.startsWith('/weekly')?'week':path.slice(1);
  if(page!=='search'){resolving='';lookupSeq++;clearTimeout(inputTimer)}
  const params=new URLSearchParams(location.search);
  filter=params.get('filter')||'全部';topic=params.get('topic')||'全部';
  document.title=pages[path]+' · 若呓书影';
  root.dataset.view=page;
  const reading=$('#mast a[data-view="reading"]');
  if(page==='search')reading.removeAttribute('aria-current');
  else reading.setAttribute('aria-current','page');
  document.querySelectorAll('.masthead nav a,#open-search').forEach(a=>{
    if(a.pathname===base+path||(a.pathname===base+'/weekly'&&page==='week'))a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current')
  });
  if(page==='week'&&weekly){
    root.innerHTML=weeklyPage();mountWeek(root,weekly,items,row,esc);return
  }
  root.innerHTML=(views[path]||daily)();
  if(page==='search')results()
}
function modal(heading,content){
  panel.setAttribute('aria-label',heading);
  panel.innerHTML=`<div class="head"><span class="eyebrow">${esc(heading)}</span>${action('close','关闭','','quiet')}</div>${content}<p role="status" class="muted"></p>`;
  if(!panel.open)panel.showModal();panel.scrollTop=0;
}
function editionCredit(x){
  const name=esc(x.source);
  const link=/^https?:\/\//.test(x.url||'')?`<a target="_blank" rel="noreferrer" href="${esc(x.url)}">${name} ↗</a>`:name;
  return link+(x.firstSeen?' · 本站首次收录 '+esc(x.firstSeen):'')
}
function previewBook(x,facts){
  const saved=localEdition(x)||byId[x.id]||x;
  const meta=x.notice?noticeLine(x):[x.subject,lang(x.language),x.format].filter(Boolean).join(' · ');
  const version=x.available||saved.available;
  const choices=x.options||saved.options;
  const shorts=x.shorts||saved.shorts||[];
  const note=x.notice?(choices?'找到同名书，请核对作者和版本。':version?'找到了同名同作者的中文版本。请先核对版本。':
      x.readable||saved.readable?'书架上有同名同作者的书。':shorts.length?
      (saved.want?'已设整书提醒，读单篇不影响提醒。':'目前只有同名单篇，整本书可以设到书提醒。'):
      saved.want?'已设到书提醒。找到版本时会在阅读页提示。':
      '目前只有书目。设提醒后，找到匹配版本时会在阅读页提示。'):
      x.intro||'下载并校验完成后，就能在书架打开。';
  const choice=choices?'':version&&!x.readable&&!saved.readable?offer(version):offer(x);
  const source=!x.url&&saved.id===x.id&&saved.url?saved:x;
  const creditLink=source.url||source.source?`<hr><small class="edition-source">${editionCredit(source)}</small>`:'';
  modal(x.notice?'书目信息':x.kind==='comic'?'漫画':'书籍版本',`${bookHeading(x,esc([x.people?.length?'':x.author,meta].filter(Boolean).join(' · ')))}
    ${x.isbn?`<p><small>ISBN　${esc(x.isbn)}</small></p>`:''}
    <p class="summary">${esc(note)}</p>
    ${shorts.map(v=>`<p>${esc([v.title,v.author,v.source,v.format].filter(Boolean).join(' · '))} ${v.readable?action('read','阅读单篇',v.id):offer(v,'下载单篇')}</p>`).join('')}
    ${(choices||(version?[version]:[])).map(v=>`<p>${esc([v.title,v.author,v.source,v.format].filter(Boolean).join(' · '))} ${choices?(v.readable?action('read','打开阅读',v.id):offer(v)):''}</p>`).join('')}
    <div class="actions">${choice}${skipButton(saved)}
    ${x.notice&&saved.want&&(version||x.readable)?action('watch','取消提醒',x.id,'quiet'):''}
    ${x.requestable&&!version&&!x.readable?action('order-work','请求自动下载',x.id,'secondary'):''}</div>
    ${creditLink}`)
  bookAbout(x,facts);
}
async function bookRating(x,box){
  const path='/works/'+encodeURIComponent(x.id)+'/rating';
  let entry;
  async function read(){entry=await api(path);return entry.local}
  try{
    const initial=await read();
    if(!box.isConnected)return;
    const menu=panel.querySelector('.rating-options');
    window.Shuying.rating(box,{initial,read,
      async save(fields){
        const {stars,review}=entry.local;
        entry=await api(path,{stamp:entry.stamp,stars:fields.stars??stars,review:fields.review??review});
        refresh().then(repaint).catch(()=>warn('已保存，书架稍后刷新'));
        return entry.local;
      },
      menu(value,send,clear){
        menu.replaceChildren();
        const link=window.Shuying.douban(entry.subject,true);
        if(clear)menu.append(clear);
        if(link)menu.append(link);
      }
    });
  }catch(e){if(box.isConnected)box.textContent=e.message}
}
function detail(x){
  if(x.notice)return previewBook(x);
  const feedback=['喜欢','有收获','不感兴趣','太啰嗦','不喜欢文风'];
  const source=x.url?`<a target="_blank" rel="noopener noreferrer" href="${esc(x.url)}">查看来源 ↗</a>`:'';
  const full=displayTitle(x)===x.title?'':`<details><summary>完整书名</summary><p class="original-title">${esc(x.title)}</p></details>`;
  modal([kinds[x.kind],x.topic].filter(Boolean).join(' · '),`${bookHeading(x,detailInfo(x))}
    <p class="summary">${esc(x.intro||x.excerpt||(x.fmt==='pdf'?'PDF 原文件，可直接翻页阅读。':x.image_pages?'图版书，可直接翻页。':x.fmt==='wanted'?'只有书目信息。可以提交找书请求，找到后才会入库。':!x.ready?'获取成功后，正文会出现在书架上。':''))}</p>
    <div class="actions">${x.ready?action(x.finished?'review':'read',x.finished?'再读一次':readLabel(x),x.id,''):keyById(x.id)?link('/requests',verbs[keyById(x.id).status]||'查看进度'):action('order-work','获取',x.id,'')}
    ${!x.ready&&!x.want&&!x.finished&&!keyById(x.id)?action('want','想读',x.id,'quiet'):''}</div>
    ${x.ready&&x.position&&!x.finished?'<small>'+esc(percent(x))+'</small>':''}
    ${['book','comic'].includes(x.kind)&&!x.edition?'<div class="book-rating"></div>':''}
    <details class="reading-more sy-more"><summary>更多</summary>
    <div class="actions meta-actions sy-choices">
    ${x.want?action('want','取消想读',x.id,'quiet'):''}${action('favorite',x.favorite?'取消收藏':'收藏',x.id,'quiet')}
    ${x.ready?action('finished',x.finished?'撤销读完':'标为读完',x.id,'quiet'):''}
    ${x.ready&&x.position&&!x.finished?action('hideResume',x.resumeHidden?'恢复继续阅读':'移出继续阅读',x.id,'quiet')+action('unread','移回未读',x.id,'quiet'):''}
    ${x.finished&&x.ready?action('read','从头重读',x.id,'quiet'):''}
    ${x.fmt==='epub'?action('sample',x.image_pages?'试读图版':'试读一节',x.id,'quiet'):''}
    <div class="rating-options"></div>
    ${x.kind!=='article'?action('rate2',x.feedback==='没兴趣'?'恢复推荐':'少推荐类似内容',x.id,'quiet'):''}</div>
    ${full}
    ${x.kind==='article'||(x.feedback&&x.feedback!=='没兴趣')?'<details class="reading-choices"><summary>推荐偏好</summary><div class="actions opinions">'+feedback.map((v,i)=>action('rate'+i,v,x.id,'quiet'+(x.feedback===ratings[i]?' chosen':''))).join('')+'</div></details>':''}</details>
    <hr><small>${esc(x.source)}　${esc(x.day)}　${source}</small>`)
  bookAbout(x);
  const box=panel.querySelector('.book-rating');if(box)bookRating(x,box);
}
const ratings=['喜欢','收获','没兴趣','太啰嗦','不喜欢文风'];
function elInEditions(id){
  return $('#editions')&&[...editions,...notices].some(d=>d.id===id||localEdition(d)?.id===id)
}
async function rate(id,value,undo=false){
  const old=byId[id]?.feedback||'';
  await api('/works/'+id+'/state',{feedback:value});
  panel.close();round=0;
  await refresh();
  if(page==='search'&&elInEditions(id)){
    if(!editions.length&&!query.trim()&&moreEditions)await loadEditions();
    else drawEditions()
  }
  else draw();
  const current=byId[id];
  if(!$('#reader').hidden){
    for(const b of document.querySelectorAll('#reader button[data-do^="rate"]')){
      b.setAttribute('aria-pressed',String(ratings[Number(b.dataset.do.slice(-1))]===current.feedback))
    }
  }
  const message=undo?'已撤销':!value?'已取消反馈':['没兴趣','太啰嗦','不喜欢文风'].includes(value)?'以后少推荐类似内容':'已更新推荐';
  warn(message,undo?null:()=>rate(id,old,true))
}
async function changeProgress(id,action,rev){
  const reply=await api('/works/'+id+'/state',{action,rev});
  await refresh();draw();
  if(action==='finish')finishedNotice(id,reply.rev);
  else warn(action==='undo'?'已撤销读完':'已移回未读');
}
function finishedNotice(id,rev){
  warn('已放入读完记录',()=>changeProgress(id,'undo',rev))
}
async function setResume(id,rev,hidden){
  await api('/works/'+id+'/state',{action:hidden?'hideResume':'showResume',rev});
  if(panel.open)panel.close();
  await refresh();draw();
  if(hidden)warn('已从继续读移除，书架保留进度',()=>setResume(id,rev,false));
  else warn('已恢复到继续读')
}
let opening=false;
async function openWork(id,preview=false,review=false){
  if(opening||!$('#reader').hidden)return;
  const book=Object.hasOwn(byId,id)&&byId[id];
  if(!book||(!preview&&!book.ready))return warn('请刷新书架，核对这本书是否已就绪');
  opening=true;
  const url=location.href;
  try{
    // Fetch the last known text unit and current revision concurrently.
    // A new position on another screen always wins. Never cache a whole book.
    const unit=book.position?.unit;
    const pending=!preview&&!review&&!book.finished&&book.position?.mode==='text'&&Number.isInteger(unit)
      ?api('/works/'+id+'/read?unit='+unit).catch(()=>null):null;
    const place=preview?{}:await api('/works/'+id+'/place');
    if(location.href!==url)return;
    if(!preview&&!review&&place.resumeHidden&&!place.finished){
      await api('/works/'+id+'/state',{action:'showResume',rev:place.rev});
      place.resumeHidden=false
    }
    if(review&&!place.finished){await refresh();draw();panel.close();return warn('阅读状态已更新，请重新打开')}
    if(!preview&&!review&&place.finished){
      if(!book.finished||!panel.open||!panel.querySelector('[data-do="read"]')){
        await refresh();draw();detail(byId[id]);return
      }
      const result=await api('/works/'+id+'/state',{action:'restart',rev:place.rev});
      Object.assign(place,{finished:false,position:null,rev:result.rev})
    }
    if(location.href!==url)return;
    panel.close();
    const before=window.scrollY;
    const warm=pending&&place.position?.mode==='text'&&place.position.unit===unit?{unit,pending}:null;
    await openReader({...book,...place,review,warm,title:displayTitle(book)},preview,api,warn,async completed=>{
      try{
        await refresh();
        if(location.href!==url)return;
        draw();scheduleOrders();
        const entry=[...root.querySelectorAll('[data-do=read]')].find(b=>b.dataset.id===id);
        entry?.focus({preventScroll:true});
        window.scrollTo(0,before);
        if(completed)finishedNotice(id,completed.rev)
      }catch{warn('书架未能刷新，请稍后重试')}
    })
  }finally{opening=false}
}
async function handle(el){
  const {do:op,id}=el.dataset,x=byId[id];
  if(op==='follow-book'){const work=followed.find(w=>w.book.id===id);if(work)openSuggested(work.book);return}
  if(op==='resume-actions')return modal('继续读',`<div class="sy-list">
    ${action('detail','详情与反馈',id,'quiet')}${action('hideResume','移出继续读',id,'quiet remove-resume')}</div>
    <small>移出后，书架仍然保留阅读进度。</small>`);
  if(op==='pick-options'){
    const language=Object.entries(prefValues).map(([id,name])=>
      `<button class="quiet" data-do="pref" data-id="${id}" aria-pressed="${id===preferences.language}">${name}${id===preferences.language?' ✓':''}</button>`).join('');
    return modal('推荐选项',`<div class="sy-list">${el.dataset.rotate==='true'?action('rotate','换一组','','quiet'):''}${link('/search','找书和漫画')}</div>
      <h3>推荐书目语言</h3><div class="sy-list">${language}</div>`)
  }
  if(op==='pref'){
    if(id===preferences.language){panel.close();return}
    el.disabled=true;
    try{
      const state=await window.Shuying.people.request();
      ++prefTicket;
      preferences=await window.Shuying.people.request('',{revision:state.revision,language:id});
      followed=[];round=0;panel.close();repaint();updatePreferences()
    }catch(e){warn(e.message);updatePreferences()}finally{el.disabled=false}
    return
  }
  if(op==='rotate'){
    round++;panel.close();repaint();
    if($('.pick-shelf'))$('.pick-shelf').scrollLeft=0;
    $('.pick-options')?.focus({preventScroll:true});
    return
  }
  if(op==='preview-book'||op==='version'){
    const book=[...editions,...notices].find(d=>d.id===id)||x;
    if(book)previewBook(book);
    return
  }
  if(op==='watch'){
    const want=!x?.want;
    await api('/works/'+id+'/state',{want});
    panel.close();await refresh();
    if(page==='search')drawEditions();else draw();
    warn(want?'已加入想读。有书时在阅读页提醒。':'已取消到书提醒');
    return
  }
  if(op==='requests')return visit('/requests');
  if(op==='directory'||op==='news-type'||op==='chart-type'||op==='edition-sort'){
    if(op==='directory')marketView={available:'',news:'mainland',popular:'novels'}[id];
    if(op==='news-type')marketView={'大陆书讯':'mainland','香港新增馆藏':'hk','台湾出版预告':'isbn'}[id];
    if(op==='chart-type')marketView=id==='非小说'?'nonfiction':'novels';
    if(op==='edition-sort')marketView=id==='最近收录'?'recent':'';
    catalogueOrigin=catalogueKind=marketCategory='';
    if(op!=='edition-sort')catalogueLanguage='';
    results();
    if(op==='directory')document.querySelector('.market-nav [aria-pressed=true]')?.focus({preventScroll:true});
    return
  }
  if(op==='category'){marketCategory=id==='全部题材'?'':id;return results()}
  if(op==='order')return requestEdition({edition:id});
  if(op==='choose-edition'&&page==='search'&&resolving)return requestEdition({edition:id,resolves:resolving});
  if(op==='order-work')return requestEdition(x.edition?{edition:id}:{work:id});
  if(op==='request-title'){
    const title=query.trim();
    modal('请求下载',`<h2>《${esc(title)}》</h2><p>家里的服务每天再查。找到唯一匹配版本时自动下载，同名版本由你选。可在「进度」取消。</p>
      <div class="actions">${catalogueKind!=='comic'?action('title-book','按书名请求',title):''}${catalogueKind!=='book'?action('title-comic','按漫画名请求',title):''}</div>`);
    return
  }
  if(op==='title-book'||op==='title-comic')return requestEdition({title:id,kind:op==='title-book'?'book':'comic'});
  if(op==='edition-type'){resolving='';catalogueKind={'全部':'','书籍':'book','漫画':'comic'}[id];catalogueOrigin='';return results()}
  if(op==='edition-source'){catalogueOrigin=Object.keys(origins).find(k=>origins[k]===id)||'';return results()}
  if(op==='edition-language'){catalogueLanguage=id==='全部语言'?'':id;return results()}
  if(op==='next-editions'||op==='catalogue-reload')return loadEditions(op==='next-editions');
  if(op==='close')return panel.close();
  if(op==='options')return modal('更多',$('#options').innerHTML);
  if(op==='sources')return modal('内容来源',sourceList());
  if(op==='hideResume')return setResume(id,x.rev||0,!x.resumeHidden);
  if(op==='detail')return detail(x);
  if(op==='import')return $('#pick').click();
  if(op==='filter')return visit(pageLink(1,id,'全部'));
  if(op==='topic')return visit(pageLink(1,'全部',id));
  if(op==='read'||op==='sample'||op==='review')return openWork(id,op==='sample',op==='review');
  if(op==='lookup'||op==='wish'){
    const q=query.trim();if(!q)return;
    const data=await api(op==='lookup'?'/lookup':'/want',op==='lookup'?{q}:{q,kind:catalogueKind||'book'});
    if(q!==query.trim())return;
    external=data.ids||[data.id];notice=op==='wish'?'已加入想读，找到版本时会在阅读页提醒。':data.failed?'部分来源连接失败':'已查公开书目';
    if(op==='wish')warn(notice);
    await refresh();return results()
  }
  if(op.startsWith('rate')){
    const val=ratings[Number(op.slice(-1))];
    return rate(id,x?.feedback===val?'':val)
  }
  if(op==='finished'||op==='unread'){
    if(op==='unread'&&!window.confirm('移回未读会重置进度，书签和原文保留。'))return;
    panel.close();
    return changeProgress(id,op==='unread'?'unread':x.finished?'undo':'finish',x.rev||0)
  }
  if(['favorite','want'].includes(op)){
    await api('/works/'+id+'/state',{[op]:!x[op]});
    await refresh();draw();detail(byId[id])
  }
}
document.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-do]');if(!b)return;
  b.disabled=true;const saved=['order','choose-edition','order-work','lookup'].includes(b.dataset.do)?b.textContent:null;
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
root.addEventListener('change',e=>{
  const op=e.target.dataset.filter;
  if(op)handle({dataset:{do:op,id:e.target.value}}).catch(err=>warn(err.message))
});
root.addEventListener('input',e=>{
  if(e.target.id!=='query')return;
  if(resolving)catalogueKind='';
  if(marketView==='recent'||(!query.trim()&&e.target.value.trim()))marketView='';
  resolving='';query=e.target.value;notice='';external=[];results()
});
root.addEventListener('submit',e=>{e.preventDefault();$('#query')?.blur();results()});
document.addEventListener('click',e=>{
  const a=e.target.closest('a[href]');
  if(!a||a.target||a.hasAttribute('download')||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
  if(a.origin!==location.origin||!a.pathname.startsWith(base+'/')||!Object.hasOwn(pages,localPath(a.pathname)))return;
  e.preventDefault();visit(a.pathname+a.search)
});
window.addEventListener('popstate',navigate);
function resumePage(){
  if(signedOut||document.hidden||occupied())return;
  if(dirty)repaint();
  scheduleOrders();
}
document.addEventListener('visibilitychange',()=>{
  if(document.hidden)window.clearTimeout(pollTimer);
  else resumePage();
});
document.addEventListener('close',resumePage,true);
window.addEventListener('offline',()=>window.clearTimeout(pollTimer));
async function start(){
  const params=new URLSearchParams(location.search);
  const id=params.get('open'), resolve=params.get('resolve');
  let searchTerm='';
  try{
    searchTerm=sessionStorage.getItem('shuying:book-search')||'';
    sessionStorage.removeItem('shuying:book-search')
  }catch{}
  const path=restorePath();
  if(path==='/requests'){location.replace(readerURL(path));return}
  history.replaceState(null,'',readerURL(path));
  // Unblock the latest readable item without caching any private page on disk.
  if(path==='/')api('/continue?detail=true').then(({item})=>{
    if(signedOut||loaded||!item?.ready||!item.position||!item.fmt||location.pathname!==base+'/')return;
    byId[item.id]=item;
    root.dataset.view='home';
    root.innerHTML='<div class="front">'+continuing([item])+'</div>';
  }).catch(()=>{});
  if(searchTerm&&path==='/search')query=searchTerm.trim().slice(0,60);
  async function read(){
    const oldWeek=weekly?.week;
    let changed;
    try{changed=await refresh(false)}catch(e){
      if(!signedOut&&!loaded&&!root.querySelector('.continue'))
        root.innerHTML='<p class="empty">书架暂时无法加载，网络恢复后会自动重试。</p>';
      throw e;
    }
    if(signedOut)return;
    const first=!loaded;loaded=true;
    // The initial URL has already been consumed. Keep its edition until
    // the tab is visible, unless navigation has taken over in the meantime.
    if(first&&params.get('edition')&&document.hidden){
      await new Promise(done=>document.addEventListener('visibilitychange',done,{once:true}));
      if(signedOut||page)return
    }
    // Resolve the request before mounting either search form. A user who
    // navigates while the order is in flight already owns the new page.
    if(first&&resolve&&path==='/search'&&!params.get('edition')&&!page){
      root.innerHTML='<p class="muted">正在核对可选版本…</p>';
      await updateOrders().catch(()=>{});
      if(signedOut||page)return;
      const job=keyById(resolve);
      if(job?.status==='choose'){
        resolving=job.id;query=job.title;catalogueKind=job.kind
      }else warn('暂时无法选版本，请回到进度页核对');
      repaint();return
    }
    if(first||changed&&(page!=='week'||oldWeek!==weekly?.week))repaint();
    if(document.hidden||occupied())return false;
    updateOrders().catch(()=>{});
    if(page==='home')updatePreferences();
    if(first&&location.pathname===base+path.split('?')[0])await deepLink();
  }
  updates=window.Shuying.refreshLoop?.({read,ready:()=>loaded||!!root.querySelector('.continue'),paused:occupied});
  if(updates)return updates.run(true);
  return read();

  async function deepLink(){
    const selected=params.get('edition');
    if(selected&&/^[a-zA-Z0-9_-]{1,100}$/.test(selected)){
      if(byId[selected])openSuggested(byId[selected]);
      else try{
        const facts=await api('/works/'+selected+'/about');
        if(facts.edition?.id!==selected)throw Error('这个版本暂时不可用');
        if(location.pathname===base+path&&!occupied())openSuggested(facts.edition,facts)
      }catch(e){
        if(!signedOut&&location.pathname===base+path&&!occupied()){
          if(searchTerm){query=searchTerm.trim().slice(0,60);visit('/search');warn('这个版本暂时不可用，已按书名查找')}
          else warn(e.message)
        }
      }
    }else if(id&&path.startsWith('/shelf')){
      await openWork(id).catch(e=>warn(e.message))
    }
  }
}
start().catch(()=>{if(!loaded&&!signedOut&&!root.querySelector('.continue'))root.innerHTML='<p class="empty">无法读取书架，<a href="'+readerURL('/')+'">重新连接</a></p>'});
