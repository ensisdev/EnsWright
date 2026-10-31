"""Typed operation extension points and capability-based backend selection."""
from dataclasses import dataclass
from .errors import CapabilityError


@dataclass(frozen=True)
class Operation:
    name:str
    handler:object
    description:str
    required:tuple=()
    mutates:bool=False
    scope:str='session'


class AdapterRegistry:
    def __init__(self):self.operations={}
    def register(self,operation):
        if not isinstance(operation,Operation) or not callable(operation.handler) or operation.name in self.operations:raise ValueError('Unique Operation required')
        self.operations[operation.name]=operation
    def describe(self):
        return [{'name':o.name,'description':o.description,'required':list(o.required),'mutates':o.mutates,'scope':o.scope} for o in self.operations.values()]
    def call(self,name,**params):
        if name not in self.operations:raise CapabilityError('UNSUPPORTED',name)
        operation=self.operations[name]
        missing=set(operation.required)-params.keys()
        if missing:raise ValueError('Missing arguments: '+', '.join(sorted(missing)))
        return operation.handler(**params)


def choose_backend(requirements,candidates):
    """Candidates contain actual capability replies and measured/declared setup costs."""
    eligible=[c for c in candidates if set(requirements)<=set(c['capabilities'].get('operations',[]))]
    if not eligible:raise CapabilityError('NO_BACKEND','No backend advertises all required operations',{'requirements':requirements})
    return min(eligible,key=lambda c:c.get('cost',100))['name']


def escalate(factories,run):
    attempts=[]
    for name,factory in factories:
        try:
            with factory() as session:
                result=run(session)
                return {'backend':name,'result':result,'attempts':attempts,'restarted_from_clean_fixture':True}
        except CapabilityError as exc:
            if exc.code not in ('UNSUPPORTED','NO_BACKEND'):raise
            attempts.append({'backend':name,'error':exc.as_dict()})
    raise CapabilityError('NO_BACKEND','All supplied clean fixtures lack the required capability',attempts)


def dependency_plan(jars,provided=()):
    """Descriptor hints: no dependency is installed or downloaded implicitly."""
    import re
    from .discovery import inspect_jar
    found={};warnings=[]
    for path in jars:
        info=inspect_jar(path);text='\n'.join(info['descriptors'].values());required=[]
        # Inline lists and ordinary indented block-list depend declarations only.
        match=re.search(r'(?m)^depend:\s*\[([^\]\n]*)\]',text)
        if match:required=[v.strip().strip('"\'') for v in match[1].split(',') if v.strip()]
        elif re.search(r'(?m)^depend:\s*$',text):
            block=re.search(r'(?m)^depend:\s*\n((?:[ \t]+[^\n]*\n?)*)',text)
            if block:required=re.findall(r'(?m)^\s+-\s+["\']?([^\s"\']+)',block[1])
        if 'paper-plugin.yml' in info['descriptors']:warnings.append('Paper bootstrap/server dependency schema needs a dedicated adapter: '+str(path))
        name=info['name_hint'] or str(path)
        if name in found:raise ValueError('Duplicate plugin name: '+name)
        found[name]={'path':info['path'],'sha256':info['sha256'],'requires':required}
    order=[];active=set();missing=set()
    def visit(name):
        if name in provided or name in order:return
        if name not in found:missing.add(name);return
        if name in active:raise ValueError('Dependency cycle: '+name)
        active.add(name)
        for dependency in found[name]['requires']:visit(dependency)
        active.remove(name);order.append(name)
    for name in found:visit(name)
    return {'plugins':found,'load_order':order,'missing':sorted(missing),'ready':not missing,'warnings':warnings,
            'fixture_suggestions':[{'dependency':n,'action':'provide a real plugin or register an explicit fixture adapter'} for n in sorted(missing)],
            'confidence':'descriptor-hints; limited YAML subset, not authoritative dependency resolution'}


def resolve_dependencies(jars,catalog):
    """Resolve missing descriptor dependencies from an explicit local JAR catalog."""
    chosen=list(jars);attempted=set()
    for _ in range(100):
        plan=dependency_plan(chosen)
        if plan['ready']:return plan
        added=False
        for name in plan['missing']:
            if name in attempted:continue
            attempted.add(name)
            if name in catalog:
                from .discovery import inspect_jar
                info=inspect_jar(catalog[name])
                if info['name_hint']!=name:raise ValueError('Catalog plugin identity mismatch: '+name)
                chosen.append(catalog[name]);added=True
        if not added:raise CapabilityError('DEPENDENCY_MISSING','Provide matching local plugins or explicit fixture providers',plan)
    raise ValueError('Dependency resolution budget exceeded')
