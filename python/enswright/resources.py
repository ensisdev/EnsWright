"""Resource-pack dependency audit and explicit UI geometry/readability budgets."""
import json
import math
from pathlib import Path
import zipfile


def audit_pack(path,*,references=(),max_bytes=64*1024*1024):
    files={};total=0
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist()
        if len(entries)>50000:raise ValueError('Resource-pack entry budget exceeded')
        names={e.filename for e in entries}
        for entry in entries:
            if entry.filename.endswith('.json') or entry.filename=='pack.mcmeta':
                total+=entry.file_size
                if entry.file_size>4*1024*1024 or total>max_bytes:raise ValueError('Resource-pack JSON budget exceeded')
                try:
                    parsed=json.loads(archive.read(entry))
                    files[entry.filename]=parsed if isinstance(parsed,dict) else {'__invalid_json__':'Expected JSON object'}
                except (ValueError,UnicodeError) as exc:files[entry.filename]={'__invalid_json__':str(exc)}
    edges=[];issues=[];external=[]
    def reference(source,identifier,kind):
        if not isinstance(identifier,str) or identifier.startswith('#'):return
        namespace,_,relative=identifier.partition(':')
        if not _:namespace,relative='minecraft',namespace
        if '..' in relative.split('/') or relative.startswith('/'):issues.append({'file':source,'kind':'invalid-reference','reference':identifier});return
        if kind=='model':target=f'assets/{namespace}/models/{relative}.json'
        elif kind=='texture':target=f'assets/{namespace}/textures/{relative}'+('' if relative.endswith('.png') else '.png')
        elif kind=='font-file':target=f'assets/{namespace}/font/{relative}'
        else:raise ValueError('Unknown resource reference kind')
        edges.append({'from':source,'to':target,'kind':kind})
        if target not in names:
            row={'file':source,'reference':identifier,'expected':target}
            (external if namespace=='minecraft' else issues).append({**row,'kind':'external-vanilla' if namespace=='minecraft' else 'missing-resource'})
    def model_refs(source,value):
        if isinstance(value,dict):
            for key,child in value.items():
                if key=='model' and isinstance(child,str):reference(source,child,'model')
                else:model_refs(source,child)
        elif isinstance(value,list):
            for child in value:model_refs(source,child)
    for name,data in files.items():
        if '__invalid_json__' in data:issues.append({'file':name,'kind':'invalid-json'});continue
        if '/models/' in name:
            if 'parent' in data and data['parent'] not in ('builtin/generated','builtin/entity'):reference(name,data['parent'],'model')
            textures=data.get('textures',{})
            for key,texture in textures.items():
                if isinstance(texture,str) and texture.startswith('#'):
                    seen={key};current=texture[1:]
                    while current in textures and isinstance(textures[current],str) and textures[current].startswith('#'):
                        if current in seen:issues.append({'file':name,'kind':'texture-alias-cycle','key':key});break
                        seen.add(current);current=textures[current][1:]
                    if current not in textures:issues.append({'file':name,'kind':'unresolved-texture-alias','key':key,'evidence':'may-be-inherited-from-parent'})
                else:reference(name,texture,'texture')
            for override in data.get('overrides',[]):reference(name,override.get('model'),'model')
        if '/items/' in name:model_refs(name,data)
        if '/font/' in name:
            for provider in data.get('providers',[]):
                if provider.get('type','').split(':')[-1]=='bitmap':reference(name,provider.get('file'),'texture')
                elif provider.get('type','').split(':')[-1]=='ttf':reference(name,provider.get('file'),'font-file')
    for spec in references:reference('external-consumer',spec['id'],spec['kind'])
    return {'schema':'enswright.resource-audit/v1','passed':not issues,'issues':issues,'edges':edges,'external':external,
            'files':len(names),'metadata':files.get('pack.mcmeta'),
            'limits':['Vanilla resources need the exact game asset index to resolve','Alias inheritance and version-specific model predicates require runtime acceptance','No pixel rendering or automatic font glyph rasterization']}


def contrast(a,b):
    def luminance(color):
        if len(color)!=3 or any(not 0<=v<=255 for v in color):raise ValueError('RGB channels must be 0..255')
        channels=[v/255 for v in color];linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in channels]
        return sum(v*w for v,w in zip(linear,(.2126,.7152,.0722)))
    x,y=sorted((luminance(a),luminance(b)));return (y+.05)/(x+.05)


def audit_layout(layout,*,min_contrast=4.5,allowed_overlaps=()):
    width,height=layout['width'],layout['height'];elements=layout['elements'];issues=[]
    if not width>0 or not height>0 or len(elements)>1000:raise ValueError('Invalid UI bounds')
    names=[e['id'] for e in elements]
    if len(set(names))!=len(names):raise ValueError('Element ids must be unique')
    allowed={frozenset(pair) for pair in allowed_overlaps}
    for index,e in enumerate(elements):
        x,y,w,h=(e[k] for k in ('x','y','width','height'))
        if w<0 or h<0 or x<0 or y<0 or x+w>width or y+h>height:issues.append({'element':e['id'],'kind':'outside-bounds'})
        if e.get('text_width',0)>w:issues.append({'element':e['id'],'kind':'text-overflow','measured_width':e['text_width']})
        if 'foreground' in e and 'background' in e:
            ratio=contrast(e['foreground'],e['background'])
            if ratio<min_contrast:issues.append({'element':e['id'],'kind':'low-contrast','ratio':ratio,'budget':min_contrast})
        for other in elements[index+1:]:
            if frozenset((e['id'],other['id'])) in allowed:continue
            if min(x+w,other['x']+other['width'])>max(x,other['x']) and min(y+h,other['y']+other['height'])>max(y,other['y']):
                issues.append({'elements':[e['id'],other['id']],'kind':'overlap'})
    return {'schema':'enswright.layout-audit/v1','passed':not issues,'issues':issues,
            'limits':['Geometry and supplied colors/text measurements only','Pixel-accurate Minecraft font metrics must come from the client or a matching font adapter']}



def layout_from_client(client):
    screen=client.call('client.screen')
    return {'width':screen['width'],'height':screen['height'],'title':screen.get('title'),
            'elements':[{'id':str(index),'x':widget['x'],'y':widget['y'],'width':widget['width'],'height':widget['height'],
                         'text':widget.get('text',''),'active':widget.get('active',True)}
                        for index,widget in enumerate(screen.get('widgets',[])) if widget.get('visible',True)],
            'limits':['Vanilla ClickableWidget bounds; inventory slots/custom rendering need their own adapter','Text widths and final pixel colors are not provided by this bridge']}
