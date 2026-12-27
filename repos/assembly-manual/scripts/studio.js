// One reusable WebGL context. The same camera and labels produce the paper stills.
function createIllustrator(T, components) {
  const render = new T.WebGLRenderer({antialias:true, preserveDrawingBuffer:true});
  const canvas = document.createElement('canvas'), ctx = canvas.getContext('2d');
  const camera = new T.OrthographicCamera(-1,1,1,-1,.01,10000);
  const vec = a => new T.Vector3(...a), rad = Math.PI/180;
  const resources = new Set();
  let scene, moving, view, center, extent;
  function add(parent, obj) {
    let item;
    if(obj.use) {
      item = new T.Group();
      components[obj.use].forEach(child=>add(item,child));
    } else {
      let geometry;
      if(obj.path) {
        const curve=new T.CatmullRomCurve3(obj.path.map(vec));
        geometry=new T.TubeGeometry(curve,Math.max(12,obj.path.length*5),obj.radius,10,false);
      } else if(obj.shape==='cylinder') {
        geometry=new T.CylinderGeometry(obj.size[0]/2,obj.size[0]/2,obj.size[1],32);
      } else if(obj.shape==='ring') {
        const form=new T.Shape(), hole=new T.Path();
        form.absarc(0,0,obj.size[0]/2,0,Math.PI*2,false);
        hole.absarc(0,0,obj.bore/2,0,Math.PI*2,true);form.holes.push(hole);
        geometry=new T.ExtrudeGeometry(form,{depth:obj.size[1],bevelEnabled:false});
        geometry.center().rotateX(-Math.PI/2);
      } else geometry=new T.BoxGeometry(...obj.size);
      const material=new T.MeshStandardMaterial({color:obj.color||'#537884',roughness:.66,metalness:.08});
      item=new T.Mesh(geometry,material);resources.add(geometry);resources.add(material);
      if(!obj.path && !obj.shape){
        const edges=new T.EdgesGeometry(geometry),ink=new T.LineBasicMaterial({color:0x173645,transparent:true,opacity:.34});
        item.add(new T.LineSegments(edges,ink));resources.add(edges);resources.add(ink);
      }
    }
    item.position.copy(vec(obj.at||[0,0,0]));
    item.rotation.set(...(obj.turn||[0,0,0]).map(n=>n*rad));
    parent.add(item);
    if(obj.offset?.some(Boolean))moving.push([item,item.position.clone(),vec(obj.offset)]);
    return item;
  }
  function progress(t,index){return view.sequential?Math.min(1,t*moving.length-index):t}
  function pose(t){
    moving.forEach(([object,at,off],index)=>{
      const phase=progress(t,index);
      object.visible=phase>0||index===0||!view.sequential;
      object.position.copy(at).addScaledVector(off,1-Math.max(0,phase));
    });
  }
  function direction(a,b){return vec([Math.sin(a)*Math.cos(b),Math.sin(b),Math.cos(a)*Math.cos(b)])}
  function setup(spec){
    resources.forEach(x=>x.dispose());resources.clear();moving=[];view=spec;
    scene=new T.Scene();scene.background=new T.Color('#f1f5f8');
    const root=new T.Group();scene.add(root);spec.objects.forEach(o=>add(root,o));
    scene.add(new T.HemisphereLight(0xffffff,0xdbe7f2,1.65));
    const key=new T.DirectionalLight(0xfffaf5,1.94);key.position.set(4,8,3);scene.add(key);
    const fill=new T.DirectionalLight(0xd7ebff,.9);fill.position.set(-5,2,-4);scene.add(fill);
    const bounds=new T.Box3(), points=[];
    for(const t of [0,1]){
      pose(t);root.updateMatrixWorld(true);
      root.traverse(node=>{if(node.isMesh){
        node.geometry.computeBoundingBox();const {min,max}=node.geometry.boundingBox;
        for(let x of [min.x,max.x])for(let y of [min.y,max.y])for(let z of [min.z,max.z]){
          const p=vec([x,y,z]).applyMatrix4(node.matrixWorld);points.push(p);bounds.expandByPoint(p);
        }
      }});
    }
    center=bounds.getCenter(new T.Vector3());
    const [a,b]=(spec.camera||[24,26]).map(x=>x*rad);
    const front=direction(a,b),right=vec([Math.cos(a),0,-Math.sin(a)]),up=front.clone().cross(right);
    extent=Math.max(...points.map(p=>{const q=p.clone().sub(center);return Math.max(Math.abs(q.dot(right))/.72,Math.abs(q.dot(up))/.76*2)}));
    return {a,b,t:spec.pose??(moving.length?0:1),moving:!!moving.length,count:moving.length};
  }
  function draw({a,b,t,zoom=1,labels=true},width=1440,height=720){
    pose(t);
    if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;render.setSize(width,height,false)}
    const size=extent/zoom, dist=extent*6;
    camera.position.copy(center).addScaledVector(direction(a,b),dist);camera.lookAt(center);
    Object.assign(camera,{left:-size,right:size,top:size*height/width,bottom:-size*height/width,far:dist*3});
    camera.updateProjectionMatrix();render.render(scene,camera);ctx.drawImage(render.domElement,0,0);
    if(labels)for(const [index,arrow] of (view.arrows||[]).entries()){
      const phase=progress(t,index);
      if(phase>=.92||phase<0||(phase===0&&index>0&&view.sequential))continue;
      const [from,to]=arrow.map(point=>vec(point).project(camera));
      const x=(1+to.x)*width/2,y=(1-to.y)*height/2,dx=(from.x-to.x)*width/2,dy=(to.y-from.y)*height/2;
      const len=Math.hypot(dx,dy);if(len<width*.025)continue;
      ctx.save();ctx.translate(x,y);ctx.rotate(Math.atan2(dy,dx));
      const r=width*.014;ctx.beginPath();ctx.moveTo(len,0);ctx.lineTo(0,0);ctx.lineTo(r,-r*.65);ctx.moveTo(0,0);ctx.lineTo(r,r*.65);
      ctx.lineWidth=r*.55;ctx.strokeStyle='white';ctx.stroke();ctx.lineWidth=r*.32;ctx.strokeStyle='#ae400d';ctx.stroke();ctx.restore();
    }
    if(labels)for(const m of view.marks||[]){
      const phase=m.order?progress(t,m.order-1):t;
      if(phase<0||(phase===0&&m.order>1))continue;
      const pt=vec(m.at).addScaledVector(vec(m.offset||[0,0,0]),1-phase).project(camera);
      const x=(1+pt.x)*width/2,y=(1-pt.y)*height/2;
      if(x<0||x>width||y<0||y>height)continue;
      const u=m.pin[0]*width,v=m.pin[1]*height,fs=width/38;
      ctx.font=`bold ${fs}px sans-serif`;ctx.textAlign='center';ctx.textBaseline='middle';
      const w=ctx.measureText(m.text).width+fs*.8,h=fs*1.55;
      const tx=Math.min(width-w/2-3,Math.max(w/2+3,u)),ty=Math.min(height-h/2-3,Math.max(h/2+3,v));
      ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(tx,ty);ctx.lineWidth=fs*.12;ctx.strokeStyle='#fff';ctx.stroke();
      ctx.lineWidth=fs*.064;ctx.strokeStyle='#173a49';ctx.stroke();
      ctx.beginPath();ctx.arc(x,y,fs*.16,0,Math.PI*2);ctx.fillStyle='#dd6221';ctx.fill();ctx.strokeStyle='#fff';ctx.stroke();
      ctx.fillStyle='#103545';ctx.beginPath();ctx.roundRect(tx-w/2,ty-h/2,w,h,fs*.18);ctx.fill();
      ctx.fillStyle='white';ctx.fillText(m.text,tx,ty);
    }
    return canvas;
  }
  return {setup,draw,canvas};
}

function mountIllustration(holder, artist, spec){
  const initial=artist.setup(spec);let current={...initial},frame=0;
  const ui=document.createElement('div');ui.className='am-controls';
  ui.innerHTML='<button>回放</button><button data-start>对位</button><input type="range" aria-label="装配进度" min="0" max="100"><button data-end>就位</button><button>−</button><button>＋</button><button>复位</button><button>标注</button><button>静图</button>';
  const [play,start,end,minus,plus,reset,labels,still]=ui.querySelectorAll('button'),range=ui.querySelector('input');
  const canvas=artist.canvas;
  function draw(){range.value=Math.round(current.t*100);artist.draw(current,1080,holder.clientWidth<600?680:540)}
  function stop(){cancelAnimationFrame(frame);frame=0;play.textContent='回放'}
  function set(t){stop();current.t=t;draw()}
  holder.replaceChildren(canvas,ui);canvas.hidden=false;draw();holder.parentNode.classList.add('am-3d');
  const first=spec.sequential?1/initial.count:1;
  play.onclick=()=>{
    if(frame)return stop();
    const time=performance.now(),from=current.t===1?0:current.t;
    const until=from<first?first:1;
    play.textContent='暂停';
    function tick(now){
      current.t=Math.min(until,from+Math.max(0,now-time)*first/1800);
      draw();
      if(current.t<until)frame=requestAnimationFrame(tick);
      else {stop();if(until<1)play.textContent='继续演示'}
    }
    frame=requestAnimationFrame(tick);
  };
  if(spec.sequential){
    const check=document.createElement('button');check.textContent='首件就位';
    check.onclick=()=>set(first);ui.append(check);end.textContent='全组';
  }
  if(!initial.moving)for(const c of [play,start,range,end])c.hidden=true;
  start.onclick=()=>set(0);end.onclick=()=>set(1);range.oninput=()=>set(+range.value/100);
  const scale=k=>{current.zoom=Math.max(.45,Math.min(4,(current.zoom||1)*k));draw()};
  minus.onclick=()=>scale(.8);plus.onclick=()=>scale(1.25);reset.onclick=()=>{stop();current={...initial};draw()};
  labels.onclick=()=>{current.labels=current.labels===false;draw()};
  still.onclick=()=>{stop();canvas.hidden=!canvas.hidden;holder.parentNode.classList.toggle('am-3d',!canvas.hidden);still.textContent=canvas.hidden?'三维':'静图';for(const c of ui.children)if(c!==still)c.disabled=canvas.hidden};
  const pointers=new Map();canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);pointers.set(e.pointerId,e)};
  canvas.onpointerup=canvas.onpointercancel=e=>pointers.delete(e.pointerId);
  canvas.onpointermove=e=>{const prev=pointers.get(e.pointerId);if(!prev)return;const other=[...pointers.values()].find(p=>p.pointerId!==e.pointerId);
    if(other){const d=p=>Math.hypot(p.clientX-other.clientX,p.clientY-other.clientY);scale(d(e)/Math.max(1,d(prev)))}
    else{current.a-=(e.clientX-prev.clientX)*.01;current.b=Math.max(-1.53,Math.min(1.53,current.b+(e.clientY-prev.clientY)*.01));draw()}pointers.set(e.pointerId,e)};
  return stop;
}
