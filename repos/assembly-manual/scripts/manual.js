(()=>{
const [name,rev,scenes]=manualData,$=id=>document.getElementById('am-'+id),pages=[...document.querySelectorAll('.am-page')],key=JSON.stringify(['am',name,rev]);
const state={i:0,ok:[],checks:[],notes:[]};let storage=true,run=0;
try{Object.assign(state,JSON.parse(localStorage.getItem(key)||'{}'))}catch{storage=false}
function save(){try{localStorage.setItem(key,JSON.stringify(state))}catch{storage=false}
 $('status').textContent=storage?'进度保存在当前浏览器。':'无法自动保存，关闭前请导出记录。';
 $('progress').textContent=`${state.ok.filter(Boolean).length} / ${pages.length} 已验收`;
 $('confirm').disabled=![...pages[state.i].querySelectorAll('input[type=checkbox]')].every(c=>c.checked);
 $('confirm').textContent=state.ok[state.i]?'取消本步验收':'确认验收'+(state.i<pages.length-1?'并继续':'');
 pages.forEach((p,i)=>$('menu').options[i].textContent=`${state.ok[i]?'✓ ':''}${i+1}　${p.querySelector('h2').textContent}`)}
function mount(p,models){
 const holder=p.querySelector('.am-live');holder.innerHTML='<svg viewBox="0 0 640 334" role="img" aria-label="拖动旋转示意图"></svg><div class="am-controls"><button>回放</button>拆<input aria-label="装配进度" type="range" min="0" max="100" value="0">装<button aria-label="缩小">−</button><button aria-label="放大">＋</button><button>复位</button><button>静图</button></div>';
 let svg=holder.firstChild,slider=holder.querySelector('input'),[play,out,plus,reset,still]=holder.querySelectorAll('button'),zoom=1,az=.54,el=.54;
 function draw(){const f=1-slider.value/100,sa=Math.sin(az),ca=Math.cos(az),sb=Math.sin(el),cb=Math.cos(el);
 function rot([x,y,z],o,t){x+=o[0]*t;y+=o[1]*t;z+=o[2]*t;let b=sa*x+ca*z;return [ca*x-sa*z,sb*b-cb*y,cb*b+sb*y]}
 let x1=Infinity,y1=Infinity,x2=-Infinity,y2=-Infinity;
 for(let m of models)for(let v of m.vertices)for(let u of [0,1]){let [x,y]=rot(v,m.off,u);x1=Math.min(x1,x);x2=Math.max(x2,x);y1=Math.min(y1,y);y2=Math.max(y2,y)}
 let k=zoom*Math.min(355/(x2-x1),294/(y2-y1));function project(v,o){let [x,y,z]=rot(v,o,f);return [320+k*(x-(x1+x2)/2),167+k*(y-(y1+y2)/2),z]}
 let faces=[],labels=[];for(let m of models){let pts=m.vertices.map(v=>project(v,m.off));m.faces.forEach((indices,j)=>{let q=indices.map(i=>pts[i]);faces.push([q.reduce((s,v)=>s+v[2],0)/q.length,`<polygon points="${q.map(v=>v.slice(0,2).join(',')).join(' ')}" fill="${m.color}" stroke="#26444d" stroke-width="1.35" style="filter:brightness(${j===1?1:j%2?.77:.92})"/>`])});if(m.label)labels.push([...project(m.at,m.off),m.label])}
 svg.innerHTML=faces.sort((a,b)=>a[0]-b[0]).map(v=>v[1]).join('');labels.sort((a,b)=>a[1]-b[1]).forEach(([x,y,z,label],i)=>{let right=i%2,tx=right?509:131,ty=334*(1+Math.floor(i/2))/(Math.ceil(labels.length/2)+1);svg.insertAdjacentHTML('beforeend',`<path d="M${x} ${y}L${tx} ${ty}" stroke="#193645" stroke-width="2"/><circle cx="${x}" cy="${y}" r="4" fill="#163948"/><text x="${tx+(right?5:-5)}" y="${ty+7}" font-size="22" text-anchor="${right?'start':'end'}"/>`);svg.lastChild.textContent=label})}
 function stop(){cancelAnimationFrame(run);run=0;play.textContent='回放'}
 play.onclick=()=>{if(run)return stop();let start=performance.now();play.textContent='暂停';function tick(t){slider.value=Math.min(100,(t-start)/22);draw();if(+slider.value<100)run=requestAnimationFrame(tick);else stop()}run=requestAnimationFrame(tick)};
 slider.oninput=()=>{stop();draw()};reset.onclick=()=>{stop();zoom=1;az=el=.54;slider.value=0;draw()};still.onclick=()=>{stop();let on=p.classList.toggle('am-3d');svg.style.display=on?'':'none';still.textContent=on?'静图':'三维';[slider,play,out,plus,reset].forEach(c=>c.disabled=!on)};
 const scale=n=>{zoom=Math.min(3,Math.max(.5,zoom*n));draw()};out.onclick=()=>scale(.84);plus.onclick=()=>scale(1.2);svg.onwheel=e=>{e.preventDefault();scale(Math.exp(-.001*e.deltaY))};
 let pointers=new Map();svg.onpointerdown=e=>{svg.setPointerCapture(e.pointerId);pointers.set(e.pointerId,e)};svg.onpointerup=svg.onpointercancel=e=>pointers.delete(e.pointerId);svg.onpointermove=e=>{let a=pointers.get(e.pointerId);if(!a)return;let b=[...pointers.values()].find(v=>v.pointerId!==e.pointerId);if(b){let dist=v=>Math.hypot(v.clientX-b.clientX,v.clientY-b.clientY);scale(dist(e)/Math.max(1,dist(a)))}else{az-=(e.clientX-a.clientX)*.01;el=Math.max(-1.55,Math.min(1.55,el+(e.clientY-a.clientY)*.01));draw()}pointers.set(e.pointerId,e)};
 draw();p.classList.add('am-3d')}
function go(i){cancelAnimationFrame(run);run=0;i=Math.min(pages.length-1,Math.max(0,i||0));state.i=i;pages.forEach((p,j)=>{p.classList.toggle('am-current',j===i);p.classList.remove('am-3d');p.querySelector('.am-live').replaceChildren()});let p=pages[i];if(scenes[i].length)mount(p,scenes[i]);$('menu').value=i;$('prev').disabled=!i;$('next').disabled=i===pages.length-1;$('note').value=state.notes[i]||'';$('bom').open=false;save();window.scrollTo(0,0)}
pages.forEach((p,i)=>{$('menu').add(new Option('',i));p.querySelectorAll('input').forEach((c,j)=>{state.checks[i]??=[];c.checked=!!state.checks[i][j];c.onchange=()=>{state.checks[i][j]=c.checked;if(!c.checked)state.ok[i]=false;save()}})});
$('prev').onclick=()=>go(state.i-1);$('next').onclick=()=>go(state.i+1);$('menu').onchange=e=>go(+e.target.value);$('note').oninput=e=>{state.notes[state.i]=e.target.value;save()};$('confirm').onclick=()=>{let i=state.i;state.ok[i]=!state.ok[i];if(state.ok[i]&&i<pages.length-1)go(i+1);else save()};$('bom').onclick=e=>{if(e.target.hash){e.preventDefault();go(Number(e.target.hash.slice(3))-1)}};
$('save').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([name+' '+rev+'\n'+pages.map((p,i)=>`${i+1} ${p.querySelector('h2').textContent}　${state.ok[i]?'通过':'待核'}\n${state.notes[i]||''}`).join('\n')],{type:'text/plain'}));a.download=name+'-'+rev+'-记录.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)};
const popup=document.createElement('dialog');popup.id='am-pop';document.body.append(popup);popup.onclick=()=>popup.close();document.querySelectorAll('.am-item img').forEach(img=>img.onclick=()=>{popup.replaceChildren(img.cloneNode());popup.showModal()});go(state.i);document.body.classList.add('am-active');$('bar').hidden=$('bottom').hidden=false;
})();
