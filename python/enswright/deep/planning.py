"""Bounded static discovery and deterministic matrix expansion, without invented oracles."""
import copy,itertools,json,re
from pathlib import Path
from .store import identity,identifier,resources

def discover(jar=None,source=None):
    from ..discovery import inspect_jar
    from ..intelligence import behavior_map
    info=inspect_jar(jar) if jar else None
    behavior=behavior_map(jar=jar,source=source)
    features=[]
    for filename,text in (info or {}).get('descriptors',{}).items():
        section=None
        for n,line in enumerate(text.splitlines(),1):
            if line and not line[0].isspace():section=line.split(':',1)[0]
            match=re.match(r'^  ([\w.:-]+):\s*(?:#.*)?$',line)
            if section in ('commands','permissions') and match:features.append({'id':section+':'+match[1],'kind':section,'name':match[1],'evidence':{'descriptor':filename,'line':n},'confidence':'descriptor-declared'})
    for i,hint in enumerate(behavior['hints'][:2000]):
        if hint.get('kind'):features.append({'id':hint['kind']+':'+str(i),'kind':hint['kind'],'evidence':hint,'confidence':'lexical-hint'})
    return {'schema':'enswright.deep-discovery/v1','jar':info,'behavior':behavior,'features':features,
        'limits':['Reflection, dynamically registered commands and business intent may be absent','Hints are not defects; support declarations are not runtime acceptance']}

def generate(discovery,*,commands=(),seed=0,usage=None,max_paths=100):
    from ..intelligence import generate_paths
    from ..recording import persona
    scenarios=[]
    declared={f['name'] for f in discovery.get('features',[]) if f['kind']=='commands'}
    for command in commands:
        if command.split()[0] not in declared:raise ValueError('Command is not descriptor-declared: '+command)
        scenarios.append({'id':'command-'+identity(command)[:12],'feature':'commands:'+command.split()[0],
            'scenario':{'schema':'enswright.scenario/v1','name':command,'steps':[{'method':'player.command','params':{'player':'EnsDeepBot','command':command}}]},
            'oracle':'none; execution smoke only','requires':['existing player named EnsDeepBot']})
    if usage:
        paths=generate_paths(usage,player='EnsDeepBot',max_paths=max_paths)
        # Existing generator returns declarative interaction paths, not business invariants.
        scenarios.append({'id':'menu-paths','paths':paths,'oracle':'requires explicit state probes'})
    return {'seed':seed,'scenarios':scenarios,'suggested_invariants':['no-negative-balance','item-conservation','permission-denial-no-mutation','lifecycle-resource-cleanup'],
        'limits':['Only an explicit command allowlist is executed','Generated paths without an oracle do not certify correctness']}

def plan(targets,scenarios,*,dependency_sets=None,seed=0,max_jobs=1000,verify_failures=True,minimize_failures=False,research_failures=False):
    if not isinstance(targets,list) or not targets or not isinstance(scenarios,list) or not scenarios:raise ValueError('Need nonempty targets and scenarios')
    if not 1<=max_jobs<=10000:raise ValueError('Invalid job budget')
    combinations=len(targets)*len(scenarios)*len(dependency_sets or [{}])
    if combinations>max_jobs:raise ValueError('Matrix exceeds max_jobs')
    jobs=[]
    for target,case,deps in itertools.product(targets,scenarios,dependency_sets or [{}]):
        name=identifier(target['id']);cid=identifier(case['id']);did=identifier(deps.get('id','default'))
        backend=copy.deepcopy(target);backend.pop('id');backend.update(copy.deepcopy(deps.get('target_options',{})))
        payload={'target':backend,'scenario':case['scenario'],'setup':case.get('setup'),'probes':case.get('probes',{}),'rules':case.get('rules',[]),'seed':seed}
        jobs.append({'id':name+'--'+cid+'--'+did,'kind':'scenario','role':case.get('role','behavior'),'feature':case.get('feature',cid),
            'payload':payload,'resources':resources(target.get('resources')),'timeout':target.get('timeout',300),
            'labels':target.get('labels',[]),'verify_failure':verify_failures,'minimize_failure':minimize_failures,'research_failure':research_failures,
            'target_label':{k:target[k] for k in ('family','version','build') if k in target}})
    return {'schema':'enswright.deep-plan/v1','seed':seed,'jobs':jobs,'feature_ids':sorted({j['feature'] for j in jobs}),
        'limits':['Matrix cells require exact runtime acceptance; declared compatibility is not proof','Unsupported environments are reported separately from plugin failures']}
