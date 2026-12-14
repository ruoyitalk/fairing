// Pure models, shared by the reader and the standalone, offline edition.
export const labs = {
  time: ['工作与自我', '省下的时间，最后归谁？', '每周少做 350 分钟重复劳动，扣掉维护，再给自己留两成，最后拿回的是 61 分钟。'],
  life: ['人工生命', '五个方块，怎么自己走了？', '没有一个格子会移动。四轮之后，相同的图案却向右下方挪了一格。'],
  vote: ['虚拟社会', '只改表决顺序，三个方案都能赢', '居民没有改票。只要改一改谁最后上场，就能选出三个不同的赢家。'],
  road: ['城市交通', '开通一条近路，全城反而慢了', '全开时人均多花 5 分钟。只放行 1,000 辆，平均最快，另外 2,000 辆却更慢了。']
};

export function budget(count, before, after, upkeep, build, percent) {
  const gross=count*(before-after), net=gross-upkeep;
  return {gross,net,owned:Math.max(0,net)*percent/100, weeks:net>0?build/net:null};
}

export function traffic(quota) {
  const load=(3000+quota)/2, normal=load/100+40, tunnel=2*load/100;
  return {load,normal,tunnel,mean:((3000-quota)*normal+quota*tunnel)/3000};
}

export const ballots=[['图书馆','球场','夜市'],['球场','夜市','图书馆'],['夜市','图书馆','球场']];
export function election(last) {
  const [a,b]=ballots[0].filter(x=>x!==last);
  function round(x,y) {
    const n=ballots.filter(v=>v.indexOf(x)<v.indexOf(y)).length;
    return {x,y,n,winner:n>1?x:y};
  }
  const first=round(a,b);
  return [first,round(first.winner,last)];
}

export function life(step, remove) {
  let state=new Set(remove?[15,29,40,41]:[15,29,40,41,42]);
  // The grid is 13 by 13. Cells outside the visible grid stay empty.
  for (let k=0;k<step;k++) {
    const next=new Set();
    for (let i=0;i<169;i++) {
      let n=0;
      for(let y=-1;y<=1;y++)for(let x=-1;x<=1;x++){
        const col=i%13+x;
        if ((x||y)&&col>=0&&col<13&&state.has(i+13*y+x)) n++;
      }
      if(n===3||n===2&&state.has(i))next.add(i);
    }
    state=next;
  }
  return [...state];
}

const digits=n=>Number(n.toFixed(1)).toLocaleString('zh-CN');
const meter=(label,n,max,unit)=>`<div class="lx-line"><span>${label}</span>
  <span class="lx-track"><i style="width:${Math.max(0,100*n/max)}%"></i></span>
  <b>${digits(n)} ${unit}</b></div>`;

const inputs=[
  ['每周做几次',10,100000],['原来每次用时（分钟）',40,10080],
  ['现在每次含复核（分钟）',5,10080],['每周维护（分钟）',45,10080],
  ['前期开发（小时）',8,100000],['归自己支配（%）',20,100]
];
function time(root) {
  root.innerHTML=`<div class="lx-fields">${inputs.map(([name,n,max])=>
    `<label>${name}<input type="number" required step="any" min="0" max="${max}" value="${n}"></label>`).join('')}</div>
    <div class="lx-result" aria-live="polite"></div><small>假设每周工作量固定，只算投入的时间。回本按全部净节省计算，归自己的时间单独列出。</small>`;
  const fields=[...root.querySelectorAll('input')], out=root.querySelector('.lx-result');
  root.oninput=()=>{
    if(fields.some(x=>!x.validity.valid)){
      out.textContent='请填入范围内的非负数，比例最高 100%。';return;
    }
    const [count,before,after,upkeep,build,percent]=fields.map(x=>x.valueAsNumber);
    const b=budget(count,before,after,upkeep,build*60,percent);
    if(b.net<=0){
      out.textContent=(b.net===0?'省下的时间全用在维护上了。':'每周反而多花 '+digits(-b.net)+' 分钟。')+' 按现在的用法还省不出时间。';
      return;
    }
    const payoff=!build?'无需前期投入':b.weeks<0.1?'不到 0.1 周回本':'约 '+digits(b.weeks)+' 周回本';
    out.innerHTML=meter('每周省下',b.gross,b.gross,'分钟')+meter('扣除维护',b.net,b.gross,'分钟')+
      meter('自己支配',b.owned,b.gross,'分钟')+`<strong>${payoff} · 一年净省 ${digits(b.net*52/60-build)} 小时</strong>`;
  };
  root.oninput();
}

function road(root) {
  root.innerHTML=`<label>隧道名额　<output></output><input type="range" aria-label="隧道名额" min="0" max="3000" step="100" value="1000"></label>
    <div class="lx-actions"><button data-q="0">封闭</button><button data-q="1000">平均最快</button><button data-q="3000">全开</button></div>
    <div class="lx-result" aria-live="polite"></div>
    <small>这座假想城市每天有 3,000 辆车。上下两条路各有一段固定 40 分钟，另一段每 100 辆耗时 1 分钟。走单向隧道可串起两段随车流变化的路，隧道本身不耗时。其余车辆平分原路。</small>`;
  const slider=root.querySelector('input');
  root.oninput=()=>{
    const q=Number(slider.value), {normal,tunnel,mean}=traffic(q);
    root.querySelector('output').value=digits(q)+' 辆';
    root.querySelector('.lx-result').innerHTML=meter('封闭时',55,70,'分')+meter('全城平均',mean,70,'分')+
      (q<3000?meter('原路',normal,70,'分'):'')+(q?meter('隧道',tunnel,70,'分'):'')+
      '<strong>'+(!q?'大家都用 55 分钟':q===3000?'所有人都比封闭时多花 5 分钟':
      digits(3000-q)+' 辆走原路，多花 '+digits(normal-55)+' 分钟')+'</strong>';
  };
  root.querySelectorAll('button').forEach(b=>b.onclick=()=>{slider.value=b.dataset.q;root.oninput()});
  root.oninput();
}

function vote(root) {
  root.innerHTML=`<p>小镇有一块空地。三组居民人数相同，选择从左到右排列。</p>
    <div class="lx-ballots">${ballots.map((b,i)=>'<p>第 '+(i+1)+' 组　'+b.join(' › ')+'</p>').join('')}</div>
    <label>哪一项留到决赛？<select>${ballots[0].map(x=>'<option>'+x+'</option>').join('')}</select></label>
    <div class="lx-result" aria-live="polite"></div><small>另外两项先表决，胜者再和留下的方案比。每轮各组都投给自己更喜欢的那一个。</small>`;
  const select=root.querySelector('select');
  select.onchange=()=>{
    const rounds=election(select.value);
    root.querySelector('.lx-result').innerHTML=rounds.map(({x,y,n},i)=>
      '<p>'+(i?'决赛':'初选')+'　'+x+'　'+n+' ∶ '+(3-n)+'　'+y+'</p>').join('')+
      '<strong>最后建成了'+rounds[1].winner+'</strong>';
  };
  select.onchange();
}

function living(root) {
  root.innerHTML=`<div class="lx-board"><div class="lx-cells" role="img"></div>
    <div><label>第 <output></output> 轮<input aria-label="演化轮数" type="range" min="0" max="32" value="4"></label>
    <label class="lx-choice"><input type="checkbox"> 拿走起点右下角的一格</label>
    <p class="lx-result" aria-live="polite"></p>
    <small>浅色标出起点。周围八格里有三个亮点时，这一格会亮。有两个就保持原样，其他情况熄灭。所有格子同时更新。</small></div></div>`;
  const [slider,missing]=root.querySelectorAll('input'), board=root.querySelector('.lx-cells');
  root.oninput=()=>{
    const n=Number(slider.value), start=life(0,missing.checked), active=life(n,missing.checked);
    root.querySelector('output').value=n;
    board.innerHTML=Array.from({length:169},(_,i)=>'<i class="'+(active.includes(i)?'on':start.includes(i)?'was':'')+'"></i>').join('');
    const message=active.length+' 个亮点'+(!missing.checked&&n%4===0?'，向右下移动了 '+n/4+' 格':'');
    board.setAttribute('aria-label','第 '+n+' 轮，'+message);
    root.querySelector('.lx-result').textContent=message;
  };
  root.oninput();
}

export function mountLab(root,key) {
  const [topic,title,result]=labs[key];
  root.innerHTML=`<section class="lx"><small>${topic}</small><h2>${title}</h2><p class="lx-lead">${result}</p><div class="lx-demo"></div></section>`;
  ({time,life:living,vote,road})[key](root.querySelector('.lx-demo'));
}
