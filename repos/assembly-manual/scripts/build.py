"""Build one self-contained assembly handbook using the standard library."""
import base64, html, json, math, mimetypes, re, sys
from decimal import Decimal, DecimalException, Inexact, InvalidOperation, localcontext
from pathlib import Path
from functools import lru_cache
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
e = lambda s: html.escape(str(s), quote=True)

def require(test, msg):
    if not test:
        raise ValueError(msg)


KINDS = {'new':'新增', 'reuse':'沿用', 'conditional':'条件件', 'spare':'备件',
         'alternative':'替代件', 'excluded':'排除项'}


def unique_fields(pairs):
    # A repeated part number would otherwise silently replace an earlier quantity.
    result = {}
    for key, value in pairs:
        require(key not in result, f'JSON 键重复 {key}，同一步同一料号的多种去向请用列表')
        result[key] = value
    return result


def load_data(src):
    return json.loads(src.read_text(encoding='utf-8-sig'), parse_float=Decimal,
                      object_pairs_hook=unique_fields)


def measure(value, unit, where):
    if unit is None and isinstance(value, str):
        # Legacy examples combined the number and unit, e.g. "1 件".
        match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([^\W\d_]+[²³]?)', value.strip())
        require(match, f'{where} 请分开填写数量和单位')
        value, unit = match.groups()
    require(isinstance(unit, str) and unit.strip(), f'{where} 缺少单位')
    require('_' not in str(value), f'{where} 数量含分隔符')
    try:
        qty = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f'{where} 数量必须为正数') from None
    require(qty.is_finite() and qty > 0, f'{where} 数量必须为有限正数')
    if unit.strip().casefold() in {'件', '枚', '个', '台', '颗', 'pc', 'pcs'}:
        require(qty == qty.to_integral_value(), f'{where} {unit}数必须为整数')
    return qty, unit.strip()


def allocation(entry, unit, where):
    if not isinstance(entry, dict):
        # Bare legacy numbers take their unit from the BOM.
        bare = not isinstance(entry, str) or re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', entry.strip())
        entry = {'qty': entry, 'unit': unit if bare else None}
    require(entry.keys() <= {'qty','unit','kind','reason'}, f'{where} 用料字段不明')
    qty, actual = measure(entry.get('qty'), entry.get('unit'), where)
    require(actual == unit, f'{where} 单位 {actual} 与清单 {unit} 不符')
    kind = entry.get('kind', 'new')
    require(isinstance(kind, str) and kind in KINDS, f'{where} 去向不明 {kind}')
    reason = entry.get('reason', '')
    require(isinstance(reason, str) and (kind in ('new','reuse') or reason.strip()),
            f'{where} 请说明{KINDS[kind]}的原因或条件')
    label = f'{KINDS[kind]} {qty} {unit}'
    return qty, kind, label + (' · ' + reason.strip() if reason.strip() else '')


def check_materials(data):
    # Never let a rounded sum conceal a shortfall or an overrun.
    with localcontext() as context:
        context.traps[Inexact] = True
        try:
            return _check_materials(data)
        except DecimalException as exc:
            raise ValueError('物料数量超出可精确累计的范围，请核对单位与精度') from exc


def _check_materials(data):
    parts = data['parts']
    totals = {ref: measure(p.get('total'), p.get('unit'), f'清单 {ref}')
              for ref, p in parts.items()}
    assigned = dict.fromkeys(parts, 0)
    installed = dict.fromkeys(parts, 0)
    rows = []
    for i, step in enumerate(data['steps'], 1):
        items = step.get('parts', {})
        require(isinstance(items, dict), f'第 {i} 步 parts 须按料号填写')
        row = []
        for ref, entries in items.items():
            where = f'第 {i} 步物料 {ref}'
            require(ref in totals, f'{where} 不在清单中')
            total, unit = totals[ref]
            added = reused = 0
            if not isinstance(entries, list):
                entries = [entries]
            require(entries, f'{where} 缺少用量')
            for entry in entries:
                qty, kind, label = allocation(entry, unit, where)
                if kind == 'reuse':
                    reused += qty
                    require(reused <= installed[ref], f'{where} 沿用量超过前序已安装的 {installed[ref]} {unit}')
                else:
                    assigned[ref] += qty
                    require(assigned[ref] <= total, f'{where} 累计 {assigned[ref]} {unit} 超过清单 {total} {unit}')
                    if kind == 'new':
                        added += qty
                row.append((ref, label))
            installed[ref] += added
        rows.append(row)
    for ref, (total, unit) in totals.items():
        require(assigned[ref] == total, f'清单 {ref} 共 {total} {unit}，只安排了 {assigned[ref]} {unit}，请说明余量去向')
    return totals, rows


@lru_cache(None)
def image(path):
    mime = mimetypes.guess_type(str(path))[0]
    require(mime in ('image/png','image/jpeg','image/webp','image/svg+xml'), f'不支持的图片 {path}')
    return 'data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode()


def mesh(obj):
    pos, size, off = obj['at'], obj['size'], obj.get('offset',[0,0,0])
    # Projection uses floats, while material quantities retain their decimal precision.
    pos, size, off = ([float(n) if isinstance(n, Decimal) else n for n in v] for v in (pos, size, off))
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
    return _pages(data,base,check_materials(data)[1])


def _pages(data,base,rows):
    parts=data['parts']; steps=data['steps']; require(steps and data['title'] and data['version'],'需要标题、版次及步骤')
    output=[]; models=[]
    for i,s in enumerate(steps,1):
        require(all(s.get(k) for k in ('title','why','tools','actions','pass','warning')),f'第 {i} 步关键信息不完整')
        require(isinstance(s['actions'],list) and all(isinstance(t,str) and t.strip() for t in s['actions']),'actions 用非空字符串列表')
        require(s.get('parts') or s.get('other'), f'第 {i} 步写明用料或沿用的总成')
        cards=[]
        for ref,label in rows[i-1]:
            p=parts[ref]
            picture=f'<img alt="{e(p["name"])}" src="{image(base/p["photo"])}">' if p.get('photo') else ''
            cards.append(f'<div class="am-item">{picture}<span><b>{e(ref)} · {e(p["name"])}</b>　{e(label)}<small>{e(p["use"])}</small></span></div>')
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
    return '<div id="am-book">'+''.join(output)+'</div>',models


def build(data,base):
    totals,rows=check_materials(data)
    body,models=_pages(data,base,rows)
    title=e(data['title']+' · '+data['version'])
    js=(HERE/'manual.js').read_text(encoding='utf8')
    css=(HERE/'style.css').read_text(encoding='utf8')
    payload=json.dumps([data['title'],data['version'],models],ensure_ascii=False).replace('<','\\u003c')
    links={ref:[] for ref in totals}
    for i,row in enumerate(rows,1):
        for ref,label in row:
            links[ref].append(f'<a href="#am{i}">第 {i} 步 · {e(label)}</a>')
    bom=''.join(f'<p><b>{e(ref)}　{e(item["name"])}</b>　{e(totals[ref][0])} {e(totals[ref][1])}　{e(item["use"])} '+''.join(links[ref])+'</p>' for ref,item in data['parts'].items())
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>{css}</style>
<body class="am-app"><div id="am-bar" hidden><button id="am-prev">上一步</button><select id="am-menu" aria-label="步骤"></select><button id="am-next">下一步</button></div>
<details id="am-bom"><summary>单台清单 · 总量与去向</summary>{bom}</details>
{body}<div id="am-bottom" hidden><label>实测和备注<textarea id="am-note"></textarea></label><button id="am-confirm">通过检查并继续</button><span id="am-progress"></span><p id="am-status"></p><button id="am-save">导出记录</button> <button onclick="window.print()">打印整本</button></div>
<script>const manualData={payload};\n{js}</script></body></html>'''

if __name__=='__main__':
    src,dst=map(Path,sys.argv[1:])
    require(dst.suffix.lower()=='.html' and not dst.exists(),'请给出新的 .html 目标')
    data=load_data(src)
    dst.write_text(build(data,src.parent),encoding='utf8')
    print(f'{len(data["steps"])} 步，{len(data["parts"])} 项，{dst}')
