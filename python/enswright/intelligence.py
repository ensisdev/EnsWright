"""Evidence-led discovery and bounded goal search; external coding agent supplies reasoning."""
import hashlib
import json
from pathlib import Path
import random
import re
from .bytecode import analyze_jar
from .errors import LabError, CapabilityError
from .fuzz import check_rule
from .scenario import execute


def behavior_map(*,jar=None,source=None,package_prefix=None):
    nodes=[];edges=[];hints=[]
    if jar:
        analysis=analyze_jar(jar,package_prefix)
        for cls in analysis['classes']:
            for method in cls['methods']:
                key=cls['class']+'.'+method['name']+method['descriptor']
                nodes.append({'id':key,'kind':'method','source':cls['source_file'],'lines':method['lines'],'evidence':'static-bytecode'})
                for call in method['calls']:
                    if not call.get('dynamic'):edges.append({'from':key,'to':call['class']+'.'+call['name']+call['descriptor'],'kind':'invoke-site','offset':call['offset']})
            for value in cls['strings']:
                if any(word in value.lower() for word in ('permission','select ','insert ','update ','jdbc:','http:','https:')):
                    hints.append({'class':cls['class'],'value':value[:1000],'evidence':'inferred-string-hint'})
    if source:
        root=Path(source).resolve();files=0;total=0
        for path in sorted(root.rglob('*')):
            if not path.is_file() or path.is_symlink() or path.suffix not in ('.java','.kt') or any(p in ('build','.git','node_modules') for p in path.parts):continue
            files+=1;total+=path.stat().st_size
            if files>10000 or total>32*1024*1024:raise ValueError('Source analysis budget exceeded')
            text=path.read_text(errors='replace')
            for line,content in enumerate(text.splitlines(),1):
                for pattern,kind in ((r'@EventHandler','listener'),(r'getConnection\(|prepareStatement\(|executeQuery\(','database'),
                                     (r'runTask|runAtFixedRate|\.schedule\(','scheduler'),(r'sendMessage\(|openInventory\(','player-output')):
                    if re.search(pattern,content):hints.append({'path':str(path.relative_to(root)),'line':line,'kind':kind,'text':content.strip()[:500],'evidence':'lexical-hint'})
    return {'schema':'enswright.behavior-map/v1','nodes':nodes,'edges':edges,'hints':hints,
            'limits':['Static invoke sites do not prove runtime dispatch','Source patterns are lexical hints; comments and strings may match']}


def learn(session,*,commands=(),player='EnsWrightLearner',max_commands=20):
    if not 0<=max_commands<=100:raise ValueError('Invalid command budget')
    discovery=session.call('discover');capabilities=session.capabilities();results=[]
    if commands:
        if 'player.create' in capabilities.get('operations',[]):session.call('player.create',name=player)
        for command in list(commands)[:max_commands]:
            try:
                response=session.call('player.command',player=player,command=command.lstrip('/'))
                menu=session.call('inventory.snapshot',player=player)
                results.append({'command':command,'response':response,'inventory':menu})
            except LabError as exc:results.append({'command':command,'error':exc.as_dict()})
    return {'schema':'enswright.usage-map/v1','discovery':discovery,'experiments':results,
            'limits':['Only explicitly supplied commands are executed','Use an owned clean fixture for command exploration']}


def suggest_rules(discovery):
    suggestions=[{'id':'no-negative-balance','template':'numeric lower bound','needs':['balance probe'],'confidence':'hypothesis'},
        {'id':'no-item-mint','template':'inventory+stock+sink conservation','needs':['all relevant inventory/stock probes'],'confidence':'hypothesis'},
        {'id':'permission-boundary','template':'unauthorized action leaves protected state unchanged','needs':['role fixtures','protected-state probe'],'confidence':'hypothesis'},
        {'id':'lifecycle-cleanup','template':'owned tasks/listeners return to expected count','needs':['owner identity','quiescent checkpoint'],'confidence':'hypothesis'}]
    return {'suggestions':suggestions,'discovered_plugins':[p.get('name') for p in discovery.get('plugins',[])],
            'limits':['Suggestions require explicit business-rule confirmation; they are not proven invariants']}


def search_goal(factory,plan):
    """Execute supplied action paths in fresh sessions and test independent observation rules."""
    if plan.get('schema')!='enswright.goal/v1':raise ValueError('Expected enswright.goal/v1')
    paths=plan['paths'];budget=plan.get('max_runs',20)
    if not 1<=budget<=200 or len(paths)>10000:raise ValueError('Goal search budget exceeded')
    rules=plan.get('rules',[])
    if not rules:raise ValueError('Goal search requires an explicit observation oracle')
    rng=random.Random(plan.get('seed',0));indices=list(range(len(paths)));rng.shuffle(indices);runs=[]
    for index in indices[:budget]:
        with factory() as session:
            if plan.get('setup'):
                setup=execute(session,plan['setup'])
                if not setup['passed']:raise LabError('SETUP_FAILED','Goal fixture failed',setup)
            tested=execute(session,{'schema':'enswright.scenario/v1','name':plan.get('goal','goal-search'),'steps':paths[index]})
            if not tested['passed']:raise LabError('ACTION_FAILED','Goal action failed; no oracle verdict',tested)
            probe=plan['probe'];observed=session.call(probe['method'],**probe.get('params',{}))
            passed=all(check_rule(rule,observed,[]) for rule in rules)
            runs.append({'path_index':index,'passed':passed,'observed':observed,'scenario':tested})
            if not passed and plan.get('stop_on_failure',True):break
    return {'schema':'enswright.goal-result/v1','goal':plan.get('goal'),'passed':all(r['passed'] for r in runs) if runs else None,
            'runs':runs,'seed':plan.get('seed',0),'remaining':len(paths)-len(runs),
            'limits':['External agent supplies action paths and oracle; no embedded LLM','Finite action search, not exhaustive vulnerability detection']}


def plan_goal(discovery,goal,*,player='EnsWrightLearner'):
    if goal not in ('usage','dupe','permissions','lifecycle','load'):raise ValueError('Unknown goal; supply a custom goal search plan')
    commands=[]
    for entry in discovery.get('commands',[]):
        name=entry.get('name','')
        if name and ':' not in name:commands.append(name)
    return {'goal':goal,'commands':sorted(set(commands)), 'next_actions':{
        'usage':['learn explicit command allowlist','explore occupied menu slots','record observed flows'],
        'dupe':['define full inventory/stock/sink probes','define conserved totals','generate double/shift clicks and disconnect paths','search and minimize'],
        'permissions':['define roles and protected-state probes','run role matrix','compare attempted mutations'],
        'lifecycle':['snapshot owner tasks/listeners','run join/menu/quit workload','compare quiescent owner state'],
        'load':['define representative workload','define budgets','increase bounded actor counts','record capacity curve']}[goal],
        'requires_external_agent':True,'evidence':'inferred-plan','player':player}



def generate_paths(usage,*,player='EnsWrightLearner',max_paths=100):
    """Generate normal/double/shift/right menu-click paths from observed occupied slots."""
    if not 1<=max_paths<=1000:raise ValueError('Invalid path budget')
    paths=[]
    for entry in usage.get('experiments',[]):
        if 'inventory' not in entry:continue
        command=entry['command']
        for item in entry['inventory'].get('items',[]):
            for kind in ('normal','double','shift','right'):
                click={'method':'inventory.click','params':{'player':player,'slot':item['slot'],'button':1 if kind=='right' else 0,'action':'QUICK_MOVE' if kind=='shift' else 'PICKUP'}}
                prefix=[{'method':'player.command','params':{'player':player,'command':command}}]
                paths.append([*prefix,click,*([copy_action(click)] if kind=='double' else []),{'method':'inventory.close','params':{'player':player}}])
                if len(paths)>=max_paths:return {'paths':paths,'truncated':True,'requires':['clean player fixture','independent observation oracle']}
    return {'paths':paths,'truncated':False,'requires':['clean player fixture','independent observation oracle']}


def copy_action(action):
    import copy
    return copy.deepcopy(action)
