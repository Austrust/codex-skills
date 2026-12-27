"""Optional detailed scenes. No network or third-party Python modules."""
import math
from decimal import Decimal
from pathlib import Path


def validate(data):
    components=data.get('components', {})
    def need(ok,msg):
        if not ok:
            raise ValueError(msg)
    def vector(v,n=3):
        return isinstance(v,list) and len(v)==n and all(type(x) in (float,int,Decimal) and math.isfinite(x) for x in v)
    def objects(items, stack=(), parent_moves=False):
        need(isinstance(items,list) and items, '三维视图缺少 objects')
        moves=[]
        for o in items:
            need(isinstance(o,dict),'三维零件应为对象')
            for key in ('at','offset','turn'):
                need(key not in o or vector(o[key]), f'检查三维零件 {key}')
            shift=any(o.get('offset',[]))
            need(not (parent_moves and shift),'移动组件内的零件不能另设位移，请拆成独立运动组')
            if 'use' in o:
                name=o['use']
                need(name in components and name not in stack,f'未知或循环引用的组件 {name}')
                moves.extend(objects(components[name],stack+(name,),parent_moves or shift))
                continue
            elif 'path' in o:
                need(len(o['path'])>=2 and all(vector(v) for v in o['path']) and o.get('radius',0)>0,'检查线缆路径与半径')
            else:
                need(vector(o.get('size')) and min(o['size'])>0,'检查三维零件 size')
                need(o.get('shape','box') in ('box','ring','cylinder'),'详细视图支持 box、ring、cylinder 和 path')
                if o.get('shape')=='ring':
                    need(0<o.get('bore',0)<o['size'][0],'检查圆环内径')
            moves.append(parent_moves or shift)
        return moves
    for part in data['parts'].values():
        if part.get('illustration'):
            objects([{'use':part['illustration']}])
    for i,page in enumerate([data.get('overview',{}),*data['steps']]):
        spec=page.get('view')
        if not spec:
            continue
        need(not page.get('scene') and not page.get('figure'),f'第 {i} 步 view 不与 scene 或 figure 混用')
        moves=objects(spec.get('objects'))
        need('camera' not in spec or vector(spec['camera'],2),'camera 为方位角和仰角')
        need(0<=spec.get('pose',1)<=1,'pose 在 0 与 1 之间')
        need(0<=spec.get('printPose',1)<=1,'printPose 在 0 与 1 之间')
        for arrow in spec.get('arrows',[]):
            need(len(arrow)==2 and all(vector(v) for v in arrow),'箭头需指定起止位置')
        if spec.get('sequential'):
            count=sum(any(o.get('offset',[])) for o in spec['objects'])
            need(count>=2 and not all(moves),'逐件演示需有固定参照和多个活动件')
            need(len(spec.get('arrows',[]))==count,'逐件演示每个活动件需要一支箭头')
            need(all(not o.get('use') or not any(objects(components[o['use']])) for o in spec['objects']),
                 '逐件演示请把位移放在顶层零件上')
        marks=spec.get('marks',[])
        need(1<=len(marks)<=6,f'第 {i} 步应有 1–6 个定位标注')
        for m in marks:
            if 'order' in m or (spec.get('sequential') and any(m.get('offset',[]))):
                need(spec.get('sequential') and type(m.get('order')) is int and 1<=m['order']<=count,'逐件标注 order 应指向对应活动件')
            need(m.get('text') and vector(m.get('at')) and vector(m.get('pin'),2) and
                 all(0<=n<=1 for n in m['pin']) and ('offset' not in m or vector(m['offset'])),f'第 {i} 步标注不完整')
        if page.get('type')=='fit' or spec.get('paired'):
            need(any(moves) and not all(moves),f'第 {i} 步需有活动件与固定参照')


def scripts(package):
    folder=Path(package)
    code=(folder/'build'/'three.min.js').read_text(encoding='utf8')
    license_text=(folder/'LICENSE').read_text(encoding='utf8')
    viewer=Path(__file__).with_name('studio.js').read_text(encoding='utf8')
    return '<script>/*\n'+license_text+'\n*/\n'+code+'\n'+viewer+'\n</script>'
