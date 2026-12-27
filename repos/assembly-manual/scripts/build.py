"""Build one self-contained assembly handbook using the standard library."""
import argparse, base64, html, json, math, mimetypes, re, sys
from decimal import Decimal, DecimalException, Inexact, InvalidOperation, localcontext
from pathlib import Path
from functools import lru_cache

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


def review(data):
    """Check reader-visible copy and assembly coverage, independent of the renderer."""
    check_materials(data)
    issues = []
    def flag(path, message):
        issues.append(f'{path} · {message}')

    def inspect(value, path='手册'):
        if isinstance(value, dict):
            for field, child in value.items():
                if field not in ('figure', 'photo'):
                    inspect(child, f'{path}.{field}')
        elif isinstance(value, list):
            for i, child in enumerate(value, 1):
                inspect(child, f'{path}[{i}]')
        elif isinstance(value, str):
            if path.endswith('.title') and re.search(r'[?？]|^(问|答|FAQ|Q&A)\s*[:：]', value, re.I):
                flag(path, '问答标题应改为装配动作或验收对象')
            if re.search(r'你(?:的|说|问|看|要)|您(?:的|说|问)|我们之前|刚才|上次讨论|聊天记录|前面说过|如前所述|看截图|截图|购物车|加购|暂缓购买|企业购|下单|按原方案|按之前|同上|as discussed|you asked',value,re.I):
                flag(path, '删除对话、采购或上下文依赖，写明本机实物条件')
            # Keep actual part references, even if they resemble internal ticket numbers.
            codes=re.findall(r'(?<![A-Za-z0-9-])[OD]-\d{2,}(?![A-Za-z0-9-])', value)
            if any(code not in data['parts'] for code in codes) or re.search(
                    r'session-[0-9a-f]{8}|/(?:home|Users)/|[A-Z]:\\Users\\|转交\s*R\d+\s*手册|'
                    r'(?:详见|参见|转交|按照|按)[^。\n]{0,12}(?:聊天|项目目录|上文|另一份手册|原手册)',value):
                flag(path, '内部代号或外部引用不能代替本册的操作和停手条件')

    def fields(obj, names, location):
        for key in names.split():
            if not isinstance(obj.get(key),str) or not obj[key].strip():
                flag(location, f'缺少 {key}')

    inspect(data)
    fields(data, 'title version', '手册')
    overview=data.get('overview',{})
    require(isinstance(overview,dict), 'overview 需填写成品总览')
    fields(overview, 'scope orientation start finish tools', '成品总览')
    if not (overview.get('scene') or overview.get('figure') or overview.get('view')):
        flag('成品总览', '缺少整机装好状态图')
    if not data['steps']:
        flag('手册','没有工序')
    for ref, part in data['parts'].items():
        fields(part, 'name use', f'物料 {ref}')
    record_ids=set()
    for i,s in enumerate(data['steps'],1):
        loc=f'第 {i} 步'
        fields(s, 'title why tools warning pass before recover caption', loc)
        if s.get('type') not in ('fit','prepare','wire','check'):
            flag(loc,'填写工序类型 fit / prepare / wire / check')
        if not isinstance(s.get('actions'),list) or not 2<=len(s['actions'])<=4:
            flag(loc, '每步安排 2–4 个动作')
        if 'record' in s:
            record=s['record']
            rows,columns=record.get('rows'),record.get('columns')
            for group in (rows,columns):
                require(isinstance(group,list) and group and all(isinstance(x,str) and x.strip() for x in group),f'{loc} 核对表行列不能为空')
                require(len(set(group))==len(group),f'{loc} 核对表行列重复')
            require(not record_ids.intersection(rows),f'{loc} 核对点与先前工序重复，请注明组别或阶段')
            record_ids.update(rows)
        if not s.get('scene') and not s.get('figure') and not s.get('view'):
            flag(loc,'缺少工序图')
        if s.get('type')=='fit' and not s.get('view'):
            scene=s.get('scene',[])
            moving=[any(obj.get('offset',[])) for obj in scene]
            if not (any(moving) and not all(moving)):
                if not (s.get('figure') and isinstance(s.get('figureReason'),str) and s['figureReason'].strip()):
                    flag(loc, '装配图需同时有固定参照和活动件，几何不足时提供局部图和 figureReason')
        for ref in re.findall(r'第\s*(\d+)\s*步',str(s.get('before',''))):
            if not 0<int(ref)<i:
                flag(loc, '起点不能依赖本步或后续步骤')
    require(not issues, '手册独立性检查未通过\n'+'\n'.join(issues))
    if any(p.get('view') for p in [overview,*data['steps']]):
        import studio
        studio.validate(data)


def mesh(obj):
    pos, size, off = obj['at'], obj['size'], obj.get('offset',[0,0,0])
    # Projection uses floats, while material quantities retain their decimal precision.
    pos, size, off = ([float(n) if isinstance(n, Decimal) else n for n in v] for v in (pos, size, off))
    require(all(len(v)==3 and all(type(n) in (float,int) and math.isfinite(n) for n in v) for v in (pos,size,off)) and min(size)>0,'检查坐标、外形和位移')
    kind = obj.get('shape','box')
    require(kind in ('box','cylinder','ring','hex'),'shape 必须为 box、cylinder、ring 或 hex')
    color = obj.get('color','#65b8af')
    require(re.fullmatch('#[0-9a-fA-F]{6}',color),'颜色使用 #rrggbb')
    x,y,z = pos
    a,b,c = [v/2 for v in size]
    count=6 if kind=='hex' else 32
    angles = [i*math.tau/count for i in range(count)]
    ring = [(a*math.cos(t),c*math.sin(t)) for t in angles] if kind!='box' else [(-a,-c),(a,-c),(a,c),(-a,c)]
    n=len(ring)
    vertices = [[x+u,y+h,z+v] for h in (-b,b) for u,v in ring]
    faces = [list(range(n)),list(range(n,2*n))]+[[i,(i+1)%n,(i+1)%n+n,i+n] for i in range(n)]
    if kind=='ring' or 'bore' in obj:
        radius=float(obj.get('bore',0))/2
        require(kind in ('ring','hex') and 0<radius<min(a,c)*math.cos(math.pi/count),'bore 需小于外轮廓内切直径')
        vertices.extend([[x+radius*math.cos(t),y+h,z+radius*math.sin(t)] for h in (-b,b) for t in angles])
        faces=faces[2:]
        for i in range(n):
            j=(i+1)%n
            faces.extend([[i,j,j+2*n,i+2*n],[i+n,j+n,j+3*n,i+3*n],[i+2*n,j+2*n,j+3*n,i+3*n]])
    return dict(vertices=vertices,faces=faces,off=off,at=pos,color=color,label=obj.get('label',''),
                curved=kind in ('ring','cylinder'),bore=float(obj.get('bore',0)),
                shaft=size[0] if kind=='cylinder' and size[0]==size[2] else 0)


def axial_scene(models):
    # For a vertical stack, draw whole layers in order. A large plate's centroid
    # is not a reliable depth key for the much smaller socket directly below it.
    return len({(m['at'][0],m['at'][2],m['off'][0],m['off'][2]) for m in models})==1


def visible_vertices(m,models):
    if not m['shaft']:
        return m['vertices']
    dy=m['off'][1]
    lo,hi=m['vertices'][0][1],m['vertices'][-1][1]
    for socket in models:
        if socket['bore']!=m['shaft']:
            continue
        delta=socket['off'][1]-dy
        bottom,top=(socket['vertices'][k][1]+delta for k in (0,-1))
        if bottom<=lo<top<hi:
            lo=top
        if lo<bottom<hi<=top:
            hi=bottom
    return [[x,min(hi,max(lo,y)),z] for x,y,z in m['vertices']]


def diagram(objects, aligned=False, elevation=31):
    # Keep the print geometry independent of browser canvas and JS execution.
    models=[mesh(o) for o in objects]
    require(type(elevation) in (int,float,Decimal) and -85<=elevation<=85,'elevation 需在 -85 到 85 度之间')
    a,b=.54,math.radians(float(elevation))
    def proj(v,off):
        x,y,z=[s+d for s,d in zip(v,off)]
        back=math.sin(a)*x+math.cos(a)*z
        return (math.cos(a)*x-math.sin(a)*z, math.sin(b)*back-math.cos(b)*y,math.cos(b)*back+math.sin(b)*y)
    axial=axial_scene(models)
    points=[proj(v,o) for m in models for v in m['vertices'] for o in (m['off'],[0,0,0])]
    if aligned:
        models=[dict(m,off=[0,0,0]) for m in models]
    lo,hi=[list(map(f,zip(*points))) for f in (min,max)]
    scale=min(338/max(hi[0]-lo[0],.01),268/max(hi[1]-lo[1],.01))
    def xy(v,m):
        x,y,z=proj(v,m['off'])
        return (320+(x-(lo[0]+hi[0])/2)*scale,150+(y-(lo[1]+hi[1])/2)*scale,z)
    faces,labels=[],[]
    for m in models:
        vertices=visible_vertices(m,models) if axial else m['vertices']
        pts=[xy(v,m) for v in vertices]
        layer=math.sin(b)*(m['at'][1]+m['off'][1]) if axial else 0
        for j,f in enumerate(m['faces']):
            q=[pts[k] for k in f]
            coords=' '.join(f'{x:.2f},{y:.2f}' for x,y,_ in q)
            color=m['color']
            flat=len({m['vertices'][k][1] for k in f})==1
            if not flat: color='#'+''.join(f'{int(int(color[t:t+2],16)*.74):02x}' for t in (1,3,5))
            edge=color if m['curved'] else '#294650'
            faces.append(((layer,sum(v[2] for v in q)/len(q)),f'<polygon points="{coords}" fill="{color}" stroke="{edge}" stroke-width="0.85"/>'))
        if m['label']:
            target=m['at'][:]
            if axial and not m['shaft'] and not m['bore']:
                target[0]-=(target[0]-vertices[0][0])*.65
            labels.append((*xy(target,m)[:2],m['label']))
    shapes=''.join(f for _,f in sorted(faces,key=lambda x:x[0]))
    if axial and not aligned:
        offsets={m['off'][1] for m in models if m['off'][1]}
        if len(offsets)==1:
            delta=offsets.pop()
            moving=[m for m in models if m['off'][1]]
            edge=(min if delta>0 else max)(xy(v,m)[1] for m in moving for v in m['vertices'])
            start=edge+math.copysign(6,delta)
            end=start+math.copysign(min(48,abs(delta)*scale*.75),delta)
            tip=end-math.copysign(12,delta)
            x=max(xy(v,m)[0] for m in moving for v in m['vertices'])+28
            shapes+=f'<path d="M{x} {start}V{end}M{x-8} {tip}L{x} {end}L{x+8} {tip}" fill="none" stroke="#794117" stroke-width="4"/>'
    labels.sort(key=lambda v:(v[0],v[1]))
    cut=(len(labels)+1)//2
    for k,(x,y,t) in enumerate(sorted(labels[:cut],key=lambda v:v[1])+sorted(labels[cut:],key=lambda v:v[1])):
        left=k<cut
        tx,ty=(136 if left else 504),300*((k if left else k-cut)+1)/((cut if left else len(labels)-cut)+1)
        anchor='end' if left else 'start'
        shapes+=f'<path d="M{x:.1f} {y:.1f}L{tx} {ty}" stroke="#30474a" stroke-width="1.6"/><circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#283c49"/><text x="{tx+(-5 if left else 5)}" y="{ty+6}" font-size="23" text-anchor="{anchor}" fill="#112d33">{e(t)}</text>'
    return f'<svg viewBox="0 0 640 300" role="img" aria-label="装配分解示意">{shapes}</svg>',models


def pages(data,base):
    return _pages(data,base,check_materials(data)[1])


def seated(scene):
    return [dict(piece, offset=[0,0,0]) for piece in scene]


def view_image(page,index):
    title=e(page.get('title','总装图'))
    if page.get('view',{}).get('paired'):
        left,right=('首件就位','逐件完成全组') if page['view'].get('sequential') else ('对位','就位')
        return (f'<div class="am-pair"><div><b>01　{left}</b><img data-frame="{index}" alt="{title}{left}"></div>'
                f'<div><b>02　{right}</b><img data-frame="{index}-end" alt="{title}{right}"></div></div>')
    return f'<img data-frame="{index}" alt="{title}">'


def record_table(record):
    if not record:
        return ''
    headers=''.join(f'<th scope="col">{e(c)}</th>' for c in record['columns'])
    body=[]
    for row in record['rows']:
        expected=f' data-expected="{e(row)}"' if record.get('matchRow') else ''
        cells=''.join(f'<td><input type="text" aria-label="{e(row)} · {e(c)}"{expected} required></td>' for c in record['columns'])
        body.append(f'<tr><th scope="row">{e(row)}</th>{cells}<td><input type="checkbox" aria-label="{e(row)} 核对通过"></td></tr>')
    return f'<div class="am-scroll"><table class="am-record"><caption>{e(record.get("title","逐项记录"))}</caption><thead><tr><th>位置</th>{headers}<th>通过</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def overview_page(data,base):
    o=data.get('overview')
    if not o:
        return ''
    if o.get('view'):
        visual=view_image(o,0)
    elif o.get('figure'):
        visual=f'<img alt="装好状态" src="{image(base/o["figure"])}">'
    else:
        visual=diagram(seated(o['scene']),elevation=o.get('elevation',31))[0]
    path=''.join(f'<a href="#am{i}"><b>{i:02}</b> {e(s["title"])}</a>' for i,s in enumerate(data['steps'],1))
    return f'''<section id="am-cover">
<div class="am-head"><b>装配手册　{e(data['version'])}</b><span>总览　/　{len(data['steps'])} 步</span></div>
<h1>{e(data['title'])}</h1><p>{e(o['scope'])}</p>
<div class="am-still">{visual}</div><div class="am-live"></div><p class="am-caption">{e(o['orientation'])}</p>
<p><b>开工条件　</b>{e(o['start'])}</p><p><b>工具与防护　</b>{e(o['tools'])}</p>
<p class="am-ok"><b>完成状态　</b>{e(o['finish'])}</p>
<nav aria-label="工序目录">{path}</nav></section>'''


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
        elevation=s.get('elevation',31)
        visual,model=diagram(s['scene'],elevation=elevation) if s.get('scene') else ('',[])
        if s.get('view'):
            visual=view_image(s,i)
        elif s.get('figure'):
            visual=f'<img alt="{e(s["title"])}" src="{image(base/s["figure"])}">'
        elif s.get('type')=='fit' and model:
            after=diagram(s['scene'],aligned=True,elevation=elevation)[0]
            visual=f'<div class="am-pair"><div><b>01　对位</b>{visual}</div><div><b>02　就位</b>{after}</div></div>'
        require(visual, f'第 {i} 步缺图');models.append(model)
        before=f'<p class="am-before"><b>起点　</b>{e(s["before"])}</p>' if s.get('before') else ''
        recover=f'<p class="am-fix"><b>未通过　</b>{e(s["recover"])}</p>' if s.get('recover') else ''
        limitation=f' · {e(s["figureReason"])}' if s.get('figureReason') else ''
        detail=f'<img class="am-detail" src="{image(base/s["detail"])}" alt="{e(s["caption"])}">' if s.get('detail') else ''
        actions=''.join(f'<label><input type="checkbox"><span>{e(x)}</span></label>' for x in s['actions'])
        output.append(f'''<section class="am-page" id="am{i}">
<div class="am-head"><b>{e(data['title'])} · {e(data['version'])}</b><span>{e(s.get('phase','装配'))}　{i:02} / {len(steps):02}</span></div>
<h2>{e(s['title'])}</h2><p>{e(s['why'])}</p>{before}
<div class="am-still">{visual}</div><div class="am-live" data-elevation="{e(elevation)}"></div>
{detail}<p class="am-caption">{e(s.get('caption','分解示意 · 不按图量取加工尺寸'))}{limitation}</p>
<div class="am-items">{''.join(cards)}</div><p>{e(s.get('other',''))}</p>
<p><b>工具　</b>{e(s['tools'])}</p>
<p class="am-stop"><b>操作前　</b>{e(s['warning'])}</p>
<div class="am-do">{actions}</div>{record_table(s.get('record'))}<p class="am-ok"><b>验收　</b>{e(s['pass'])}</p>{recover}
<div class="am-paper">□ 已核对　实测 / 备注 _____________________________________</div>
</section>''')
    return '<div id="am-book">'+''.join(output)+'</div>',models


def build(data,base,three=None,checking=False):
    totals,rows=check_materials(data)
    body,models=_pages(data,base,rows)
    title=e(data['title']+' · '+data['version'])
    js=(HERE/'manual.js').read_text(encoding='utf8')
    css=(HERE/'style.css').read_text(encoding='utf8')
    views=[p.get('view') for p in [data.get('overview',{}),*data['steps']]]
    extra=''
    if any(views) and not checking:
        import studio
        review(data)
        require(three,'含详细三维视图，请用 --three 指定已审核的本地 three 包目录并用 capture.cjs 定稿')
        extra='<p id="am-proof">预览稿，须先生成静态图。</p>'+studio.scripts(three)
    links={ref:[] for ref in totals}
    for i,row in enumerate(rows,1):
        for ref,label in row:
            links[ref].append(f'<a href="#am{i}">第 {i} 步 · {e(label)}</a>')
    groups={}
    for ref,item in data['parts'].items():
        picture=f'<img alt="{e(item["name"])}" src="{image(base/item["photo"])}">' if item.get('photo') else ''
        if item.get('illustration') and not picture:
            refname=item['illustration']
            require(refname in data.get('components',{}) and any(views),f'{ref} 识别图需要详细视图和有效的组件名')
            picture=view_image({'title':item['name']+'示意'},len(views))
            views.append({'objects':[{'use':refname}],'camera':[22,35],'thumb':True})
        groups.setdefault(item.get('group',''),[]).append(f'<p>{picture}<b>{e(ref)}　{e(item["name"])}</b>　{e(totals[ref][0])} {e(totals[ref][1])}　{e(item["use"])} '+''.join(links[ref])+'</p>')
    bom=''.join((f'<h3>{e(group)}</h3>' if group else '')+''.join(items) for group,items in groups.items())
    payload=json.dumps([data['title'],data['version'],models,views,data.get('components',{})],ensure_ascii=False,default=float,allow_nan=False).replace('<','\\u003c')
    overview=overview_page(data,base)
    if len(totals)<=5 and len(data['steps'])<=5:
        overview=overview.replace('id="am-cover"','id="am-cover" class="am-short"',1)
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>{css}</style>
<body class="am-app"><div id="am-bar" hidden><button id="am-prev">上一步</button><select id="am-menu" aria-label="步骤"></select><button id="am-next">下一步</button></div>
{overview}<details id="am-bom" open><summary>单台清单 · 总量与去向</summary>{bom}</details>
{body}<div id="am-bottom" hidden><label>实测和备注<textarea id="am-note"></textarea></label><button id="am-confirm">通过检查并继续</button><span id="am-progress"></span><p id="am-status"></p><button id="am-save">导出记录</button> <button onclick="window.print()">打印整本</button></div>
{extra}<script>const manualData={payload};\n{js}</script></body></html>'''

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='仅校验工序与素材')
    parser.add_argument('--three',type=Path,help='详细视图使用的本地 three 包目录')
    parser.add_argument('src',type=Path)
    parser.add_argument('dst',type=Path,nargs='?')
    args=parser.parse_args()
    src,dst=args.src,args.dst
    if not args.check and not dst:
        parser.error('请给出新的 .html 目标')
    try:
        data=load_data(src)
        if args.check or 'overview' in data:
            review(data)
        else:
            print('旧格式预览，未通过独立性审查。交付前请补齐 overview 并运行 --check。',file=sys.stderr)
        result=build(data,src.parent,args.three,args.check)
        if not args.check:
            require(dst.suffix.lower()=='.html','输出需为 .html')
            with dst.open('x',encoding='utf8') as out:
                out.write(result)
        print(f'{len(data["steps"])} 步，{len(data["parts"])} 项，{dst if not args.check else "检查通过"}')
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
