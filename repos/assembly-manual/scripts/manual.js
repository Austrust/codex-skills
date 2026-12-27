(()=>{
const [name,rev,scenes,views,components]=manualData,$=id=>document.getElementById('am-'+id),pages=[...document.querySelectorAll('.am-page')],key=JSON.stringify(['am',name,rev]);
const cover=$('cover');
const state={i:cover?-1:0,ok:[],checks:[],notes:[],records:[]};let storage=true,run=0;
try{Object.assign(state,JSON.parse(localStorage.getItem(key)||'{}'))}catch{storage=false}
let artist,stopView;
function filled(c){
 if(c.type==='checkbox')return c.checked;
 const value=c.value.trim();
 if(c.dataset.expected)return value===c.dataset.expected;
 return !!value&&!/^(未测|待测|待核|未完成|失败|不通过|不合格|异常|NG\b|FAIL\b|[-—]+$)/i.test(value);
}
function complete(i){return i>=0&&[...pages[i].querySelectorAll('input')].every(filled)}
const ordered=pages.some(p=>p.querySelector('.am-record'));
function save(){try{localStorage.setItem(key,JSON.stringify(state))}catch{storage=false}
 $('status').textContent=storage?'进度保存在当前浏览器。':'无法自动保存，关闭前请导出记录。';
 $('progress').textContent=`${state.ok.filter(Boolean).length} / ${pages.length} 已验收`;
 const pending=ordered?pages.findIndex((p,i)=>i<state.i&&!state.ok[i]):-1;
 $('confirm').disabled=!complete(state.i)||pending>=0;
 if(pending>=0)$('status').textContent+=` 预览中，先核对第 ${pending+1} 步。`;
 else if(state.i>=0&&[...pages[state.i].querySelectorAll('.am-record input')].some(c=>!filled(c)))$('status').textContent+=' 请填全记录并复核不符项。';
 $('confirm').textContent=state.ok[state.i]?'取消本步验收':'确认验收'+(state.i<pages.length-1?'并继续':'');
 pages.forEach((p,i)=>$('menu').options[i+Number(!!cover)].textContent=`${state.ok[i]?'✓ ':''}${i+1}　${p.querySelector('h2').textContent}`)}
function mount(p,models){
 const axial=models.every(m=>[0,2].every(i=>m.at[i]===models[0].at[i]&&m.off[i]===models[0].off[i]));
 function visible(m,f){
  if(!axial||!m.shaft)return m.vertices;
  let lo=m.vertices[0][1],hi=m.vertices.at(-1)[1];
  for(const socket of models){
   if(socket.bore!==m.shaft)continue;
   const delta=(socket.off[1]-m.off[1])*f;
   const bottom=socket.vertices[0][1]+delta,top=socket.vertices.at(-1)[1]+delta;
   if(bottom<=lo&&lo<top&&top<hi)lo=top;
   if(lo<bottom&&bottom<hi&&hi<=top)hi=bottom;
  }
  return m.vertices.map(([x,y,z])=>[x,Math.min(hi,Math.max(lo,y)),z]);
 }
 const holder=p.querySelector('.am-live');holder.innerHTML='<svg viewBox="0 0 640 334" role="img" aria-label="拖动旋转示意图"></svg><div class="am-controls"><button>回放</button><button data-start>对位</button><input aria-label="装配进度" type="range" min="0" max="100" value="0"><button data-end>就位</button><button aria-label="缩小">−</button><button aria-label="放大">＋</button><button>复位</button><button>静图</button></div>';
 const initialElevation=Number(holder.dataset.elevation)*Math.PI/180;
 let svg=holder.firstChild,slider=holder.querySelector('input'),[play,startPose,endPose,out,plus,reset,still]=holder.querySelectorAll('button'),zoom=1,az=.54,el=initialElevation;
 function draw(){const f=1-slider.value/100,sa=Math.sin(az),ca=Math.cos(az),sb=Math.sin(el),cb=Math.cos(el);
 function rot([x,y,z],o,t){x+=o[0]*t;y+=o[1]*t;z+=o[2]*t;let b=sa*x+ca*z;return [ca*x-sa*z,sb*b-cb*y,cb*b+sb*y]}
 let x1=Infinity,y1=Infinity,x2=-Infinity,y2=-Infinity;
 for(let m of models)for(let v of m.vertices)for(let u of [0,1]){let [x,y]=rot(v,m.off,u);x1=Math.min(x1,x);x2=Math.max(x2,x);y1=Math.min(y1,y);y2=Math.max(y2,y)}
 let k=zoom*Math.min(355/(x2-x1),294/(y2-y1));function project(v,o){let [x,y,z]=rot(v,o,f);return [320+k*(x-(x1+x2)/2),167+k*(y-(y1+y2)/2),z]}
 let faces=[],labels=[];
 for(let m of models){
  let pts=visible(m,f).map(v=>project(v,m.off)),layer=axial?sb*(m.at[1]+m.off[1]*f):0;
  m.faces.forEach(indices=>{
   let q=indices.map(i=>pts[i]);
   let light=indices.every(i=>m.vertices[i][1]===m.vertices[indices[0]][1])?1:.74;
   faces.push([layer,q.reduce((s,v)=>s+v[2],0)/q.length,`<polygon points="${q.map(v=>v.slice(0,2).join(',')).join(' ')}" fill="${m.color}" stroke="${m.curved?m.color:'#26444d'}" stroke-width="0.9" style="filter:brightness(${light})"/>`]);
  });
  if(m.label){
   let target=m.at.slice();
   if(axial&&!m.shaft&&!m.bore)target[0]-=(target[0]-m.vertices[0][0])*.65;
   labels.push([...project(target,m.off),m.label]);
  }
 }
 svg.innerHTML=faces.sort((a,b)=>a[0]-b[0]||a[1]-b[1]).map(v=>v[2]).join('');
 const byY=(a,b)=>a[1]-b[1],cut=Math.ceil(labels.length/2);
 labels.sort((a,b)=>a[0]-b[0]||byY(a,b));
 labels.slice(0,cut).sort(byY).concat(labels.slice(cut).sort(byY)).forEach(([x,y,z,label],i)=>{
 let right=i>=cut,tx=right?509:131,ty=334*(1+(right?i-cut:i))/(1+(right?labels.length-cut:cut));svg.insertAdjacentHTML('beforeend',`<path d="M${x} ${y}L${tx} ${ty}" stroke="#193645" stroke-width="2"/><circle cx="${x}" cy="${y}" r="4" fill="#163948"/><text x="${tx+(right?5:-5)}" y="${ty+7}" font-size="23" text-anchor="${right?'start':'end'}"/>`);svg.lastChild.textContent=label})}
 function stop(){cancelAnimationFrame(run);run=0;play.textContent='回放'}
 play.onclick=()=>{if(run)return stop();let start=performance.now();play.textContent='暂停';function tick(t){slider.value=Math.min(100,(t-start)/22);draw();if(+slider.value<100)run=requestAnimationFrame(tick);else stop()}run=requestAnimationFrame(tick)};
  startPose.onclick=()=>{stop();slider.value=0;draw()};endPose.onclick=()=>{stop();slider.value=100;draw()};slider.oninput=()=>{stop();draw()};reset.onclick=()=>{stop();zoom=1;az=.54;el=initialElevation;slider.value=0;draw()};still.onclick=()=>{stop();let on=p.classList.toggle('am-3d');svg.style.display=on?'':'none';still.textContent=on?'静图':'三维';[slider,play,startPose,endPose,out,plus,reset].forEach(c=>c.disabled=!on)};
 const scale=n=>{zoom=Math.min(3,Math.max(.5,zoom*n));draw()};out.onclick=()=>scale(.84);plus.onclick=()=>scale(1.2);svg.onwheel=e=>{e.preventDefault();scale(Math.exp(-.001*e.deltaY))};
 let pointers=new Map();svg.onpointerdown=e=>{svg.setPointerCapture(e.pointerId);pointers.set(e.pointerId,e)};svg.onpointerup=svg.onpointercancel=e=>pointers.delete(e.pointerId);svg.onpointermove=e=>{let a=pointers.get(e.pointerId);if(!a)return;let b=[...pointers.values()].find(v=>v.pointerId!==e.pointerId);if(b){let dist=v=>Math.hypot(v.clientX-b.clientX,v.clientY-b.clientY);scale(dist(e)/Math.max(1,dist(a)))}else{az-=(e.clientX-a.clientX)*.01;el=Math.max(-1.55,Math.min(1.55,el+(e.clientY-a.clientY)*.01));draw()}pointers.set(e.pointerId,e)};
 draw();p.classList.add('am-3d')}
function go(i){
 if(stopView)stopView();
 if(cover){cover.classList.remove('am-3d');cover.querySelector('.am-live').replaceChildren()}
 cancelAnimationFrame(run);run=0;
 i=Math.min(pages.length-1,Math.max(cover?-1:0,Number.isInteger(i)?i:0));state.i=i;
 if(cover)cover.hidden=i!==-1;
 $('bottom').hidden=i===-1;
 pages.forEach((p,j)=>{p.classList.toggle('am-current',j===i);p.classList.remove('am-3d');p.querySelector('.am-live').replaceChildren()});let p=i===-1?cover:pages[i];
 if(views[i+1]&&!document.getElementById('am-proof')){
  try{artist??=createIllustrator(THREE,components);stopView=mountIllustration(p.querySelector('.am-live'),artist,views[i+1])}
  catch(err){p.querySelector('.am-live').replaceChildren();console.warn('三维不可用，显示静图',err)}
 }else if(scenes[i]?.length)mount(p,scenes[i]);
 $('menu').value=i;$('prev').disabled=i===(cover?-1:0);$('next').textContent=i<0?'开始装配':'下一步';$('next').disabled=i===pages.length-1;$('note').value=state.notes[i]||'';$('bom').open=i===-1;save();window.scrollTo(0,0)}
if(cover)$('menu').add(new Option('总览与备料',-1));
pages.forEach((p,i)=>{
 $('menu').add(new Option('',i));
 p.querySelectorAll('input[type=checkbox]').forEach((c,j)=>{
  state.checks[i]??=[];c.checked=!!state.checks[i][j];
  c.onchange=()=>{state.checks[i][j]=c.checked;if(!c.checked)invalidate(i);save()}
 });
 p.querySelectorAll('.am-record input[type=text]').forEach((c,j)=>{
  state.records[i]??=[];c.value=state.records[i][j]||'';if(c.value&&!filled(c))c.setAttribute('aria-invalid','true');
  c.oninput=()=>{state.records[i][j]=c.value;c.setAttribute('aria-invalid',String(!filled(c)));
   const row=c.closest('tr'),pass=row.querySelector('[type=checkbox]');
   pass.disabled=![...row.querySelectorAll('[type=text]')].every(filled);pass.checked=false;pass.onchange()}
 });
 p.querySelectorAll('.am-record tbody tr').forEach(row=>{
  const pass=row.querySelector('[type=checkbox]');
  pass.disabled=![...row.querySelectorAll('[type=text]')].every(filled);
  if(pass.disabled)pass.checked=false;
 });
 if(!complete(i)||(ordered&&!state.ok[i]))invalidate(i);
});
function invalidate(i){state.ok[i]=false;if(ordered)state.ok.fill(false,i)}
function entries(p){return [...p.querySelectorAll('.am-record input')].map(c=>c.getAttribute('aria-label')+'　'+(c.type==='checkbox'?(c.checked?'是':'否'):(c.value.trim()||'未填'))).join('\n')}
$('prev').onclick=()=>go(state.i-1);$('next').onclick=()=>go(state.i+1);$('menu').onchange=e=>go(+e.target.value);$('note').oninput=e=>{state.notes[state.i]=e.target.value;save()};$('confirm').onclick=()=>{let i=state.i;if(state.ok[i])invalidate(i);else state.ok[i]=true;if(state.ok[i]&&i<pages.length-1)go(i+1);else save()};function follow(e){let link=e.target.closest('a[href^=\"#am\"]');if(link){e.preventDefault();go(Number(link.hash.slice(3))-1)}}
$('bom').onclick=follow;if(cover)cover.onclick=follow;
$('save').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([name+' '+rev+'\n'+pages.map((p,i)=>`${i+1} ${p.querySelector('h2').textContent}　${state.ok[i]?'通过':'待核'}\n${entries(p)}\n${state.notes[i]||''}`).join('\n')],{type:'text/plain'}));a.download=name+'-'+rev+'-记录.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)};
const popup=document.createElement('dialog');popup.id='am-pop';document.body.append(popup);popup.onclick=()=>popup.close();document.querySelectorAll('.am-item img,#am-bom img,.am-still img').forEach(img=>img.onclick=()=>{popup.replaceChildren(img.cloneNode());popup.showModal()});go(state.i);document.body.classList.add('am-active');$('bar').hidden=false;window.addEventListener('beforeprint',()=>{$('bom').dataset.open=String($('bom').open);$('bom').open=true});window.addEventListener('afterprint',()=>{$('bom').open=$('bom').dataset.open==='true'});
})();
