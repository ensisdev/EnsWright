"""Bounded HPROF reference graph, histograms and root paths. No leak certification."""
from collections import Counter,deque
import json
from pathlib import Path
import struct
from .bytecode import Reader

_SIZES={4:1,5:2,6:4,7:8,8:1,9:2,10:4,11:8}


def read_hprof(path,*,max_bytes=256*1024*1024,max_objects=1000000):
    path=Path(path)
    if path.stat().st_size>max_bytes:raise ValueError('HPROF exceeds byte budget; use a dedicated heap tool for larger dumps')
    raw=path.read_bytes();zero=raw.find(b'\0',0,100)
    if zero<0 or not raw[:zero].startswith(b'JAVA PROFILE 1.0.'):raise ValueError('Invalid HPROF header')
    r=Reader(raw[zero+1:]);identifier_size=r.u4();r.take(8)
    if identifier_size not in (4,8):raise ValueError('Unsupported HPROF identifier width')
    strings={};names={};classes={};objects={};roots={};arrays={};primitive={};scanned=0
    def ident(reader):return int.from_bytes(reader.take(identifier_size),'big')
    def value(reader,kind):
        if kind==2:return ident(reader)
        if kind not in _SIZES:raise ValueError('Unknown HPROF field type')
        reader.take(_SIZES[kind]);return None
    def add_budget():
        nonlocal scanned
        scanned+=1
        if scanned>max_objects:raise ValueError('HPROF object budget exceeded')
    def heap(reader):
        while reader.pos<len(reader.data):
            tag=reader.u1()
            if tag in (0xff,0x05,0x07,0x89,0x8a,0x8b,0x8c,0x8d,0x90):
                obj=ident(reader)
                if tag!=0x90:roots[obj]=f'root-0x{tag:02x}'
            elif tag==0x01:obj=ident(reader);ident(reader);roots[obj]='jni-global'
            elif tag in (0x02,0x03,0x08,0x8e):obj=ident(reader);reader.take(8);roots[obj]=f'root-0x{tag:02x}'
            elif tag in (0x04,0x06):obj=ident(reader);reader.take(4);roots[obj]=f'root-0x{tag:02x}'
            elif tag==0xfe:reader.u4();ident(reader)
            elif tag==0x20:
                add_budget();obj=ident(reader);reader.u4();superclass=ident(reader);loader=ident(reader)
                reader.take(identifier_size*4);size=reader.u4()
                for _ in range(reader.u2()):reader.u2();value(reader,reader.u1())
                statics=[]
                for _ in range(reader.u2()):
                    name=ident(reader);kind=reader.u1();target=value(reader,kind)
                    if kind==2 and target:statics.append((name,target))
                fields=[(ident(reader),reader.u1()) for _ in range(reader.u2())]
                classes[obj]={'super':superclass,'loader':loader,'size':size,'fields':fields,'statics':statics}
            elif tag==0x21:
                add_budget();obj=ident(reader);reader.u4();cls=ident(reader);data=reader.take(reader.u4());objects[obj]=(cls,data)
            elif tag==0x22:
                add_budget();obj=ident(reader);reader.u4();count=reader.u4();cls=ident(reader)
                if count>max_objects*10:raise ValueError('HPROF array edge budget exceeded')
                arrays[obj]=(cls,[ident(reader) for _ in range(count)])
            elif tag in (0x23,0xc3):
                add_budget();obj=ident(reader);reader.u4();count=reader.u4();kind=reader.u1()
                if kind not in _SIZES:raise ValueError('Unknown primitive array kind')
                if tag==0x23:reader.take(count*_SIZES[kind])
                primitive[obj]=(kind,count*_SIZES[kind])
            else:raise ValueError(f'Unsupported HPROF heap tag 0x{tag:02x}; no partial success')
    while r.pos<len(r.data):
        tag=r.u1();r.u4();body=Reader(r.take(r.u4()))
        if tag==0x01:
            key=ident(body);strings[key]=body.take(len(body.data)-body.pos).decode('utf-8',errors='replace')
        elif tag==0x02:body.u4();cls=ident(body);body.u4();names[cls]=ident(body)
        elif tag in (0x0c,0x1c):heap(body)
    def class_name(cls):return strings.get(names.get(cls),'class@'+str(cls)).replace('/','.')
    nodes={};edge_count=0
    def node(obj,cls,size,edges):
        nonlocal edge_count
        edge_count+=len(edges)
        if edge_count>max_objects*20:raise ValueError('HPROF total edge budget exceeded')
        nodes[str(obj)]={'class':cls,'shallow_bytes':size,'edges':edges}
    def edge(target,field,weak=False):return {'to':str(target),'field':field,'weak':weak}
    for obj,meta in classes.items():
        edges=[edge(target,'static.'+strings.get(name,str(name))) for name,target in meta['statics']]
        if meta['loader']:edges.append(edge(meta['loader'],'classloader'))
        node(obj,'class '+class_name(obj),0,edges)
    for obj,(cls,data) in objects.items():
        if cls not in classes:raise ValueError('Instance has no class dump; reference graph would be incomplete')
        fields=[];current=cls;visited=set()
        while current and current in classes:
            if current in visited:raise ValueError('HPROF class inheritance cycle')
            visited.add(current);fields.extend((name,kind,current) for name,kind in classes[current]['fields']);current=classes[current]['super']
        body=Reader(data);edges=[]
        for name,kind,declaring_class in fields:
            target=value(body,kind);label=strings.get(name,str(name))
            if kind==2 and target:edges.append(edge(target,label,label=='referent' and class_name(declaring_class)=='java.lang.ref.Reference'))
        if body.pos!=len(body.data):raise ValueError('Instance field layout mismatch')
        node(obj,class_name(cls),classes.get(cls,{}).get('size',len(data)),edges)
    for obj,(cls,items) in arrays.items():node(obj,class_name(cls),len(items)*identifier_size,[edge(target,f'[{i}]') for i,target in enumerate(items) if target])
    for obj,(kind,size) in primitive.items():node(obj,f'primitive-array-{kind}',size,[])
    return {'schema':'enswright.heap-graph/v1','identifier_bytes':identifier_size,'nodes':nodes,'roots':{str(k):v for k,v in roots.items()},
            'limits':['Shallow sizes exclude some VM/array header overhead','Reference.referent edges are conservatively excluded from strong-root traversal','Bounded HPROF parser; unknown heap tags fail explicitly','Root reachability alone does not prove an unintended leak']}


def root_paths(graph,*,class_contains=None,objects=(),limit=20,include_weak=False):
    if not 1<=limit<=1000:raise ValueError('Path limit must be 1..1000')
    nodes=graph['nodes'];parents={root:None for root in graph['roots']};queue=deque(parents);via={}
    while queue:
        current=queue.popleft()
        for edge in nodes.get(current,{}).get('edges',[]):
            target=str(edge['to'])
            if edge.get('weak') and not include_weak:continue
            if target not in parents:parents[target]=current;via[target]=edge['field'];queue.append(target)
    wanted=set(map(str,objects))
    if class_contains:wanted.update(obj for obj,n in nodes.items() if class_contains in n['class'])
    paths=[]
    for obj in sorted(wanted)[:limit]:
        if obj not in parents:paths.append({'object':obj,'reachable':False});continue
        path=[];current=obj
        while current is not None:
            path.append({'object':current,'class':nodes.get(current,{}).get('class'),'via':via.get(current)});current=parents[current]
        paths.append({'object':obj,'reachable':True,'path':list(reversed(path))})
    histogram={}
    for obj,node in nodes.items():
        row=histogram.setdefault(node['class'],{'count':0,'shallow_bytes':0,'strongly_reachable':0})
        row['count']+=1;row['shallow_bytes']+=node.get('shallow_bytes',0);row['strongly_reachable']+=obj in parents
    return {'schema':'enswright.heap-analysis/v1','objects':len(nodes),'histogram':histogram,'paths':paths,'limits':graph.get('limits',[])}
