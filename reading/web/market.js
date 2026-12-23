// Public metadata never becomes a downloadable edition just by appearing in a search.
export const views={available:'可获取',news:'新书',popular:'借阅榜'};
export const isbnCategories=['全部题材','小说','社会','文学','漫画','商业','人文历史','心理','科学'];
export const mainlandCategories=['全部题材','小说','纪实','人物','散文','书讯'];
export const origins={pg:'古腾堡计划',wiki:'维基文库',pepper:'小辣椒与萝卜头',xkcd:'xkcd',ia:'Internet Archive'};
export const bookSource=id=>['pg','wiki'].includes(id);
export const viewFor=value=>['mainland','isbn','hk'].includes(value)?'news':
  ['novels','nonfiction'].includes(value)?'popular':'available';

export function noticeLine(x){
  if(['zsit','fjnu'].includes(x.provider))return [x.issued,
    (x.provider==='fjnu'?'福建师大协和学院':'绍兴理工学院')+'图书馆新增',x.category].join(' · ');
  if(['writer','scnu','fudan'].includes(x.provider))return [x.issued,x.source.split(' · ')[0]].join(' · ');
  if(!x.provider&&!x.issued)return x.category||'仅书目';
  if(x.place)return [x.issued+' 年',x.category+'第 '+x.place+' 名',Number(x.loans).toLocaleString('zh-CN')+' 次借阅'].join(' · ');
  if(x.provider==='hk')return '新增馆藏 · '+x.issued;
  return [x.issued?'预计 '+x.issued.replace('-',' 年 ')+' 月':'',x.category,x.publisher,x.forms].filter(Boolean).join(' · ')
}

export function viewStatus(market,view){
  if(view!=='mainland')return market[view];
  const sources=['writer','scnu','fudan','zsit','fjnu'].map(k=>market[k]).filter(Boolean);
  return {total:sources.reduce((n,x)=>n+x.total,0),failed:sources.some(x=>x.failed)}
}

export function noticeAction(x,saved,orders){
  const ready=x.readable||saved?.readable;
  if(ready)return {op:'read',id:ready,text:'打开阅读'};
  const version=x.available||saved?.available;
  if(version){
    if(x.options||saved?.options)return {op:'version',id:x.id,text:'核对版本'};
    const req=orders.find(o=>o.id===version.id);
    if(req?.status==='ready')return {op:'read',id:req.work,text:'打开阅读'};
    if(req)return {op:'requests',text:'查看下载'};
    return {op:'version',id:x.id,text:'查看版本'}
  }
  return {op:'watch',id:x.id,text:saved?.want?'取消提醒':'到书提醒'}
}

export function arrivalList(items,orders){
  const read=new Set(items.filter(x=>x.position||x.finished).map(x=>x.id));
  const seen=new Set();
  return items.filter(x=>{
    if(!x.notice||!x.want||(!x.readable&&!x.available))return false;
    const request=orders.find(r=>r.id===x.available?.id);
    if(request&&request.status!=='ready'&&!x.readable)return false;
    const work=x.readable||request?.work||x.options?.find(v=>v.readable)?.id;
    const id=work||x.available?.id||x.id;
    if(seen.has(id)||read.has(work))return false;
    seen.add(id);return true
  })
}

export function catalogueArgs({view,kind,language,origin,category,query,offset=0,resolving}){
  const q=query.trim();
  if(resolving)return {q,kind,offset,exact:true};
  if(viewFor(view)!=='available')return {q,view,offset,category:['isbn','mainland'].includes(view)?category:''};
  if(view==='recent')return {q,view,offset,kind:'book',origin:'pg',language};
  return {q,kind,language,origin,offset}
}
