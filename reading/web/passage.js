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
// Lightweight first step, entirely on-device. Only call the gateway from
// a separate explicit action, with the exact text the reader can preview.
export function englishClue(text){
  const words=text.match(/[a-z]+(?:['’-][a-z]+)*/ig)||[];
  if(!words.length||/[\u3040-\u30ff\uac00-\ud7af]/u.test(text)||
      (text.match(/\p{Script=Han}/gu)||[]).length>words.length)return '';
  if(words.length===1)return `把 “${words[0]}” 放回原句。它指的是一个东西、一个动作，还是在形容什么？`;
  const links=[
    [/\b(even though|although|though|despite|in spite of)\b/i,'引出让步。先找出乎意料的结果，再看它和哪个条件相反。'],
    [/\b(instead of|rather than)\b/i,'后面是没有选的做法。实际选了什么？'],
    [/\b(because of|because|due to)\b/i,'后面是原因。找到它要解释的那件事。'],
    [/\b(as a result|therefore|so that)\b/i,'前后有因果或目的关系。先弄清前面发生了什么。'],
    [/\b(but|however|yet|whereas|in contrast)\b/i,'提示转折。前后两部分的说法差在哪里？'],
    [/\b(unless|if|provided that)\b/i,'引出条件。满足或不满足它，会发生什么？'],
    [/\b(whose|which|who)\b/i,'可能在补充前面的名词。暂时跳过这部分，先读主句。'],
    [/\b(when|after|before|while)\b/i,'连接两件事。先找各自的动作，再判断时间或对照关系。']
  ];
  for(const [pattern,tip] of links){
    const found=pattern.exec(text);
    if(found)return `“${found[0]}” ${tip}`
  }
  if(words.length<=3)return '先把它当作一个短语。结合前后文，试着换一种说法。';
  return '先读第一句，找出谁做了什么。把时间、地点和修饰语放到第二遍再读。'
}

export function articleGuide(item,data,api,path,signal){
  if(!item.intro&&!data.publicRevision)return null;
  const guide=document.createElement('details');
  guide.className='reading-guide';
  guide.innerHTML=`<summary>内容提要</summary><p dir="auto"></p><small></small><button class="secondary">用 DeepSeek 总结</button>`;
  const body=guide.querySelector('p'),note=guide.querySelector('small'),button=guide.querySelector('button');
  body.textContent=item.intro||'';
  button.hidden=!data.publicRevision;
  if(button.hidden)return guide;
  const long=Array.from(data.text).length>6000;
  note.textContent=long?'点击后只发送这篇公开文章的开头、中段和末尾，共 6000 字。':'点击后只发送这篇公开文章的正文。';
  button.onclick=async()=>{
    button.disabled=true;button.textContent='正在总结…';
    try{
      const answer=await api(path+'/summary',{revision:data.publicRevision},{signal});
      if(signal.aborted)return;
      body.textContent=answer.summary;
      note.textContent=long?'DeepSeek 根据三段节选整理':'DeepSeek 根据正文整理';
      button.hidden=true
    }catch(e){
      if(signal.aborted)return;
      note.textContent=e.message;
      button.textContent='重试 DeepSeek 总结';button.disabled=false
    }
  };
  return guide
}

export function enableTranslation(host,sc,api,path,warn){
  const button=host.querySelector('#translate');
  const dialog=host.querySelector('#translation');
  const submit=dialog.querySelector('.do-translate');
  const hint=dialog.querySelector('.ask-hint'),clue=dialog.querySelector('.clue');
  const note=dialog.querySelector('small'),result=dialog.querySelector('.translated');
  const original=dialog.querySelector('.passage'),select=dialog.querySelector('select');
  const retry=dialog.querySelector('.recall');
  let current,task,saved;
  const selected=()=>bounds(sc,current.text);
  button.onpointerdown=()=>{try{saved=selected()}catch(error){saved=error}};
  dialog.onclose=()=>{task?.abort();original.textContent=result.textContent=clue.textContent='';saved=null};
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
    result.textContent='';result.hidden=false;
    const tip=englishClue(piece);
    dialog.querySelector('h3').textContent=tip?'英文助读':'翻译';
    clue.textContent=tip;clue.hidden=!tip;
    hint.hidden=!tip||!revision;hint.disabled=false;hint.textContent='讲解这句';
    if(!/\s/.test(piece.trim()))hint.textContent='提示词义';
    retry.hidden=true;
    select.value=language(piece);
    const native=typeof globalThis.Translator?.create==='function';
    select.hidden=Boolean(revision)||!native;
    note.textContent=revision?'点击下方按钮，才将上方选段经家庭网关发给 DeepSeek。':
      native?'私人藏书仅在本机翻译，首次可能需要下载语言包。':'当前浏览器不支持本机翻译，可选中文字使用系统翻译。';
    submit.hidden=!revision&&!native;submit.disabled=false;
    submit.textContent=tip?'看译文':'翻译成中文';
    dialog.showModal();dialog.scrollTop=original.scrollTop=0;
    retry.onclick=()=>{
      result.hidden=!result.hidden;
      retry.textContent=result.hidden?'再看译文':'收起译文';
      if(result.hidden)dialog.scrollTop=0
    };
    async function request(isHint){
      const target=isHint?hint:submit, label=target.textContent;
      hint.disabled=submit.disabled=true;
      target.textContent=isHint?'正在讲解…':'翻译中…';
      const abort=new AbortController();task=abort;
      const {signal}=abort;
      let engine;
      try{
        let output;
        if(revision){
          const mode=isHint?'hint':'translate';
          const response=await api(path+'/translation',{unit,start,end,revision,mode},{signal});
          output=isHint?response.hint:response.translation
        }else{
          engine=await Translator.create({sourceLanguage:select.value,targetLanguage:'zh',signal,monitor(m){
            m.addEventListener('downloadprogress',e=>{if(!signal.aborted)submit.textContent='下载语言包 '+Math.round(e.loaded*100)+'%'})
          }});
          output=await engine.translate(piece,{signal})
        }
        if(signal.aborted)return;
        result.textContent='';hint.hidden=true;
        if(isHint){
          clue.textContent=output;
          note.textContent='DeepSeek 提示 · 试着自己读一遍，再对照译文。';
          clue.scrollIntoView({block:'nearest'});
          return
        }
        result.textContent=output;
        note.textContent=revision?'DeepSeek · 译文已缓存于家中':'本机翻译';
        submit.hidden=true;select.hidden=true;
        retry.hidden=!tip;retry.textContent='收起译文';
        result.scrollIntoView({block:'nearest'})
      }catch(e){
        if(signal.aborted)return;
        result.textContent=revision?e.message:'当前设备无法完成这段翻译，请检查语言选择或使用系统翻译。'
      }finally{
        engine?.destroy();
        if(!signal.aborted){target.textContent=label;hint.disabled=submit.disabled=false}
      }
    }
    hint.onclick=()=>request(true);
    submit.onclick=()=>request(false)
  };
  return (text='',unit=0,publicRevision='')=>{
    task?.abort();saved=null;
    current={text,unit,publicRevision};
    button.hidden=!text.trim();
    button.textContent=englishClue(text.slice(0,520))?'英文助读':'翻译'
  }
}
