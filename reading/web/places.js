// Keep explicit bookmarks separate from the debounced reading-position writes.
export function readingPlaces(host,work,preview,api,warn,visit) {
  const pin=host.querySelector('#pin'),picker=host.querySelector('#toc');
  const back=host.querySelector('#return-place');
  const path='/works/'+work.id+'/bookmarks';
  let marks=preview?[]:work.bookmarks||[],here,origin,writing,outline,optionsKey;
  pin.hidden=preview;
  pin.disabled=true;
  function selected(){
    return here&&marks.find(({position:p})=>{
      if(p.unit!==here.unit)return false;
      if(['comic','pdf'].includes(here.mode))return true;
      if(p.cfi&&here.cfi)return p.cfi===here.cfi;
      return Math.abs(here.offset-p.offset)<0.0005
    })
  }
  function icon(){
    const filled=Boolean(selected());
    const label=filled?'移除书签':'添加书签';
    pin.disabled=!here||!!writing;
    if(pin.title===label)return;
    pin.title=label;
    pin.setAttribute('aria-label',label);
    pin.setAttribute('aria-pressed',String(filled))
  }
  function menu(){
    if(!outline)return;
    const {toc,total,unit,mode}=outline;
    const single=total<2&&mode!=='epub';
    back.hidden=!origin;
    picker.hidden=single&&!marks.length;
    host.querySelector('.end').hidden=picker.hidden&&!origin;
    if(picker.hidden)return;
    const count=Math.min(12000,total);
    if(!optionsKey||optionsKey.toc!==toc||optionsKey.count!==count||optionsKey.marks!==marks){
      const group=document.createElement('optgroup');
      group.label=mode==='comic'||mode==='pdf'?'跳页':'目录';
      const label=i=>toc[i]||('第 '+(i+1)+' 页');
      if(single)group.append(new Option('书签 · '+marks.length,String(unit)));
      else for(let i=0;i<count;i++)group.append(new Option(label(i),String(i)));
      picker.replaceChildren(group);
      if(marks.length){
        const pins=document.createElement('optgroup');
        pins.label='书签';
        for(const {id,position} of marks){
          const progress=position.percent.toFixed(1).replace(/\.0$/,'')+'%';
          const text=single?progress:label(position.unit)+' · '+progress;
          pins.append(new Option(text,'pin-'+id))
        }
        picker.append(pins)
      }
      optionsKey={toc,count,marks}
    }
    picker.value=String(unit)
  }
  function jump(target,remember){
    if(!target)return;
    if(remember){
      if(!here)return;
      origin??=here
    }else origin=null;
    back.hidden=!origin;
    visit(target)
  }
  picker.onchange=()=>{
    const value=picker.value;
    picker.value=String(outline.unit);
    if(value.startsWith('pin-'))jump(marks.find(b=>b.id===value.slice(4))?.position,true);
    else if(Number(value)!==outline.unit)jump({unit:Number(value),mode:outline.mode,offset:0},true)
  };
  back.onclick=()=>jump(origin,false);
  pin.onclick=async()=>{
    if(preview||writing||!here)return;
    const mark=selected();
    const edit=mark?{id:mark.id,action:'remove'}:
      {id:crypto.randomUUID().replaceAll('-',''),action:'add',position:here};
    pin.disabled=true;
    writing=api(path,edit,{keepalive:true}).then(result=>{
      marks=result.bookmarks;
      menu();
      warn(mark?'已移除书签':'已添加书签')
    }).catch(()=>warn('书签未能同步，请稍后重试')).finally(()=>{writing=null;icon()});
    await writing
  };
  return {
    setPosition(pos){here=pos;icon()},
    navigate(view){outline=view;menu()},
    settle(){return writing}
  }
}
