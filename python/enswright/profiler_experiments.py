"""Controlled repetitions, configuration sweeps and profiler evidence reports."""
import itertools
import json
from pathlib import Path
import random
from .profiler_analysis import compare_trials,hotspots,hypotheses,timings,event_summary
from .experiments import run_experiment


def repeated_trials(variants,run,*,control,repetitions=5,seed=0,metric,unit,max_regression=.05,lower_is_better=True):
    if control not in variants or not 2<=len(variants)<=30 or not 1<=repetitions<=100:raise ValueError('Invalid controlled trial plan')
    order=[name for _ in range(repetitions) for name in variants];random.Random(seed).shuffle(order);values={name:[] for name in variants};records=[]
    for name in order:
        measurement=run(name,variants[name])
        if measurement.get('metric')!=metric or measurement.get('unit')!=unit:raise ValueError('Trial metric/unit mismatch')
        values[name].append(measurement['value']);records.append({'variant':name,**measurement})
    comparisons={name:compare_trials(values[control],v,max_regression=max_regression,seed=seed,lower_is_better=lower_is_better) for name,v in values.items() if name!=control}
    return {'schema':'enswright.controlled-trials/v1','control':control,'metric':metric,'unit':unit,'seed':seed,'records':records,'comparisons':comparisons,
            'limits':['External runner must reset the fixture and keep hardware/workload equivalent','Randomized order reduces drift bias; it does not eliminate confounding']}


def parameter_sweep(plan,output):
    parameters=plan['parameters'];dimensions=[p['values'] for p in parameters]
    count=1
    for values in dimensions:count*=len(values)
    if not 1<=len(parameters)<=10 or not 1<=count<=64:raise ValueError('Parameter sweep requires 1..64 combinations over 1..10 parameters')
    candidates=[]
    for index,values in enumerate(itertools.product(*dimensions)):
        edits=[]
        for spec,value in zip(parameters,values):
            if not isinstance(value,(int,float,str,bool)):raise ValueError('Parameter values must be scalar')
            edits.append({'path':spec['path'],'before':spec['before'],'after':spec['template'].replace('{value}',str(value)), 'occurrences':spec.get('occurrences',1)})
        candidates.append({'name':'parameters-'+str(index),'edits':edits,'parameters':dict(zip((p['name'] for p in parameters),values))})
    report=run_experiment({**plan,'schema':'enswright.experiment/v1','candidates':candidates},output)
    report['parameter_candidates']=candidates;return report


def evidence_report(profile,*,filters=None,budgets=None,measurements=None):
    from .performance import budget_score
    from .profiler_analysis import cache_analysis,traffic_analysis,region_analysis
    filters=filters or {}
    dimensions=sorted({(s['metric'],s['unit']) for s in profile['samples']})
    views=[{'hotspots':hotspots(profile,**{**filters,'metric':m,'unit':u}), 'hypotheses':hypotheses(profile,**{**filters,'metric':m,'unit':u})} for m,u in dimensions if not filters.get('metric') or filters['metric']==m]
    selected=views[0] if len(views)==1 else None
    return {'schema':'enswright.optimization-evidence/v1','profile':profile['id'],'name':profile['name'],'sources':profile['sources'],
            'environment':profile.get('environment',{}),'hotspots':selected['hotspots'] if selected else None,'timings':timings(profile),
            'hypotheses':selected['hypotheses'] if selected else None,'stack_views':views,
            'budgets':budget_score(measurements or {},budgets or {}),
            'specialized':{name:event_summary(profile,prefix) for name,prefix in [('database','enswright.database'),('cache','enswright.cache'),('packets','enswright.packet'),('regions','enswright.region'),('client','enswright.client')]},
            'cache':cache_analysis(profile),'traffic':traffic_analysis(profile),'regions':region_analysis(profile),
            'benchmarks':profile.get('benchmarks',[]),'hook_coverage':profile.get('hook_coverage'),'complete':profile.get('complete',False),'warnings':profile.get('warnings',[]),
            'limits':['This report records observations and research hypotheses; it does not prove a root cause or accept a source patch',
                      'Missing specialized instrumentation remains unmeasured','Optimization acceptance also requires an independent behavior oracle and comparable repeated measurements']}
