import {base} from './routes.js';
import {enableTranslation,articleGuide} from './passage.js';
import {displayToc,prose,readingPercent,titlePage} from './parallel.js';
const $=s=>document.querySelector(s);
const clamp=n=>Math.min(1,Math.max(0,n));
const vendor=file=>new URL('./vendor/'+file,import.meta.url).href;
let pdfjs;
async function dependency(src) {
  return new Promise((resolve,reject)=>{
    const node=document.createElement('script');node.src=src;
    node.onload=resolve;node.onerror=reject;document.head.appendChild(node)
  })
}

export async function openReader(x,preview,api,warn,after) {
  const host=$('#reader'), path='/works/'+x.id, prefix=base+'/api/v1'+path;
  let mode=x.image_pages?'comic':preview?'text':x.position?.mode||({pdf:'pdf',cbz:'comic'}[x.fmt]||'text');
  let unit=preview?x.preview:(x.position?.unit||0), total=x.units||1, rev=x.rev, toc=[],original=false;
  let font=Number(localStorage.getItem('reading-size'))||20, blocked=false, active=true;
  let chapter=new AbortController(),firstText=0;
  let pdf,book,rendition,pending,seq=0,loaded=false,timeout,saveChain=Promise.resolve();
  const events=new AbortController(), signal=events.signal;
  host.innerHTML=`<div class="bar"><button class="quiet" id="exit">‹ 返回</button><strong></strong>
    <button id="translate" class="quiet" hidden>翻译</button>
    <button id="type" class="quiet" aria-label="阅读排版" title="阅读排版">Aa</button></div>
    <div id="scroll"></div><div class="bar end"><button class="quiet" id="prev">上一节</button>
    <select aria-label="目录" id="toc"></select><small id="percent"></small><button class="quiet" id="next">下一节</button></div><div id="meter"></div>
    <dialog id="type-dialog" aria-label="阅读排版"><div class="head"><h3>阅读排版</h3><button class="quiet dismiss">完成</button></div>
      <div class="type-row"><button class="secondary" id="smaller">缩小</button><output id="font-size"></output><button class="secondary" id="larger">放大</button></div>
      <div class="type-row"><button id="night" class="secondary">切换明暗</button><button class="secondary" id="mode" hidden></button></div>
    </dialog>
    <dialog id="translation" aria-label="翻译"><div class="head"><h3>翻译</h3><button class="quiet dismiss">关闭</button></div>
      <p class="passage" dir="auto"></p><p class="clue" hidden></p><p class="translated" role="status"></p><small></small>
      <div class="actions"><select aria-label="原文语言" hidden><option value="en">英语</option><option value="ja">日语</option>
      <option value="ko">韩语</option><option value="de">德语</option><option value="es">西班牙语</option><option value="fr">法语</option></select>
      <button class="ask-hint secondary" hidden></button><button class="recall secondary" hidden></button><button class="do-translate">翻译成中文</button></div>
    </dialog>`;
  const background=document.querySelectorAll('body > header, body > main');
  background.forEach(el=>el.inert=true);
  host.hidden=false;document.body.classList.add('reading');host.querySelector('strong').textContent=x.title;
  host.classList.toggle('night',localStorage.getItem('reading-night')==='yes');
  const sc=$('#scroll'), picker=$('#toc'), prev=$('#prev'),next=$('#next'),toggle=$('#mode');
  const tools=$('#type-dialog'),setPassage=enableTranslation(host,sc,api,path,warn);
  $('#type').onclick=()=>tools.showModal();
  tools.querySelector('.dismiss').onclick=()=>tools.close();
  function showProgress(val){
    $('#meter').style.width=val+'%';$('#percent').textContent=preview?'试读':(Math.round(val)+'%')
  }
  function update(offset,cfi=''){
    if(!active||!loaded||blocked)return;
    const percent=readingPercent(unit,offset,total,mode==='text'||mode==='epub'?firstText:0);
    showProgress(percent);
    if(preview)return;
    pending={mode,unit,offset,percent,cfi};clearTimeout(timeout);timeout=setTimeout(flush,650)
  }
  function flush(){
    clearTimeout(timeout);
    const pos=pending;pending=null;
    if(pos&&!blocked)saveChain=saveChain.then(async()=>{
      if(blocked)return;
      try{
        const r=await api(path+'/state',{rev,position:pos},{keepalive:true});rev=r.rev
      }catch(e){
        if(e.status===409)blocked=true;
        else if(!pending)pending=pos;
        warn(e.status===409?e.message:'位置尚未保存，请检查网络')
      }
    });
    return saveChain
  }
  function nav(){
    const paged=mode!=='text';
    prev.textContent=paged?'上一页':'上一节';next.textContent=paged?'下一页':'下一节';
    prev.disabled=mode!=='epub'&&unit===0;next.disabled=mode!=='epub'&&unit>=total-1;
    picker.hidden=total<=1;
    host.querySelector('.end').hidden=total<=1&&mode!=='epub';
    if(!picker.hidden&&(picker.length!==Math.min(12000,total)||
        toc.some((name,i)=>i<12000&&name!==picker.options[i]?.text))) {
      picker.replaceChildren(...Array.from({length:Math.min(12000,total)},(_,i)=>new Option(toc[i]||('第 '+(i+1)+' 页'),String(i))))
    }
    picker.value=String(unit);
    toggle.hidden=x.fmt!=='epub'||x.image_pages;toggle.textContent=mode==='epub'?'纯文':'原版';
    $('#smaller').parentElement.hidden=mode==='comic';
    $('#font-size').textContent=mode==='pdf'?Math.round(font*5)+'%':font+' px';
  }
  async function display(i,offset=0){
    if(i<0||i>=total&&mode!=='pdf')return;
    const ticket=++seq;loaded=false;
    chapter.abort();chapter=new AbortController();
    unit=i;setPassage();
    sc.replaceChildren();sc.textContent='正在打开…';
    try {
      if(mode==='text'){
        const data=await api(path+'/read?unit='+unit);
        if(ticket!==seq||!active)return;
        const simple=data.simplified&&!original;
        firstText=data.firstText||0;
        toc=simple?displayToc(data.toc,firstText,x.title):data.toc;total=toc.length;
        if(!x.position&&!preview&&ticket===1&&unit===0&&x.preview>0&&
            titlePage(data.text,x.title,toc[unit]))return display(firstText||x.preview);
        const content=document.createElement('article');content.id='prose';
        content.style.setProperty('--size',font+'px');
        const h=document.createElement('h2');h.textContent=toc[unit];
        content.append(h);
        if(data.simplified){
          const change=document.createElement('button');
          change.className='quiet edition-text';
          change.textContent=simple?'简体阅读 · 查看原文与版本说明':'返回简体阅读';
          change.onclick=()=>{original=!original;display(unit,fraction())};
          content.append(change)
        }
        if(x.kind==='article'){
          const summary=articleGuide(x,data,api,path,chapter.signal);
          if(summary)content.append(summary)
        }
        prose(content,sc,simple?{toc,text:data.simplified}:data,unit,api,path,chapter.signal);
        if(!content.querySelector('p[data-start]')){
          const empty=document.createElement('p');empty.textContent='本节没有文字，请翻到下一节或查看原版。';
          content.append(empty)
        }
        if(!preview&&(x.kind==='article'||unit===total-1)){
          const votes=document.createElement('div');votes.className='reader-votes';
          for(const [doName,text,feedback] of [['rate0','喜欢','喜欢'],['rate2','不感兴趣','没兴趣']]){
            const b=document.createElement('button');b.type='button';b.className='quiet';
            b.dataset.do=doName;b.dataset.id=x.id;b.textContent=text;
            b.setAttribute('aria-pressed',String(x.feedback===feedback));votes.append(b)
          }
          content.append(votes)
        }
        if(!simple)setPassage(data.text,unit,data.publicRevision);
        sc.replaceChildren(content);
      }else if(mode==='pdf'){
        pdfjs??=await import(vendor('pdf.min.mjs'));
        pdfjs.GlobalWorkerOptions.workerSrc=vendor('pdf.worker.min.mjs');
        pdf??=await pdfjs.getDocument({url:prefix+'/file',cMapUrl:vendor('cmaps/'),cMapPacked:true,
          standardFontDataUrl:vendor('standard_fonts/'),wasmUrl:vendor('wasm/'),isEvalSupported:false}).promise;
        total=pdf.numPages;unit=Math.min(unit,total-1);
        const pg=await pdf.getPage(unit+1);
        if(ticket!==seq||!active)return;
        const viewport=pg.getViewport({scale:1});
        const width=Math.min(sc.clientWidth,890)*font/20;
        const scale=Math.min(width/viewport.width*Math.min(2,devicePixelRatio||1),Math.sqrt(12000000/viewport.width/viewport.height));
        const vp=pg.getViewport({scale});
        const canvas=document.createElement('canvas');canvas.width=vp.width;canvas.height=vp.height;
        canvas.style.width=font*5+'%';canvas.style.maxWidth=890*font/20+'px';
        await pg.render({canvasContext:canvas.getContext('2d'),viewport:vp}).promise;
        if(ticket!==seq||!active)return;
        sc.replaceChildren(canvas);
      }else if(mode==='comic'){
        const img=new Image();img.alt='第 '+(unit+1)+' 页';img.className='comic';
        img.src=prefix+'/image?page='+unit;await img.decode();if(ticket!==seq||!active)return;
        sc.replaceChildren(img)
      }
      nav();sc.scrollTop=offset*Math.max(0,sc.scrollHeight-sc.clientHeight);
      loaded=true;update(offset)
    }catch(e){if(active&&ticket===seq){sc.textContent='这一页未能打开，请重试或切换阅读模式。';nav();warn(e.message)}}
  }
  async function spread(cfi=''){
    loaded=false;mode='epub';chapter.abort();setPassage();nav();
    try{
      if(!window.JSZip)await dependency(vendor('jszip.min.js'));
      if(!window.ePub)await dependency(vendor('epub.min.js'));
      if(!active)return;
      sc.innerHTML='<div id="spread"></div>';
      const file=await fetch(prefix+'/file');
      if(!file.ok)throw Error('无法取得原版');
      book=window.ePub(await file.arrayBuffer());
      rendition=book.renderTo('spread',{width:'100%',height:'100%',spread:'none',allowScriptedContent:false});
      rendition.themes.fontSize(font+'px');
      rendition.on('relocated',loc=>{
        if(!active||mode!=='epub')return;
        unit=loc.start.index;
        const pos=loc.start.displayed;loaded=true;nav();
        update((pos.page-1)/Math.max(pos.total,1),loc.start.cfi)
      });
      await rendition.display(cfi||unit)
    }catch{if(active){mode='text';warn('原版无法打开，已切换到文字阅读');await display(unit)}}
  }
  function jump(i){
    if(mode==='epub')return rendition?.display(i);
    return display(i)
  }
  const fraction=()=>clamp(sc.scrollTop/Math.max(1,sc.scrollHeight-sc.clientHeight));
  sc.onscroll=()=>{if(mode!=='epub'&&loaded)update(fraction())};
  $('#prev').onclick=()=>mode==='epub'?rendition?.prev():jump(unit-1);
  next.onclick=()=>mode==='epub'?rendition?.next():jump(unit+1);
  picker.onchange=()=>jump(Number(picker.value));
  toggle.onclick=()=>{
    tools.close();
    if(mode==='epub'){mode='text';book?.destroy();book=null;display(unit)}
    else{spread()}
  };
  function resize(diff){
    font=Math.min(32,Math.max(15,font+diff));nav();localStorage.setItem('reading-size',String(font));
    if(mode==='epub')rendition?.themes.fontSize(font+'px');
    else if(mode==='text'&&loaded&&$('#prose')){
      const offset=fraction();
      $('#prose').style.setProperty('--size',font+'px');
      sc.scrollTop=offset*Math.max(0,sc.scrollHeight-sc.clientHeight)
    }else if(loaded)display(unit,fraction())
  }
  $('#smaller').onclick=()=>resize(-2);$('#larger').onclick=()=>resize(2);
  $('#night').onclick=()=>{
    host.classList.toggle('night');
    localStorage.setItem('reading-night',host.classList.contains('night')?'yes':'no')
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()},{signal});
  window.addEventListener('pagehide',flush,{signal});
  async function leave(){
    if(!active)return;
    chapter.abort();
    await flush();
    if(pending&&!window.confirm('当前位置未同步，仍然退出吗？'))return;
    active=false;setPassage();events.abort();book?.destroy();pdf?.destroy();host.hidden=true;host.replaceChildren();
    background.forEach(el=>el.inert=false);
    document.body.classList.remove('reading');await after()
  }
  $('#exit').onclick=leave;
  document.addEventListener('keydown',e=>{
    if(host.querySelector('dialog[open]'))return;
    if(e.key==='Escape')leave();
    if(e.target===picker)return;
    if(e.key==='ArrowRight')next.click();
    if(e.key==='ArrowLeft')prev.click()
  },{signal});
  window.addEventListener('popstate',leave,{signal});
  if(mode==='epub')await spread(x.position?.cfi);
  else await display(unit,preview?0:x.position?.offset||0)
}
