// Browser offsets count UTF-16 units. The server slices the original Unicode text.
export function passageRange(source,from,to){
  const piece=source.slice(from,to);
  if(!piece.trim())throw Error('请选择正文中的文字');
  const start=Array.from(source.slice(0,from)).length;
  const length=Array.from(piece).length;
  if(length>1600)throw Error('一次最多翻译 1600 字，请缩小选择范围');
  return {start,end:start+length,piece}
}

export function textParts(text){
  return Array.from(text.matchAll(/[^\n]+(?:\n(?!\n)[^\n]+)*/g),m=>({text:m[0],offset:m.index}))
}

function bounds(sc,source){
  const selection=window.getSelection();
  if(selection?.rangeCount&&!selection.isCollapsed){
    const range=selection.getRangeAt(0);
    function offset(node,i){
      const line=node.parentElement?.closest('p[data-start]');
      if(!line||!sc.contains(line)||node.nodeType!==Node.TEXT_NODE)throw Error('请只选择正文');
      return Number(line.dataset.start)+i
    }
    return passageRange(source,offset(range.startContainer,range.startOffset),offset(range.endContainer,range.endOffset))
  }
  const frame=sc.getBoundingClientRect();
  const paragraphs=Array.from(sc.querySelectorAll('p[data-start]')).filter(p=>{
    const r=p.getBoundingClientRect();
    return r.bottom>frame.top+10&&r.top<frame.bottom-12
  });
  const line=paragraphs.find(p=>p.textContent.trim().length>15)||paragraphs[0];
  if(!line)throw Error('请先选中要翻译的文字');
  const from=Number(line.dataset.start);
  const piece=Array.from(line.textContent).slice(0,1600).join('');
  return passageRange(source,from,from+piece.length)
}

function language(piece){
  if(/[\u3040-\u30ff]/u.test(piece))return 'ja';
  if(/[\uac00-\ud7af]/u.test(piece))return 'ko';
  return 'en'
}
export function enableTranslation(host,sc,api,path,warn){
  const button=host.querySelector('#translate');
  const dialog=host.querySelector('#translation');
  const submit=dialog.querySelector('.do-translate');
  const note=dialog.querySelector('small');
  const result=dialog.querySelector('.translated');
  const original=dialog.querySelector('.passage');
  const select=dialog.querySelector('select');
  let current,task,saved;
  const selected=()=>bounds(sc,current.text);
  // Capture the selection before a touch or a click on the toolbar moves focus.
  button.onpointerdown=()=>{try{saved=selected()}catch(error){saved=error}};
  dialog.onclose=()=>{task?.abort();original.textContent=result.textContent='';saved=null};
  dialog.querySelector('.dismiss').onclick=()=>dialog.close();
  button.onclick=()=>{
    let passage;
    try{
      if(saved instanceof Error)throw saved;
      passage=saved||selected()
    }catch(e){return warn(e.message)}
    finally{saved=null}
    const {piece,start,end}=passage;
    const {unit,publicRevision:revision}=current;
    original.textContent=piece;
    original.scrollTop=0;
    result.textContent='';
    select.value=language(piece);
    const native=typeof globalThis.Translator?.create==='function';
    select.hidden=Boolean(revision)||!native;
    note.textContent=revision?'确认后仅将这段原文经家庭网关发给 DeepSeek。译文缓存在家中。':
      native?'私人藏书仅在本机翻译，首次使用可能需要下载语言包。':'当前浏览器不支持本机翻译。请选中文字后使用系统翻译。';
    submit.hidden=!revision&&!native;
    submit.disabled=false;
    submit.textContent='翻译成中文';
    dialog.showModal();
    dialog.scrollTop=0;
    submit.onclick=async()=>{
      submit.disabled=true;submit.textContent='翻译中…';
      const abort=new AbortController();task=abort;
      const {signal}=abort;
      let engine;
      try{
        let output;
        if(revision){
          const response=await api(path+'/translation',{unit,start,end,revision},{signal});
          output=response.translation
        }else{
          engine=await Translator.create({sourceLanguage:select.value,targetLanguage:'zh',signal,monitor(m){
            m.addEventListener('downloadprogress',e=>{if(!signal.aborted)submit.textContent='下载语言包 '+Math.round(e.loaded*100)+'%'})
          }});
          output=await engine.translate(piece,{signal})
        }
        if(signal.aborted)return;
        result.textContent=output;
        note.textContent=revision?'DeepSeek · 已存于家中':'本机翻译';
        submit.hidden=true;select.hidden=true;
        result.scrollIntoView({block:'nearest'})
      }catch(e){
        if(signal.aborted)return;
        result.textContent=revision?e.message:'当前设备无法完成这段翻译，请检查语言选择或使用系统翻译。';
        submit.disabled=false;submit.textContent='重试'
      }finally{engine?.destroy()}
    }
  };
  return (text='',unit=0,publicRevision='')=>{
    task?.abort();saved=null;
    current={text,unit,publicRevision};
    button.hidden=!text.trim()
  }
}
