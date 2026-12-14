// Only these local addresses may be restored after a sign-in.
export const pages = {
  '/':'首页', '/shelf':'书架', '/articles':'文章', '/search':'找书',
  '/requests':'我的请求', '/weekly':'互动专题', '/weekly/films':'本周片单'
};
const aliases = { '#home':'/', '#shelf':'/shelf', '#discover':'/articles',
  '#search':'/search', '#requests':'/requests', '#week':'/weekly' };
export function readerPath(path, hash='') {
  if (Object.hasOwn(aliases,hash)) return aliases[hash];
  return Object.hasOwn(pages,path) ? path : '/';
}
export function returnPath(url) {
  const path=readerPath(url.pathname,url.hash);
  if (path!==url.pathname || !['/articles','/shelf'].includes(path)) return path;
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
export function frontPage(picks,ranked,round=0,size=4){
  const seen=new Set();
  const pool=[...picks,...ranked].filter(a=>{
    if(!a?.suggestible||a.dismissed||a.position||a.finished)return false;
    const key=a.kind+':'+displayTitle(a).normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
    if(seen.has(key))return false;
    seen.add(key);return true
  });
  const books=spread(pool.filter(a=>a.kind!=='article'),a=>a.author);
  const articles=spread(pool.filter(a=>a.kind==='article'),a=>a.source);
  const offset=round*size%Math.max(1,books.length);
  return {books:books.concat(books).slice(offset,offset+Math.min(size,books.length)),
    canRotate:books.length>size,articles:articles.slice(0,5)}
}
