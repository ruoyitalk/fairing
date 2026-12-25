import {sentences} from './sentences.js';
import {textParts} from './passage.js';
import {base} from './routes.js';

// The source positions count Unicode scalars. Preserve the original nodes,
// translation requests and DOM UTF-16 offsets used by selection.
export function illustrate(content,data,path){
  if(!data.figures?.length)return;
  const paragraphs=[...content.querySelectorAll('p[data-start]')];
  let scalar=0,offset=0,cursor=0;
  for(const item of data.figures){
    if(!/^[a-f0-9]{32}$/.test(item.id)||!Number.isInteger(item.at)||item.at<scalar||
       !(item.width>0&&item.height>0))continue;
    while(scalar<item.at&&offset<data.text.length){
      offset+=data.text.codePointAt(offset)>0xffff?2:1;
      scalar++
    }
    if(scalar!==item.at)continue;
    while(cursor<paragraphs.length&&Number(paragraphs[cursor].dataset.start)<offset)cursor++;
    const figure=document.createElement('figure');
    figure.className='story-image';
    const img=document.createElement('img');
    img.alt=item.alt||item.caption||'文章配图';
    img.loading='lazy';img.decoding='async';img.referrerPolicy='no-referrer';
    img.width=item.width;img.height=item.height;
    img.onerror=()=>{figure.hidden=true};
    img.src=base+'/api/v1'+path+'/image?figure='+item.id;
    figure.append(img);
    if(item.caption){
      const caption=document.createElement('figcaption');
      caption.textContent=item.caption;figure.append(caption)
    }
    const next=paragraphs[cursor];
    if(next){
      (next.closest('.line-pair')||next).before(figure);
      const pair=next.closest('.pair');
      if(pair){
        // Move, never duplicate, the same figure when only Chinese is visible.
        figure.sourceLine=next;
        (pair.illustrations??=[]).push(figure)
      }
    }else content.append(figure)
  }
}

// Offsets for the API count Unicode code points. DOM selections count UTF-16.
// Prefer paragraphs and sentences, but never drop text from an oversized line.
export function translationParts(text){
  const chars=Array.from(text), sections=[];
  let start=0,offset=0;
  while(start<chars.length){
    let end=Math.min(chars.length,start+1500);
    if(end<chars.length){
      const floor=start+Math.floor((end-start)*.5);
      for(const boundary of [/\n/,/[.!?。！？]/,/\s/]){
        let i=end;
        while(i>floor&&!boundary.test(chars[i-1]))i--;
        if(i>floor){end=i;break}
      }
    }
    const source=chars.slice(start,end).join('');
    sections.push({start,end,offset,source});
    offset+=source.length;
    start=end
  }
  return sections
}

export function englishText(text){
  const sample=text.slice(0,3200);
  const words=sample.match(/[a-z]{2,}/gi)?.length||0;
  return words>=3&&words>(sample.match(/\p{Script=Han}/gu)?.length||0)
}

export function readingPercent(unit,offset,total,first=0){
  const start=Number.isInteger(first)&&first>=0&&first<total?first:0;
  const fraction=(unit-start+offset)/Math.max(1,total-start);
  return Math.max(0,Math.min(1,fraction))*100
}

export function displayToc(toc,first,title){
  // Some Gutenberg headings come from an arbitrary sentence in the middle
  // of a section. Replace only unusable headings in the reading copy.
  return toc.map((heading,i)=>{
    if(i<first)return i===0?'封面':'书前页';
    if(!heading||/^第 \d+ 节$|GUTENBERG.*LICENSE/i.test(heading)||
       (heading.length>23&&/[，。！？、；]/.test(heading))){
      return i===first?title:`第 ${i-first+1} 节`
    }
    return heading
  })
}

export function titlePage(text,title,heading){
  const clean=s=>String(s||'').trim().replace(/\s+/g,' ');
  const body=clean(text);
  return !body||body===clean(title)||body===clean(heading)||
    (body.length<150&&(!/[.!?。！？]/u.test(body)||/版权|封面|目录|copyright|contents|title page/i.test(body)))
}

function original(node,source,offset,heading){
  for(const part of textParts(source)){
    if(!part.text.trim()||part.text.trim()===heading.trim())continue;
    const p=document.createElement('p');
    p.dataset.start=String(offset+part.offset);
    p.dir='auto';p.textContent=part.text;node.append(p)
  }
}

// Keep the English nodes intact. Each explicit start grants exactly one unit.
// Changing the chapter or closing the reader aborts this loop and all later calls.
export function prose(content,sc,data,unit,api,path,signal){
  const heading=data.toc[unit];
  const text=data.text;
  if(data.publicRevision&&data.sentences?.length){
    return sentences(content,sc,data,unit,api,path,signal)
  }
  if(!englishText(text)){
    original(content,text,0,heading);
    return
  }
  const revision=data.publicRevision;
  const native=typeof globalThis.Translator?.create==='function';
  if(!revision&&!native){
    const note=document.createElement('small');
    note.className='local-note';
    note.textContent='私人藏书只在本机翻译。当前浏览器不支持全文翻译，可使用系统翻译。';
    content.append(note);
    original(content,text,0,heading);
    return
  }
  const bar=document.createElement('div');
  bar.className='parallel-bar';
  bar.innerHTML=`<button type="button" class="start">中文速读</button>
    <small class="policy"></small>
    <div class="switch" hidden>
      <button type="button" data-view="zh" class="quiet">中文</button>
      <button type="button" data-view="both" class="quiet">对照</button>
      <button type="button" data-view="en" class="quiet">原文</button>
    </div><small role="status" hidden></small><button type="button" class="quiet pause" hidden>停止</button>`;
  const el=s=>bar.querySelector(s);
  const policy=el('.policy'),start=el('.start'),pause=el('.pause'),status=el('[role="status"]');
  const scope=data.toc.length>1?'本章':'整篇';
  policy.textContent=revision?'通过家庭网关翻译'+scope+'，保留原文':'仅在本机翻译'+scope+'，首次可能下载语言包';
  content.append(bar);
  const sections=translationParts(text);
  for(const part of sections){
    const block=document.createElement('section');
    block.className='pair';
    const en=document.createElement('div');
    original(en,part.source,part.offset,heading);
    const zh=document.createElement('p');
    zh.lang='zh-Hans';zh.className='chinese';zh.hidden=true;
    block.append(en,zh);content.append(block);
    Object.assign(part,{block,en,zh})
  }

  let mode='en',done=0,request,paused=false;
  const buttons=Array.from(bar.querySelectorAll('[data-view]'));
  function render(){
    const frame=sc.getBoundingClientRect(),edge=frame.top+bar.offsetHeight;
    const anchor=sections.find(p=>p.block.getBoundingClientRect().bottom>edge);
    const top=anchor?.block.getBoundingClientRect().top;
    content.dataset.view=mode;
    const helper=content.closest('#reader')?.querySelector('#translate');
    if(helper)helper.hidden=mode==='zh';
    for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.view===mode));
    for(const {block,en,zh} of sections){
      en.hidden=mode==='zh'&&Boolean(zh.textContent);
      zh.hidden=mode==='en'||!zh.textContent;
      for(const figure of block.illustrations||[]){
        if(en.hidden)zh.before(figure);
        else figure.sourceLine.before(figure)
      }
    }
    if(anchor&&sc.scrollTop>0)sc.scrollTop+=anchor.block.getBoundingClientRect().top-top;
  }
  for(const button of buttons)button.onclick=()=>{mode=button.dataset.view;render()};
  signal.addEventListener('abort',()=>request?.abort(),{once:true});
  async function translate(){
    if(request||signal.aborted)return;
    const controller=new AbortController();
    request=controller;paused=false;
    start.hidden=policy.hidden=true;
    el('.switch').hidden=status.hidden=pause.hidden=false;
    pause.textContent='停止';pause.disabled=false;
    mode='zh';render();
    let engine;
    try{
      if(!revision){
        status.textContent='准备本机翻译';
        engine=await Translator.create({sourceLanguage:'en',targetLanguage:'zh',signal:controller.signal})
      }
      while(done<sections.length&&!paused){
        controller.signal.throwIfAborted();
        const part=sections[done];
        status.textContent=`翻译 ${done+1}/${sections.length}`;
        if(part.en.childElementCount&&/[a-zA-Z]{2}/.test(part.source)){
          let value;
          if(revision){
            const body={revision,unit,start:part.start,end:part.end,mode:'translate'};
            const reply=await api(path+'/translation',body,{signal:controller.signal});
            value=reply.translation
          }else{
            value=await engine.translate(part.source,{signal:controller.signal})
          }
          controller.signal.throwIfAborted();
          if(!value?.trim())throw Error('未收到译文');
          part.zh.textContent=value;
          render()
        }
        done++
      }
      if(done===sections.length){
        status.textContent='已译完';pause.hidden=true
      }else{
        status.textContent='已暂停';pause.textContent='继续'
      }
    }catch(error){
      if(!signal.aborted){
        status.textContent=error.status===409?'正文已更新，请重新打开':
          error.status===429?'另一段处理中，请稍候':revision?'翻译中断':'本机翻译不可用';
        status.title=error.message;
        pause.hidden=error.status===409;
        pause.textContent='重试';
        pause.disabled=false
      }
    }finally{
      engine?.destroy?.();
      request=undefined
    }
  }
  start.onclick=translate;
  pause.onclick=()=>{
    if(!request){translate();return}
    // A dispatched gateway request cannot be unsent. Let it fill this segment,
    // and make resume reuse the in-flight work instead of issuing a second call.
    paused=!paused;
    pause.textContent=paused?'继续':'停止';
    status.textContent=paused?'本段后暂停':`翻译 ${done+1}/${sections.length}`
  }
}
