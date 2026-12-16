"""Bounded offline method linkage audit against an explicit API/dependency classpath."""
from pathlib import Path
import zipfile
from .bytecode import read_class
from .discovery import inspect_jar


def check_linkage(plugin,classpath,*,java_release=21,max_classes=20000):
    if not isinstance(classpath,list) or not 1<=len(classpath)<=64:raise ValueError('Supply 1..64 explicit API/dependency JARs')
    if not isinstance(java_release,int) or not 17<=java_release<=99 or not 1<=max_classes<=50000:raise ValueError('Invalid linkage audit budget')
    catalog={};origins={};duplicates=set();total=0;metadata=[]
    def load(path,source):
        nonlocal total
        info=inspect_jar(path);metadata.append({'role':source,'path':str(Path(path).resolve()),'sha256':info['sha256']})
        classes=[]
        with zipfile.ZipFile(path) as jar:
            selected={}
            # Multi-release variants only apply to JARs declaring Multi-Release.
            try:multi=b'multi-release: true' in jar.read('META-INF/MANIFEST.MF').lower()
            except KeyError:multi=False
            for entry in jar.infolist():
                name=entry.filename;version=0
                if not name.endswith('.class') or name.endswith('module-info.class'):continue
                if name.startswith('META-INF/versions/'):
                    if not multi:continue
                    pieces=name.split('/',3)
                    try:version=int(pieces[2])
                    except ValueError:continue
                    if version>java_release:continue
                    name=pieces[3]
                if name not in selected or version>selected[name][0]:selected[name]=(version,entry)
            for _,entry in selected.values():
                total+=entry.file_size
                if len(catalog)+len(classes)>=max_classes or entry.file_size>8*1024*1024 or total>256*1024*1024:raise ValueError('Linkage audit class/byte budget exceeded')
                classes.append(read_class(jar.read(entry)))
        for c in classes:
            name=c['class']
            if name in catalog:duplicates.add(name)
            else:catalog[name]=c;origins[name]=source
        return classes
    owned=load(plugin,'plugin')
    for path in classpath:load(path,'dependency')
    def resolve(cls,name,descriptor):
        todo=[cls];visited=set();unknown=False
        while todo:
            current=todo.pop()
            if current in visited:continue
            visited.add(current)
            if current in duplicates or current not in catalog:unknown=True;continue
            c=catalog[current]
            if any(m['name']==name and m['descriptor']==descriptor for m in c['methods']):return True
            if name=='<init>':return False
            for parent in [c['super'],*c['interfaces']]:
                if not parent:continue
                if parent=='java.lang.Object':
                    if name in ('equals','hashCode','toString','getClass','wait','notify','notifyAll','clone','finalize'):unknown=True
                else:todo.append(parent)
        return None if unknown else False
    problems=[];unresolved=[];checked=0;dynamic=0;bytecode=[]
    for cls in owned:
        if cls['major']>java_release+44:bytecode.append({'class':cls['class'],'major':cls['major'],'required_java':cls['major']-44})
        for method in cls['methods']:
            for call in method['calls']:
                if call.get('dynamic'):dynamic+=1;continue
                target=call['class'];name=call['name'];desc=call['descriptor']
                if target.startswith(('java.','javax.','jdk.','sun.','[')):continue
                checked+=1;state=resolve(target,name,desc)
                row={'caller':cls['class']+'.'+method['name'],'target':target,'method':name,'descriptor':desc}
                if target in duplicates:unresolved.append({**row,'reason':'duplicate class origins; runtime loader order unknown'})
                elif target not in catalog:unresolved.append({**row,'reason':'class absent from explicit classpath'})
                elif state is False:problems.append(row)
                elif state is None:unresolved.append({**row,'reason':'incomplete hierarchy'})
                if len(problems)+len(unresolved)>50000:raise ValueError('Linkage result budget exceeded')
    return {'schema':'enswright.linkage/v1','status':'incompatible' if problems or bytecode else 'inconclusive' if unresolved or dynamic else 'no-static-method-conflict-found',
            'java_release':java_release,'checked_invocations':checked,'missing_methods':problems,'unresolved':unresolved,
            'bytecode_mismatches':bytecode,'dynamic_invocations':dynamic,'duplicate_classes':sorted(duplicates),'sources':metadata,
            'limits':['Static method call descriptors only; reflection, invokedynamic, field linkage, access/module checks and loader behavior need runtime acceptance',
                      'No-static-method-conflict-found is not a compatibility certificate','Use the actual target server API and dependency JARs, not a version name alone']}
