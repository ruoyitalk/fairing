import {labs,mountLab} from './lab.js';

// These are optional public references. Nothing is fetched while browsing at home.
const stories={
  time:['四天工作制，腾出的那一天给了谁？','英国的试验里，有些公司让所有人一起休息，有些让团队轮流休。工作怎样交接，改变了大家用这一天的方式。','剑桥大学','https://www.cam.ac.uk/stories/fourdayweek'],
  road:['导航带来的车流，堵住了谁的家门？','美国小镇利奥尼亚的居民一度连自家车都很难倒出来。小镇限制穿行之后，通勤者、邻镇和本地商家都有话说。','NPR','https://www.wfae.org/2018-05-08/new-jersey-town-restricts-streets-from-commuters-to-stop-waze-traffic-nightmare'],
  life:['一眼看出它在走，靠的是什么？','理查德·盖伊在观察不断演化的方格时发现了滑翔机。把每一轮拆开看，移动的其实是图案。','LifeWiki','https://conwaylife.com/wiki/Glider'],
  vote:['每个人都知道自己想要什么，集体却能绕圈','多数人可以同时更喜欢甲胜过乙、乙胜过丙、丙胜过甲。主持人决定哪两项先表决时，也可能决定结果。','斯坦福哲学百科','https://plato.stanford.edu/archives/sum2012/entries/voting-methods/']
};
const external='target="_blank" rel="noopener noreferrer"';
const prefKey='reading:film-edition';

function positions(weekly){
  let saved;
  try{saved=JSON.parse(localStorage.getItem(prefKey))}catch{}
  return weekly.films.map(({choices},i)=>{
    const n=saved?.week===weekly.week && saved.index?.[i];
    return Number.isInteger(n)&&n>=0&&n<choices.length?n:0;
  });
}

export function weeklyPage(weekly,films){
  const head=`<div class="head supplement"><h1>每周副刊</h1><small>${weekly.week.replaceAll('-','.')} 起</small></div>
    <nav class="sections" aria-label="副刊栏目">
      <a href="/weekly" ${films?'':'aria-current="page"'}>互动专题</a>
      <a href="/weekly/films" ${films?'aria-current="page"':''}>本周片单</a>
    </nav>`;
  if(films)return head+`<div class="film-label"><small>每周一更新 · 5 部影视</small>
    <a id="film-home" ${external}>Seerr 选片 ↗</a></div>
    <div id="films"></div><small>TMDb 评分采自 2026 年 12 月 14 日。换片仅在本机保留一周。</small>`;
  return head+`<div id="week-switch" class="filters" role="group" aria-label="选择实验"></div>
    <section class="week-spread"><div id="week-lab"></div><aside class="week-notes" id="week-notes"></aside></section>`;
}

function filmList(root,weekly,esc){
  const el=s=>root.querySelector(s), index=positions(weekly);
  const seerr=weekly.seerr;
  el('#film-home').href=seerr;
  function film(i){
    const {theme,choices}=weekly.films[i],f=choices[index[i]];
    return `<a class="film-open" href="${seerr}/${esc(f.path)}" ${external}>
      <span class="eyebrow">${esc(theme)} · ${f.path.startsWith('tv/')?'剧集':'电影'} · ${Number(f.score).toFixed(1)} 分</span>
      <h3>${esc(f.title)} ↗</h3><span>${esc(f.reason)}</span></a>
      <button class="secondary" type="button" aria-label="换一部${esc(theme)}">换一部</button>`;
  }
  const films=el('#films');
  weekly.films.forEach((_,i)=>{
    const area=document.createElement('article');
    area.className='film-item';area.innerHTML=film(i);
    area.onclick=e=>{
      if(!e.target.closest('button'))return;
      index[i]=(index[i]+1)%weekly.films[i].choices.length;
      area.innerHTML=film(i);
      area.querySelector('button').focus({preventScroll:true});
      try{localStorage.setItem(prefKey,JSON.stringify({week:weekly.week,index}))}catch{}
    };
    films.appendChild(area);
  });
}

export function mountWeek(root,weekly,articles,row,esc,films){
  if(films)return filmList(root,weekly,esc);
  const el=s=>root.querySelector(s);
  const switches=el('#week-switch');
  const keys=[weekly.lab,...Object.keys(labs).filter(key=>key!==weekly.lab)];
  for(const key of keys){
    const b=document.createElement('button');
    b.type='button';b.textContent=(key===weekly.lab?'本周 · ':'')+labs[key][0];
    b.dataset.lab=key;b.onclick=()=>show(key);switches.appendChild(b);
  }
  function show(key){
    for(const b of switches.children){
      const selected=b.dataset.lab===key;
      b.className='quiet';
      b.setAttribute('aria-pressed',String(selected));
    }
    mountLab(el('#week-lab'),key);
    const [title,summary,label,href]=stories[key];
    const related={time:/工时|四天工作|自动化|加班|工作制|生产力|工作时间|工作效率|职场/,
      road:/通勤|交通|地铁|拥堵|网约车|高峰期|公交/,
      vote:/选举|投票|表决|集体决策|社区治理|公共决策/,
      life:/人工生命|仿生|机器人|演化|涌现|元胞自动机/}[key];
    const match=articles.find(x=>x.kind==='article'&&x.suggestible&&related.test(x.title+' '+x.excerpt));
    el('#week-notes').innerHTML=`<article><span class="eyebrow">相关阅读</span><h3>${title}</h3>
      <p>${summary}</p><a class="note-origin" href="${href}" ${external}>${label} · 英文原文 ↗</a>
      ${match?'<h4>站内文章</h4>'+row(match):''}</article>
      <a class="note-origin" href="/api/v1/labs/${key}/download" download>下载这个实验（HTML）</a>`;
  }
  show(weekly.lab);
}
