"""Clean-fixture minimization, metamorphic relations, differential and role experiments."""
import copy
import json
from .errors import LabError
from .scenario import execute
from .model import select


def normalize(value,ignore=()):
    value=copy.deepcopy(value)
    for path in ignore:
        parts=path.split('.');parent=value
        try:
            for part in parts[:-1]:parent=parent[int(part)] if isinstance(parent,list) else parent[part]
            if isinstance(parent,list):parent[int(parts[-1])]=None
            else:parent.pop(parts[-1],None)
        except (KeyError,IndexError,TypeError):pass
    return value


def minimize(steps,reproduces,*,budget=100):
    """Predicate returns True/False; infrastructure exceptions propagate, never count as a bug."""
    if not steps or not 1<=budget<=10000:raise ValueError('Invalid minimization bounds')
    calls=0
    def check(candidate):
        nonlocal calls
        calls+=1;result=reproduces(candidate)
        if type(result) is not bool:raise ValueError('Reproduction oracle must return bool')
        return result
    if not check(steps):raise ValueError('Original sequence does not reproduce failure')
    current=list(steps);granularity=2
    while len(current)>1 and calls<budget:
        width=(len(current)+granularity-1)//granularity;reduced=False
        for start in range(0,len(current),width):
            if calls>=budget:break
            candidate=current[:start]+current[start+width:]
            if candidate and check(candidate):current=candidate;granularity=max(2,granularity-1);reduced=True;break
        if not reduced:
            if granularity>=len(current):break
            granularity=min(len(current),granularity*2)
    return {'steps':current,'oracle_calls':calls,'budget_exhausted':calls>=budget,'original_steps':len(steps),
            'limits':['One-minimal only when the budget completes; not a global shortest-sequence proof']}


def minimize_scenario(factory,scenario,*,setup=None,failure_code='ASSERTION_FAILED',budget=100):
    def reproduces(steps):
        with factory() as session:
            if setup:
                result=execute(session,setup)
                if not result['passed']:raise LabError('SETUP_FAILED','Minimizer setup failed',result)
            result=execute(session,{**scenario,'steps':steps})
            if result['passed']:return False
            code=result['steps'][-1]['error']['code']
            if code==failure_code:return True
            if code=='INVALID_SCENARIO':return False
            raise LabError('UNRELATED_FAILURE','Candidate failed for a different reason',result)
    result=minimize(scenario['steps'],reproduces,budget=budget)
    result['scenario']={**scenario,'steps':result.pop('steps')};return result


def observe_plan(session,probes):
    return {name:session.call(spec['method'],**spec.get('params',{})) for name,spec in probes.items()}


def run_differential(before_factory,after_factory,plan):
    outcomes=[]
    for factory in (before_factory,after_factory):
        with factory() as session:
            tested=execute(session,plan['scenario'])
            if not tested['passed']:raise LabError('ACTION_FAILED','Differential scenario failed',tested)
            outcomes.append(normalize(observe_plan(session,plan['probes']),plan.get('ignore',[])))
    differences=json_diff(*outcomes)
    return {'schema':'enswright.differential/v1','passed':not differences,'before':outcomes[0],'after':outcomes[1],'differences':differences,
            'limits':['Equivalent outputs are not independent proof of business correctness']}


def json_diff(before,after,path='',limit=1000):
    result=[]
    def walk(a,b,p):
        if len(result)>=limit:return
        if isinstance(a,dict) and isinstance(b,dict):
            for key in sorted(a.keys()|b.keys()):
                at=(p+'.' if p else '')+str(key)
                if key not in a:result.append({'path':at,'kind':'added','after':b[key]})
                elif key not in b:result.append({'path':at,'kind':'removed','before':a[key]})
                else:walk(a[key],b[key],at)
                if len(result)>=limit:break
        elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
            for index,(x,y) in enumerate(zip(a,b)):walk(x,y,(p+'.' if p else '')+str(index))
        elif type(a)!=type(b) or a!=b:result.append({'path':p,'before':a,'after':b,'kind':'changed'})
    walk(before,after,path);return result


def run_metamorphic(factory,plan):
    states=[]
    for scenario in (plan['base'],plan['transformed']):
        with factory() as session:
            tested=execute(session,scenario)
            if not tested['passed']:raise LabError('ACTION_FAILED','Metamorphic scenario failed',tested)
            states.append(normalize(observe_plan(session,plan['probes']),plan.get('ignore',[])))
    relations=plan.get('relations',[{'left':'','right':'','op':'equals'}]);checks=[]
    for relation in relations:
        a,b=select(states[0],relation.get('left','')),select(states[1],relation.get('right',''))
        op=relation.get('op','equals')
        if op=='equals':passed=a==b
        elif op=='gte':passed=b>=a
        elif op=='lte':passed=b<=a
        else:raise ValueError('Unknown metamorphic relation')
        checks.append({'relation':relation,'passed':passed,'base':a,'transformed':b})
    return {'schema':'enswright.metamorphic/v1','passed':all(c['passed'] for c in checks),'checks':checks}


def run_roles(factory,plan):
    rows=[]
    for role in plan['roles']:
        with factory() as session:
            if plan.get('setup'):
                setup=execute(session,plan['setup'])
                if not setup['passed']:raise LabError('SETUP_FAILED','Role fixture failed',setup)
            player=plan['player']
            session.call('player.op',player=player,value=role.get('op',False))
            for permission,value in role.get('permissions',{}).items():session.call('player.permission',player=player,permission=permission,value=value)
            before=observe_plan(session,plan['probes']);result=execute(session,plan['scenario']);after=observe_plan(session,plan['probes'])
            if not result['passed']:raise LabError('ACTION_FAILED','Role scenario failed',result)
            unchanged=not json_diff(normalize(before,plan.get('ignore',[])),normalize(after,plan.get('ignore',[])))
            expected=role.get('expect_unchanged')
            rows.append({'role':role['name'],'passed':unchanged==expected if expected is not None else None,'before':before,'after':after,'unchanged':unchanged})
    return {'schema':'enswright.roles/v1','passed':False if any(r['passed'] is False for r in rows) else None if any(r['passed'] is None for r in rows) else True,'results':rows}
