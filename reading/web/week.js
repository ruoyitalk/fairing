import {labs,mountLab} from './lab.js';

// These are optional public references. Nothing is fetched while browsing at home.
const stories={
  time:['四天工作制，腾出的那一天给了谁？','英国的试验里，有些公司让所有人一起休息，有些让团队轮流休。工作怎样交接，改变了大家用这一天的方式。','剑桥大学','https://www.cam.ac.uk/stories/fourdayweek'],
  road:['导航带来的车流，堵住了谁的家门？','美国小镇利奥尼亚的居民一度连自家车都很难倒出来。小镇限制穿行之后，通勤者、邻镇和本地商家都有话说。','NPR','https://www.wfae.org/2018-05-08/new-jersey-town-restricts-streets-from-commuters-to-stop-waze-traffic-nightmare'],
  life:['一眼看出它在走，靠的是什么？','理查德·盖伊在观察不断演化的方格时发现了滑翔机。把每一轮拆开看，移动的其实是图案。','LifeWiki','https://conwaylife.com/wiki/Glider'],
  vote:['每个人都知道自己想要什么，集体却能绕圈','多数人可以同时更喜欢甲胜过乙、乙胜过丙、丙胜过甲。主持人决定哪两项先表决时，也可能决定结果。','斯坦福哲学百科','https://plato.stanford.edu/archives/sum2012/entries/voting-methods/']
};
const idea={
  time:'拿一件你最近自动化的事，把复核、偶尔返工的时间也算进去。然后把空白工具发给另一个做同样工作的人，看看你们差在哪里。',
  life:'把轮数从 0 推到 4，再拿走起点的一格。可以把它做成一个会随房间明暗改变图案的桌面灯。',
  road:'比较封闭、限流和全开。给通勤群做班车路线投票时，除了平均用时，再列出要多坐多久的那群人。',
  vote:'替换最后参加表决的方案。下次朋友选旅行地，可以给大家做一个提前检查投票顺序会不会影响结果的小工具。'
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

export function teaser(weekly){
  if(!weekly)return '';
  const [theme,title]=labs[weekly.lab];
  return `<a href="#week" class="week-link"><span><span class="eyebrow">本周探索 · ${theme}</span>
    <h3>${title}</h3></span><span class="week-go">动手试试 · 看本周 5 部片 →</span></a>`;
}

export function weeklyPage(){
  return `<div class="head"><h1>本周探索</h1><a href="#home" class="muted">回到今日 →</a></div>
    <div id="week-switch" class="actions" role="group" aria-label="选择实验"></div>
    <section class="week-spread"><div id="week-lab"></div><div class="week-notes" id="week-notes"></div></section>
    <div class="head sub"><h2>这周看什么</h2><a id="film-home" ${external}>打开 Seerr ↗</a></div>
    <p class="muted">每周一换片。四部熟悉的题材，加一部新尝试。点片名查看详情，订阅由你决定。</p>
    <div id="films"></div><small>TMDB 评分取自 2026 年 12 月 14 日，入选时至少 200 人评价。换片只记在这台设备上，当周有效。</small>`;
}

export function mountWeek(root,weekly,articles,row,esc){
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
      b.className=selected?'':'secondary';
      b.setAttribute('aria-pressed',String(selected));
    }
    mountLab(el('#week-lab'),key);
    const [title,summary,label,href]=stories[key];
    const related={time:/工时|四天工作|自动化|加班|工作制|生产力|工作时间|工作效率|职场/,
      road:/通勤|交通|地铁|拥堵|网约车|高峰期|公交/,
      vote:/选举|投票|表决|集体决策|社区治理|公共决策/,
      life:/人工生命|仿生|机器人|演化|涌现|元胞自动机/}[key];
    const match=articles.find(x=>x.kind==='article'&&x.suggestible&&related.test(x.title+' '+x.excerpt));
    el('#week-notes').innerHTML=`<article><span class="eyebrow">顺着读下去</span><h3>${title}</h3>
      <p>${summary}</p><a class="note-origin" href="${href}" ${external}>${label} · 英文原文 ↗</a>
      ${match?'<h4>家里也有一篇</h4>'+row(match):''}</article>
      <article><span class="eyebrow">给别人试试</span><p>${idea[key]}</p>
      <a class="btn secondary" href="/api/v1/labs/${key}/download" download>下载离线小工具 ↓</a>
      <small>单个 HTML 文件，使用默认示例，不含你的输入和书架。</small></article>`;
  }
  show(weekly.lab);
}
