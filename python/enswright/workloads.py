"""Coordinated actors, fault points, lifecycle checks and explicit capacity budgets."""
from concurrent.futures import ThreadPoolExecutor
import math
import threading
import time
from .errors import LabError
from .scenario import execute
from .testing import observe_plan,json_diff
from .performance import budget_score


def run_actors(targets,actors,*,max_workers=16):
    if not 1<=len(actors)<=128 or not 1<=max_workers<=128:raise ValueError('Actor bounds exceeded')
    barrier=threading.Barrier(min(len(actors),max_workers))
    # At most one synchronized wave avoids queued workers deadlocking at a barrier.
    if len(actors)>max_workers:raise ValueError('One synchronized wave requires max_workers >= actor count')
    if any(a['target'] not in targets for a in actors):raise ValueError('Unknown actor target')
    names=[a['name'] for a in actors]
    if len(set(names))!=len(names):raise ValueError('Actor names must be unique')
    def run(actor):
        target=targets[actor['target']];barrier.wait(timeout=10);start=time.monotonic_ns()
        result=execute(target,actor['scenario'],targets)
        return {'name':actor['name'],'result':result,'controller_elapsed_ns':time.monotonic_ns()-start}
    from contextvars import copy_context
    contexts=[copy_context() for _ in actors]
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures=[pool.submit(context.run,run,actor) for context,actor in zip(contexts,actors)]
        rows=[future.result() for future in futures]
    return {'schema':'enswright.actors/v1','passed':all(r['result']['passed'] for r in rows),'actors':rows,
            'limits':['Synchronization coordinates controller starts, not deterministic server thread interleavings','Calls on the same Session serialize; independent clients need separate sessions']}


def timing_sweep(factory,plan,*,fault,settle=None):
    delays=plan.get('delays_ms',[0,1,5,20,50])
    if not delays or len(delays)>100 or any(not isinstance(d,(int,float)) or not math.isfinite(d) or not 0<=d<=60000 for d in delays):raise ValueError('Invalid timing sweep')
    rows=[]
    for delay in delays:
        with factory() as session:
            if plan.get('setup'):
                result=execute(session,plan['setup'])
                if not result['passed']:raise LabError('SETUP_FAILED','Timing fixture failed',result)
            started=threading.Event()
            def action():started.set();return execute(session,plan['scenario'])
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(action);started.wait(5);time.sleep(delay/1000)
                fault_result=fault(session);action_result=future.result(timeout=plan.get('timeout_seconds',60))
            if settle:settle(session)
            observed=observe_plan(session,plan['probes']) if plan.get('probes') else None
            rows.append({'delay_ms':delay,'action':action_result,'fault':fault_result,'observed':observed})
    return {'schema':'enswright.timing-sweep/v1','results':rows,'passed':None,
            'limits':['Controller delay explores timing windows; no deterministic race replay','Fault transport must be independent of a blocked Session lock','Add an independent consistency oracle to classify findings']}


def lifecycle(session,plan):
    def owned(discovery):
        owner=plan['plugin']
        return {key:[row for row in discovery.get(key,[]) if row.get('plugin')==owner] for key in ('tasks','listeners')}
    before=owned(session.call('discover'));tested=execute(session,plan['scenario'])
    if not tested['passed']:raise LabError('ACTION_FAILED','Lifecycle scenario failed',tested)
    if plan.get('settle_ticks'):session.call('time.advance',ticks=plan['settle_ticks'])
    after=owned(session.call('discover'))
    changes={key:len(after[key])-len(before[key]) for key in before}
    budgets=plan.get('max_growth',{'tasks':0,'listeners':0})
    return {'schema':'enswright.lifecycle/v1','passed':all(changes[k]<=limit for k,limit in budgets.items()),'before':before,'after':after,'growth':changes,
            'limits':['Registration counts alone do not prove reference release','Select quiescent checkpoints; normal persistent tasks may be expected']}


def capacity(factory,levels,workload,measure,*,budgets):
    if not levels or len(levels)>30 or any(type(n)is not int or not 1<=n<=10000 for n in levels):raise ValueError('Invalid capacity levels')
    if sorted(set(levels))!=levels:raise ValueError('Levels must be unique and increasing')
    if not budgets:raise ValueError('Capacity requires explicit budgets')
    rows=[]
    for level in levels:
        with factory() as session:
            workload(session,level);values=measure(session);scored=budget_score(values,budgets)
            metrics=scored['metrics'];passed=all(m.get('passed') is True for m in metrics.values())
            rows.append({'level':level,'values':values,'budget':scored,'passed':passed})
    failures=[r['level'] for r in rows if not r['passed']]
    return {'schema':'enswright.capacity/v1','results':rows,'first_budget_failure':failures[0] if failures else None,
            'highest_observed_passing_level':max((r['level'] for r in rows if r['passed']),default=None),
            'limits':['Applies only to supplied workload, hardware and budgets; not universal player capacity','Missing measurements fail budget eligibility']}


def causal_experiments(variants,run,*,control):
    if control not in variants or not 2<=len(variants)<=30:raise ValueError('Provide a control and 1..29 interventions')
    outcomes={name:run(name,configuration) for name,configuration in variants.items()}
    return {'schema':'enswright.causal-experiments/v1','control':control,'outcomes':outcomes,
            'differences':{name:json_diff(outcomes[control],value) for name,value in outcomes.items() if name!=control},
            'limits':['Interventions are supplied explicitly; results do not automatically establish causality','Repeat randomized trials and keep other variables fixed']}
