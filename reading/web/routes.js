// Only these local addresses may be restored after a sign-in.
export const pages = {
  '/':'推荐', '/shelf':'书架', '/articles':'文章', '/search':'找书',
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
export function frontPage(picks,ranked,round=0){
  const seen=new Set();
  const pool=[...picks,...ranked].filter(a=>{
    if(!a?.suggestible||a.dismissed||a.position||a.finished)return false;
    const key=a.kind+':'+a.title.normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
    if(seen.has(key))return false;
    seen.add(key);return true
  });
  const books=spread(pool.filter(a=>a.kind!=='article'),a=>a.author);
  const articles=spread(pool.filter(a=>a.kind==='article'),a=>a.source);
  const offset=round*4%Math.max(1,books.length);
  return {books:books.concat(books).slice(offset,offset+Math.min(4,books.length)),
    canRotate:books.length>4,articles:articles.slice(0,5)}
}
