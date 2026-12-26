"""Build one self-contained assembly handbook using the standard library."""
import base64, html, json, math, mimetypes, re, sys
from pathlib import Path
from functools import lru_cache
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
e = lambda s: html.escape(str(s), quote=True)

def require(test, msg):
    if not test:
        raise ValueError(msg)

@lru_cache(None)
def image(path):
    mime = mimetypes.guess_type(str(path))[0]
    require(mime in ('image/png','image/jpeg','image/webp','image/svg+xml'), f'不支持的图片 {path}')
    return 'data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode()


def mesh(obj):
    pos, size, off = obj['at'], obj['size'], obj.get('offset',[0,0,0])
    require(all(len(v)==3 and all(type(n) in (float,int) and math.isfinite(n) for n in v) for v in (pos,size,off)) and min(size)>0,'检查坐标、外形和位移')
    kind = obj.get('shape','box')
    require(kind in ('box','cylinder'),'shape 必须为 box 或 cylinder')
    color = obj.get('color','#65b8af')
    require(re.fullmatch('#[0-9a-fA-F]{6}',color),'颜色使用 #rrggbb')
    x,y,z = pos
    a,b,c = [v/2 for v in size]
    angles = [i*math.pi/10 for i in range(20)]
    ring = [(a*math.cos(t),c*math.sin(t)) for t in angles] if kind=='cylinder' else [(-a,-c),(a,-c),(a,c),(-a,c)]
    n=len(ring)
    vertices = [[x+u,y+h,z+v] for h in (-b,b) for u,v in ring]
    faces = [list(range(n)),list(range(n,2*n))]+[[i,(i+1)%n,(i+1)%n+n,i+n] for i in range(n)]
    return dict(vertices=vertices,faces=faces,off=off,at=pos,color=color,label=obj.get('label',''))


def diagram(objects):
    # Keep the print geometry independent of browser canvas and JS execution.
    models=[mesh(o) for o in objects]
    a,b=.54,.54
    def proj(v,off):
        x,y,z=[s+d for s,d in zip(v,off)]
        back=math.sin(a)*x+math.cos(a)*z
        return (math.cos(a)*x-math.sin(a)*z, math.sin(b)*back-math.cos(b)*y,math.cos(b)*back+math.sin(b)*y)
    points=[proj(v,m['off']) for m in models for v in m['vertices']]
    lo,hi=[list(map(f,zip(*points))) for f in (min,max)]
    scale=min(338/max(hi[0]-lo[0],.01),268/max(hi[1]-lo[1],.01))
    def xy(v,m):
        x,y,z=proj(v,m['off'])
        return (320+(x-(lo[0]+hi[0])/2)*scale,150+(y-(lo[1]+hi[1])/2)*scale,z)
    faces,labels=[],[]
    for m in models:
        pts=[xy(v,m) for v in m['vertices']]
        for j,f in enumerate(m['faces']):
            q=[pts[k] for k in f]
            coords=' '.join(f'{x:.2f},{y:.2f}' for x,y,_ in q)
            color=m['color']
            if j!=1: color='#'+''.join(f'{int(int(color[t:t+2],16)*(.74 if j%2 else .86)):02x}' for t in (1,3,5))
            faces.append((sum(v[2] for v in q)/len(q),f'<polygon points="{coords}" fill="{color}" stroke="#294650" stroke-width="1.1"/>'))
        if m['label']: labels.append((*xy(m['at'],m)[:2],m['label']))
    shapes=''.join(f for _,f in sorted(faces,key=lambda x:x[0]))
    for k,(x,y,t) in enumerate(sorted(labels,key=lambda v:v[1])):
        left=k%2==0
        tx,ty=(136 if left else 504),300*(k//2+1)/((len(labels)+1)//2+1)
        anchor='end' if left else 'start'
        shapes+=f'<path d="M{x:.1f} {y:.1f}L{tx} {ty}" stroke="#30474a" stroke-width="1.6"/><circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#283c49"/><text x="{tx+(-5 if left else 5)}" y="{ty+6}" font-size="18" text-anchor="{anchor}" fill="#112d33">{e(t)}</text>'
    return f'<svg viewBox="0 0 640 300" role="img" aria-label="装配分解示意">{shapes}</svg>',models


def pages(data,base):
    parts=data['parts']; steps=data['steps']; require(steps and data['title'] and data['version'],'需要标题、版次及步骤')
    used=set(); output=[]; models=[]
    for i,s in enumerate(steps,1):
        require(all(s.get(k) for k in ('title','why','tools','actions','pass','warning')),f'第 {i} 步关键信息不完整')
        require(isinstance(s['actions'],list) and all(isinstance(t,str) and t.strip() for t in s['actions']),'actions 用非空字符串列表')
        require(s.get('parts') or s.get('other'), f'第 {i} 步写明用料或沿用的总成')
        cards=[]
        for ref,qty in s.get('parts',{}).items():
            require(qty and ref in parts, f'第 {i} 步核对物料 {ref}')
            p=parts[ref];used.add(ref)
            picture=f'<img alt="{e(p["name"])}" src="{image(base/p["photo"])}">' if p.get('photo') else ''
            cards.append(f'<div class="am-item">{picture}<span><b>{e(ref)} · {e(p["name"])}</b>　{e(qty)}<small>{e(p["use"])}</small></span></div>')
        visual,model=diagram(s['scene']) if s.get('scene') else ('',[])
        if s.get('figure'): visual=f'<img alt="{e(s["title"])}" src="{image(base/s["figure"])}">'
        require(visual, f'第 {i} 步缺图');models.append(model)
        actions=''.join(f'<label><input type="checkbox"><span>{e(x)}</span></label>' for x in s['actions'])
        output.append(f'''<section class="am-page" id="am{i}">
<div class="am-head"><b>{e(data['title'])} · {e(data['version'])}</b><span>{e(s.get('phase','装配'))}　{i:02} / {len(steps):02}</span></div>
<h2>{e(s['title'])}</h2><p>{e(s['why'])}</p>
<div class="am-still">{visual}</div><div class="am-live"></div>
<p class="am-caption">{e(s.get('caption','分解示意 · 不按图量取加工尺寸'))}</p>
<div class="am-items">{''.join(cards)}</div><p>{e(s.get('other',''))}</p>
<p><b>工具　</b>{e(s['tools'])}</p>
<p class="am-stop"><b>操作前　</b>{e(s['warning'])}</p>
<div class="am-do">{actions}</div><p class="am-ok"><b>验收　</b>{e(s['pass'])}</p>
<div class="am-paper">□ 已核对　实测 / 备注 _____________________________________</div>
</section>''')
    require(set(parts)==used, '清单中有物料未安排 '+str(set(parts)-used))
    return '<div id="am-book">'+''.join(output)+'</div>',models


def build(data,base):
    body,models=pages(data,base)
    title=e(data['title']+' · '+data['version'])
    js=(HERE/'manual.js').read_text(encoding='utf8')
    css=(HERE/'style.css').read_text(encoding='utf8')
    payload=json.dumps([data['title'],data['version'],models],ensure_ascii=False).replace('<','\\u003c')
    bom=''.join(f'<p><b>{e(ref)}　{e(item["name"])}</b>　{e(item["total"])}　{e(item["use"])} '+''.join(f'<a href="#am{k}">第 {k} 步</a>' for k,s in enumerate(data['steps'],1) if ref in s.get('parts',{}))+'</p>' for ref,item in data['parts'].items())
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>{css}</style>
<body class="am-app"><div id="am-bar" hidden><button id="am-prev">上一步</button><select id="am-menu" aria-label="步骤"></select><button id="am-next">下一步</button></div>
<details id="am-bom"><summary>备料清单 · 单台用量</summary>{bom}</details>
{body}<div id="am-bottom" hidden><label>实测和备注<textarea id="am-note"></textarea></label><button id="am-confirm">通过检查并继续</button><span id="am-progress"></span><p id="am-status"></p><button id="am-save">导出记录</button> <button onclick="window.print()">打印整本</button></div>
<script>const manualData={payload};\n{js}</script></body></html>'''

if __name__=='__main__':
    src,dst=map(Path,sys.argv[1:])
    require(dst.suffix.lower()=='.html' and not dst.exists(),'请给出新的 .html 目标')
    data=json.loads(src.read_text(encoding='utf-8-sig'))
    dst.write_text(build(data,src.parent),encoding='utf8')
    print(f'{len(data["steps"])} 步，{len(data["parts"])} 项，{dst}')
