export const base='/cinema/reading';
export const localPath=path=>path.startsWith(base+'/')?path.slice(base.length):path;
export function readerURL(path){
  if(!path.startsWith('/')||path.startsWith('//'))throw Error('无效的书架路径');
  if(path==='/requests')return '/cinema/requests?scope=books';
  return base+localPath(path)
}
// Only these local addresses may be restored after a sign-in.
export const pages = {
  '/':'阅读', '/shelf':'书架', '/articles':'文章', '/search':'找书',
  '/requests':'下载', '/weekly':'小工具'
};
const aliases = { '#home':'/', '#shelf':'/shelf', '#discover':'/articles',
  '#search':'/search', '#requests':'/requests', '#week':'/weekly' };
export function readerPath(path, hash='') {
  if (Object.hasOwn(aliases,hash)) return aliases[hash];
  return Object.hasOwn(pages,path) ? path : '/';
}
export function returnPath(url) {
  const route=localPath(url.pathname);
  const path=readerPath(route,url.hash);
  if (path!==route || !['/articles','/shelf'].includes(path)) return path;
  const params=new URLSearchParams(), current=new URLSearchParams(url.search);
  for(const key of ['filter','topic','page']){
    const v=current.get(key);
    if(v && v.length<=30)params.set(key,v)
  }
  return path+(params.size?'?'+params:'');
}
export function restorePath(){
  let stored;
  try{
    stored=sessionStorage.getItem('reading:page');
    sessionStorage.removeItem('reading:page')
  }catch{}
  const path=returnPath(location);
  if(path!=='/'||location.hash||!stored)return path;
  try{
    const target=new URL(stored,location.origin);
    if(target.origin===location.origin)return returnPath(target)
  }catch{}
  return '/';
}
export function slicePage(data, number, size){
  const total=Math.max(1,Math.ceil(data.length/size));
  const index=Math.max(1,Math.min(total,parseInt(number,10)||1));
  return {index,total,rows:data.slice((index-1)*size,index*size)};
}
// Keep full searchable titles in the catalogue and details.
export function displayTitle(x){
  if(x.kind==='article')return x.title;
  if(x.shortTitle)return x.shortTitle;
  const title=String(x.title).replace(/\s*[(（\[][^()（）\[\]]*?(?:z-library|z-lib\.org|libgen)[^()（）\[\]]*[)）\]]\s*$/i,'').trim();
  const suffix=title.match(/\s*[（(]([^（）()]{18,})[）)]$/u);
  if(suffix && suffix.index>0 && /\p{Script=Han}/u.test(title.slice(0,suffix.index)) &&
      !/(第.{0,5}[卷部册]|上下册|全[一二三四五六七八九十\d]+册|译本|修订版)/u.test(suffix[1])){
    return title.slice(0,suffix.index)
  }
  return title||x.title
}
// Preserve ranked order, putting repeat authors and duplicate sources later.
function spread(rows,credit){
  const first=[],others=[],used=new Set();
  for(const x of rows){
    const by=credit(x)?.trim();
    if(by&&used.has(by))others.push(x);
    else first.push(x);
    if(by)used.add(by)
  }
  return first.concat(others)
}
export function resumeRows(items){
  return shelfRows(items).get('在读').filter(x=>!x.resumeHidden && (x.position.percent??0)<100)
}

export function shelfRows(items){
  const recent=(a,b)=>(b.touched||0)-(a.touched||0);
  const real=items.filter(x=>x.archive!=='验收样例');
  const copies=real.filter(x=>x.ready).sort(recent);
  return new Map([
    ['在读',copies.filter(x=>x.position&&!x.finished)],
    ['未读',copies.filter(x=>!x.position&&!x.finished&&
      ((!x.archive&&x.kind!=='article')||x.favorite||x.want||x.touched>0))],
    ['读完',copies.filter(x=>x.finished)],
    ['想读',real.filter(x=>x.want)],['收藏',real.filter(x=>x.favorite)],
    ['旧资料',real.filter(x=>x.archive)]
  ])
}

const lowered=x=>x.dismissed||['没兴趣','太啰嗦','不喜欢文风'].includes(x.feedback);
const titleKey=x=>displayTitle(x).normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');

// The library is already in article date and arrival order. Do not let a
// preferred subject, a repeated title or a hidden resume bump a newer story.
export function latestArticles(items){
  const seen=new Set(), rows=[];
  for(const x of items){
    if(x.kind!=='article'||!x.ready||!x.suggestible||x.archive||x.position||x.finished||lowered(x))continue;
    const key=titleKey(x)||x.id;
    if(seen.has(key))continue;
    seen.add(key);rows.push(x);
    if(rows.length===3)break;
  }
  return rows
}

export function frontPage(picks,ranked,round=0,size=4,offers=[],day=''){
  const seen=new Set();
  const owned=[...picks,...ranked].filter(a=>a?.suggestible&&!a.archive);
  const shelf=[...new Set(owned.filter(a=>a.kind!=='article'&&!a.position&&!a.finished))];
  const available=offers.filter(a=>a.edition&&!a.ready&&!a.archive);
  const mix=[];
  const serial=Math.floor(Date.parse(day)/86400000)||0;
  const localFirst=serial%(shelf.length===1?7:3)===0||!available.length;
  if(shelf.length)shelf.push(...shelf.splice(0,serial%shelf.length));
  const lower=x=>lowered(x)?1:0;
  shelf.sort((a,b)=>lower(a)-lower(b));
  // When the only unread local book and the leading download share an
  // author, the author spread would otherwise hide the readable copy.
  if(!localFirst&&shelf[0]?.author&&available[0]?.author===shelf[0].author){
    const other=shelf.findIndex(x=>x.author!==available[0].author);
    if(other>0)shelf.unshift(...shelf.splice(other,1));
    else{
      const alternative=available.findIndex(x=>x.author!==shelf[0].author);
      if(alternative>0)available.unshift(...available.splice(alternative,1))
    }
  }
  for(let i=0;i<shelf.length||i*2<available.length;i++){
    const pair=available.slice(2*i,2*i+2);
    if(shelf[i])pair.splice(localFirst?0:1,0,shelf[i]);
    mix.push(...pair)
  }
  const pool=mix.sort((a,b)=>lower(a)-lower(b)).filter(a=>{
    if(a.archive||a.position||a.finished)return false;
    const key=a.kind+':'+titleKey(a);
    if(seen.has(key))return false;
    seen.add(key);return true
  });
  // Preserve the server's preference order after interleaving new titles
  // and owned copies; a direct negative rating can still be found in both.
  const books=spread(pool,a=>a.author).sort((a,b)=>lower(a)-lower(b));
  const offset=round*size%Math.max(1,books.length);
  return {books:books.concat(books).slice(offset,offset+Math.min(size,books.length)),
    canRotate:books.length>size}
}
