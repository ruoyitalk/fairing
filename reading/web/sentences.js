// All requests refer to source coordinates validated by the reader service.
const preference='shuying:reading-mode';

export function sentences(content,sc,data,unit,api,path,signal){
  const bar=document.createElement('div');
  bar.className='parallel-bar sentence-tools';
  bar.innerHTML='<div class="switch"><button class="quiet" data-view="en">原文</button><button class="quiet" data-view="both">对照</button><button class="quiet" data-view="zh">中文</button></div>'+
    '<small role="status"></small><button class="quiet pause" hidden></button>';
  const status=bar.querySelector('small'),pause=bar.querySelector('.pause');
  const choices=[...bar.querySelectorAll('[data-view]')];
  content.append(bar);

  const chars=Array.from(data.text),rows=[],groups=[];
  let cursor=0,offset=0;
  for(const item of data.sentences){
    const {start,end,batch}=item;
    const gap=chars.slice(cursor,start).join('');
    offset+=gap.length;
    const block=document.createElement('section');
    block.className='line-pair'+(gap.includes('\n')?' new-paragraph':'');
    const en=document.createElement('p'),zh=document.createElement('p');
    en.lang='en';en.textContent=chars.slice(start,end).join('');
    en.dataset.start=String(offset);
    en.tabIndex=0;en.setAttribute('role','button');
    en.title='句式解读';en.setAttribute('aria-expanded','false');
    zh.lang='zh-Hans';zh.className='line-zh';zh.textContent=item.zh||'';
    block.append(en,zh);content.append(block);
    const row={block,en,zh,start,end,offset,batch};
    rows.push(row);
    if(groups.at(-1)?.[0].batch!==batch)groups.push([]);
    groups.at(-1).push(row);
    offset+=en.textContent.length;cursor=end;
    en.onclick=()=>{if(!window.getSelection()?.toString())explain(row)};
    en.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();explain(row)}}
  }
  const incomplete=g=>g.some(r=>!r.zh.textContent.trim());
  // Re-evaluate the visible source after each response. Work forward from
  // the page being read, then wrap to the beginning. Keep server batch IDs.
  function pending(){
    const current=sc.scrollTop>0&&sc.clientHeight>0?first().batch:rows[0]?.batch;
    const start=Math.max(0,groups.findIndex(g=>g[0].batch===current));
    for(let n=0;n<groups.length;n++){
      const group=groups[(start+n)%groups.length];
      if(incomplete(group))return group;
    }
  }
  const saved=localStorage.getItem(preference)||'both';
  let mode=rows.some(r=>r.zh.textContent)&&['zh','both'].includes(saved)?saved:'en';
  let authorized=false,working=false,stop=false,active=null,details;
  function at(predicate){
    let left=0,right=rows.length-1;
    while(left<right){
      const mid=(left+right)>>1;
      if(predicate(rows[mid]))right=mid;else left=mid+1
    }
    return rows[left]
  }
  const edge=()=>sc.getBoundingClientRect().top+bar.offsetHeight;
  const first=()=>at(r=>r.block.getBoundingClientRect().bottom>edge());
  content.fraction=()=>{
    if(sc.scrollTop<=0)return 0;
    if(sc.scrollTop+sc.clientHeight>=sc.scrollHeight-1)return 1;
    return first().offset/data.text.length
  };
  content.seek=f=>{
    if(f<=0||f>=1){sc.scrollTop=f<=0?0:sc.scrollHeight;return}
    const pos=Math.round(f*data.text.length);
    const row=at(r=>r.offset+r.en.textContent.length>pos);
    sc.scrollTop+=row.block.getBoundingClientRect().top-edge()
  };
  function anchored(change){
    const row=first(),top=row.block.getBoundingClientRect().top;
    change();
    if(sc.scrollTop>0)sc.scrollTop+=row.block.getBoundingClientRect().top-top
  }
  function paint(subset=rows){
    content.dataset.view=mode;
    const helper=content.closest('#reader')?.querySelector('#translate');
    if(helper)helper.hidden=mode==='zh';
    for(const b of choices)b.setAttribute('aria-pressed',String(b.dataset.view===mode));
    for(const {en,zh} of subset){
      en.hidden=mode==='zh'&&!!zh.textContent;
      zh.hidden=mode==='en'||!zh.textContent
    }
  }
  function close(){
    active?.en.setAttribute('aria-expanded','false');
    details?.remove();active=null
  }
  function error(e){
    return e.status===409?'正文已更新，请重新打开':e.status===429?'正在处理另一段，请稍后重试':'暂时无法完成，请重试'
  }
  // Queue sentence explanations between batches, never race the shared gateway.
  let tail=Promise.resolve();
  function query(row,last,type){
    const next=tail.then(()=>{
      signal.throwIfAborted();
      if(type==='explain'&&row!==active)return;
      return api(path+'/translation',{unit,revision:data.publicRevision,start:row.start,end:last.end,mode:type},{signal})
    });
    tail=next.catch(()=>{});
    return next
  }
  function explain(row){
    const same=row===active;
    close();
    if(same)return;
    active=row;row.en.setAttribute('aria-expanded','true');
    const box=document.createElement('aside');
    details=box;box.className='sentence-note';
    box.innerHTML='<button class="quiet">收起</button><strong>句式解读</strong><div role="status"></div>';
    const answer=box.querySelector('div');
    box.querySelector('button').onclick=()=>{close();row.en.focus({preventScroll:true})};
    row.block.append(box);
    async function run(){
      answer.textContent='正在解读…';
      try{
        const reply=await query(row,row,'explain');
        if(!signal.aborted&&reply)answer.textContent=reply.hint
      }catch(e){if(!signal.aborted)answer.textContent=error(e)}
    }
    if(authorized||row.approved)run();
    else{
      answer.textContent='通过家庭网关解读这句公开原文，必要时带上前一句。';
      const button=document.createElement('button');
      button.className='quiet';button.textContent='开始解读';
      button.onclick=()=>{row.approved=true;run()};answer.append(button)
    }
  }
  async function translate(){
    if(working||signal.aborted)return;
    authorized=working=true;stop=false;
    pause.hidden=false;pause.textContent='暂停';
    status.setAttribute('aria-label','已完成的翻译批次');
    try{
      while(!stop){
        const group=pending();
        if(!group)break;
        status.textContent=(groups.length-groups.filter(incomplete).length)+' / '+groups.length;
        const reply=await query(group[0],group.at(-1),'parallel');
        signal.throwIfAborted();
        if(reply.lines?.length!==group.length||!group.every((r,i)=>{
          const line=reply.lines[i];
          return line?.start===r.start&&line.end===r.end&&line.zh?.trim()
        }))throw Error('译文未对齐');
        anchored(()=>{
          group.forEach((r,i)=>{r.zh.textContent=reply.lines[i].zh});
          paint(group)
        })
      }
      status.textContent=pending()?'已暂停':'';
      pause.hidden=!pending();pause.textContent='继续'
    }catch(e){
      if(!signal.aborted){
        status.textContent=error(e);pause.hidden=e.status===409;pause.textContent='重试'
      }
    }finally{working=false}
  }
  function choose(view){
    anchored(()=>{close();mode=view;localStorage.setItem(preference,mode);paint()});
    if(!working){status.textContent='';pause.hidden=mode==='en'||!pending();pause.textContent='继续翻译'}
    if(mode==='en'&&working){stop=true;pause.textContent='继续'}
  }
  function request(view){
    if(view==='en'||!pending()||working){choose(view);return}
    if(authorized){choose(view);translate();return}
    const scope=data.toc.length>1?'本章':'本篇';
    if(window.confirm('通过家庭网关翻译'+scope+'公开原文？点句解读时会带上相邻原文。')){
      choose(view);translate()
    }
  }
  for(const b of choices)b.onclick=()=>request(b.dataset.view);
  pause.onclick=()=>{
    if(!working){request(mode==='en'?'both':mode);return}
    stop=!stop;pause.textContent=stop?'继续':'暂停';
    if(stop)status.textContent='本段后暂停'
  };
  paint();
  if(mode!=='en'&&pending()){pause.hidden=false;pause.textContent='继续翻译'}
  if(mode==='en'&&!rows.some(r=>r.zh.textContent))status.textContent='点原句解读';
}
