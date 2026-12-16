"""Filtered stacks, timings, attribution, comparisons and evidence-led hypotheses."""
from collections import defaultdict
import math
import random
import re
from .profile import finite,validate


def selected_samples(profile,*,metric=None,unit=None,thread=None,package=None,owner=None,start_ms=None,end_ms=None):
    validate(profile)
    if start_ms is not None:finite(start_ms)
    if end_ms is not None:finite(end_ms)
    if start_ms is not None and end_ms is not None and end_ms<start_ms:raise ValueError('Invalid time window')
    available=sorted({(s['metric'],s['unit']) for s in profile['samples']})
    if metric is None and len(available)>1:raise ValueError('Choose a metric: profile contains incomparable sample dimensions')
    if metric is None and available:metric,unit=available[0]
    dimensions={(s['metric'],s['unit']) for s in profile['samples'] if s['metric']==metric and (unit is None or s['unit']==unit)}
    if len(dimensions)>1:raise ValueError('Choose a unit for this metric')
    if dimensions:metric,unit=next(iter(dimensions))
    rows=[];untimed=0
    for row in profile['samples']:
        if row['metric']!=metric or unit is not None and row['unit']!=unit:continue
        if thread is not None and row['thread']!=thread:continue
        if start_ms is not None or end_ms is not None:
            if row.get('ts_ms') is None:untimed+=1;continue
            if start_ms is not None and row['ts_ms']<start_ms or end_ms is not None and row['ts_ms']>end_ms:continue
        frames=[profile['frames'][key] for key in row['stack']]
        if package and not any(f['class'].startswith(package) for f in frames):continue
        if owner and not any(f.get('owner')==owner for f in frames):continue
        rows.append(row)
    return rows,{'metric':metric,'unit':unit,'excluded_untimed':untimed,'available_dimensions':available}


def hotspots(profile,*,limit=50,**filters):
    if not 1<=limit<=2000:raise ValueError('Invalid hotspot limit')
    rows,dimension=selected_samples(profile,**filters);total=sum(r['weight'] for r in rows);metrics={}
    for sample in rows:
        for key in set(sample['stack']):
            item=metrics.setdefault(key,{'frame':key,**profile['frames'][key],'inclusive':0,'self':0,'sample_records':0})
            item['inclusive']+=sample['weight'];item['sample_records']+=1
        if sample['stack']:metrics[sample['stack'][-1]]['self']+=sample['weight']
    for item in metrics.values():item.update(self_percent=item['self']/total*100 if total else None,inclusive_percent=item['inclusive']/total*100 if total else None)
    return {'schema':'enswright.hotspots/v1',**dimension,'total':total,'records':len(rows),
            'hotspots':sorted(metrics.values(),key=lambda r:(-r['self'],-r['inclusive'],r['frame']))[:limit],
            'limits':['Inclusive weights overlap across frames','Percentages apply only to the selected metric/filter']}


def call_tree(profile,*,max_nodes=20000,**filters):
    rows,dimension=selected_samples(profile,**filters);root={'name':'all selected stacks','value':0,'self':0,'children':{}};nodes=0
    for sample in rows:
        current=root;current['value']+=sample['weight']
        for key in ['thread:'+sample['thread'],*sample['stack']]:
            if key not in current['children']:
                nodes+=1
                if nodes>max_nodes:raise ValueError('Call-tree node budget exceeded; narrow the filters')
                f=profile['frames'].get(key)
                current['children'][key]={'frame':key,'name':f['class']+'.'+f['method'] if f else key[7:], 'value':0,'self':0,'children':{}}
            current=current['children'][key];current['value']+=sample['weight']
        current['self']+=sample['weight']
    def finalize(node):
        node['children']=[finalize(n) for n in sorted(node['children'].values(),key=lambda n:(-n['value'],n['name']))];return node
    return {'schema':'enswright.call-tree/v1',**dimension,'tree':finalize(root),'nodes':nodes}


def percentile(values,q):
    if not values:return None
    ordered=sorted(values);position=(len(ordered)-1)*q;a=int(position);b=min(len(ordered)-1,a+1)
    return ordered[a]+(ordered[b]-ordered[a])*(position-a)


def distribution(values):
    values=[finite(v,nonnegative=True) for v in values]
    return {'count':len(values),'sum':sum(values),'mean':sum(values)/len(values) if values else None,
            'min':min(values) if values else None,'max':max(values) if values else None,
            'p50':percentile(values,.5),'p95':percentile(values,.95),'p99':percentile(values,.99)}


def timings(profile,*,kind=None,owner=None,thread=None,start_ms=None,end_ms=None):
    groups=defaultdict(list)
    for span in profile['spans']:
        if kind and span['kind']!=kind or thread and span['thread']!=thread:continue
        attrs=span.get('attrs',{})
        if owner and attrs.get('owner')!=owner:continue
        if start_ms is not None and span['start_ms']<start_ms or end_ms is not None and span['start_ms']>end_ms:continue
        label=attrs.get('operation') or (profile['frames'][span['stack'][-1]]['class']+'.'+profile['frames'][span['stack'][-1]]['method'] if span.get('stack') else span['kind'])
        groups[(span['kind'],label,attrs.get('owner'),span['thread'])].append(span['duration_ms'])
    return {'schema':'enswright.timings/v1','unit':'ms','groups':[{'kind':k[0],'operation':k[1],'owner':k[2],'thread':k[3],**distribution(v)} for k,v in sorted(groups.items(),key=lambda item:-sum(item[1]))],
            'limits':['Elapsed durations can overlap/nest; sums are not unique wall-clock utilization','Sample quantiles have no automatic confidence guarantee']}


def attribute(profile,mappings):
    import copy
    result=copy.deepcopy(profile)
    for f in result['frames'].values():
        candidates=[(prefix,owner) for prefix,owner in mappings.items() if f['class'].startswith(prefix)]
        if candidates:f['owner']=max(candidates,key=lambda row:len(row[0]))[1];f['owner_basis']='explicit-prefix-map'
    result['attribution']=mappings
    return result


def owner_cost(profile,**filters):
    samples,dimension=selected_samples(profile,**filters);groups=defaultdict(float)
    for row in samples:
        f=profile['frames'].get(row['stack'][-1],{}) if row['stack'] else {}
        groups[f.get('owner') or '<unattributed>']+=row['weight']
    total=sum(groups.values())
    return {**dimension,'owners':[{'owner':key,'exclusive_weight':value,'percent':value/total*100 if total else None} for key,value in sorted(groups.items(),key=lambda item:-item[1])],
            'limits':['Leaf-frame exclusive attribution; caller responsibility may differ','Shared libraries remain unattributed unless a mapping/source identifies them']}


def compare_profiles(before,after,**filters):
    a,b=hotspots(before,limit=2000,**filters),hotspots(after,limit=2000,**filters)
    if (a['metric'],a['unit'])!=(b['metric'],b['unit']):raise ValueError('Incompatible profile dimensions')
    def key(row):return (row['class'],row['method'],row['descriptor'])
    left={};right={}
    for row in a['hotspots']:left[key(row)]=left.get(key(row),0)+row['self']
    for row in b['hotspots']:right[key(row)]=right.get(key(row),0)+row['self']
    rows=[]
    for cls,method,desc in sorted(left.keys()|right.keys()):
        identity=(cls,method,desc);x,y=left.get(identity,0),right.get(identity,0)
        rows.append({'class':cls,'method':method,'descriptor':desc,'before':x,'after':y,'delta':y-x,
                     'before_share':x/a['total'] if a['total'] else None,'after_share':y/b['total'] if b['total'] else None})
    comparable=bool(before.get('environment')) and before.get('environment')==after.get('environment')
    return {'schema':'enswright.profile-diff/v1','metric':a['metric'],'unit':a['unit'],'rows':sorted(rows,key=lambda r:-abs(r['delta'])),
            'before_total':a['total'],'after_total':b['total'],'environment_metadata_matches':comparable,'performance_verdict':'ungraded',
            'limits':['Sample-weight differences can reflect run duration/load or sampler settings','Matching metadata does not prove equal hardware/workload; use repeated controlled benchmarks for a verdict','Top-2000 hotspot diff may omit low-ranked frames']}


def hypotheses(profile,**filters):
    report=hotspots(profile,limit=30,**filters);rows=[]
    for index,h in enumerate(report['hotspots']):
        if h['self']<=0:continue
        rows.append({'id':'hotspot-'+str(index),'kind':'measured-hotspot','evidence':h,'hypothesis':'Investigate frequency, repeated work and caller context',
                     'next_experiments':['define behavior oracle','measure a representative operation','compare one controlled intervention'],
                     'priority_within_metric':h['self_percent'],'root_cause_proven':False})
    for row in timings(profile)['groups'][:20]:
        if row['kind'] in ('jdk.SocketRead','jdk.FileRead','jdk.JavaMonitorEnter','jdk.ThreadPark'):
            rows.append({'id':'wait-'+str(len(rows)),'kind':'observed-wait','evidence':row,'hypothesis':'Check thread role, expected waits and synchronization/I/O boundaries','root_cause_proven':False})
    return {'schema':'enswright.optimization-hypotheses/v1','findings':rows,'limits':['Heuristic research leads, not automatic defect findings','Idle thread waits can be normal']}


def thread_dump(text):
    threads={};current=None;owners={};waiting={}
    for line in text.splitlines():
        match=re.match(r'^"([^"\n]+)"',line)
        if match:current=match[1];threads[current]={'name':current,'state':None,'locks':[],'waiting':[]}
        if current:
            state=re.search(r'java.lang.Thread.State:\s+(\S+)',line)
            if state:threads[current]['state']=state[1]
            lock=re.search(r'- locked <([^>]+)>',line)
            if lock:owners[lock[1]]=current;threads[current]['locks'].append(lock[1])
            wait=re.search(r'- waiting to (?:lock|re-lock in wait\(\)) <([^>]+)>',line)
            if wait:waiting[current]=wait[1];threads[current]['waiting'].append(wait[1])
    edges=[{'waiting_thread':t,'owner_thread':owners.get(lock),'lock':lock} for t,lock in waiting.items()]
    graph={e['waiting_thread']:e['owner_thread'] for e in edges if e['owner_thread']}
    cycles=[]
    for start in graph:
        path=[];seen={};node=start
        while node in graph:
            if node in seen:
                cycle=path[seen[node]:]
                if cycle and not any(set(cycle)==set(old) for old in cycles):cycles.append(cycle)
                break
            seen[node]=len(path);path.append(node);node=graph[node]
    return {'schema':'enswright.thread-analysis/v1','threads':list(threads.values()),'wait_for':edges,'potential_cycles':cycles,
            'jvm_reported_deadlock':'Found one Java-level deadlock' in text or 'Found 1 deadlock' in text,
            'limits':['Snapshot parser for standard JVM thread dumps; unsupported formats may omit edges','Only observed lock ownership is considered']}


def event_summary(profile,prefix):
    groups=defaultdict(list);attributes=[]
    for row in profile['spans']:
        if row['kind'].startswith(prefix):groups[row['kind']].append(row['duration_ms']);attributes.append(row.get('attrs',{}))
    return {'prefix':prefix,'measured':bool(groups),'groups':{k:distribution(v) for k,v in groups.items()},'attributes':attributes[:200],
            'limits':['Absent custom SQL/cache/packet/region/client events are unmeasured, never inferred from generic CPU stacks']}


def compare_trials(before,after,*,max_regression=.05,seed=0,bootstrap=2000,min_samples=5,lower_is_better=True):
    if not before or not after or len(before)>10000 or len(after)>10000 or not 100<=bootstrap<=10000 or not 0<=max_regression<1:raise ValueError('Invalid trial bounds')
    for v in [*before,*after]:
        if finite(v,nonnegative=True)<=0:raise ValueError('Trials require positive values')
    if len(before)<min_samples or len(after)<min_samples:return {'status':'inconclusive','passed':None,'reason':'insufficient-independent-trials'}
    rng=random.Random(seed);ratios=[]
    for _ in range(bootstrap):
        a=sum(rng.choice(before) for _ in before)/len(before);b=sum(rng.choice(after) for _ in after)/len(after);ratios.append(b/a-1)
    low,high=percentile(ratios,.025),percentile(ratios,.975)
    regression_low,regression_high=(low,high) if lower_is_better else (-high,-low)
    status='regression' if regression_low>max_regression else 'improved' if regression_high < -max_regression else 'within-budget' if regression_low>=-max_regression and regression_high<=max_regression else 'inconclusive'
    return {'status':status,'passed':False if status=='regression' else None if status=='inconclusive' else True,
            'relative_change':(sum(after)/len(after))/(sum(before)/len(before))-1,'bootstrap_interval_95':[low,high], 'seed':seed,'lower_is_better':lower_is_better,
            'limits':['Bootstrap of independent positive trial values; direction is explicit','Trials must represent independent repeated runs on comparable hardware/load; samples within one profile are not independent runs']}


def cache_analysis(profile):
    caches={}
    for row in profile['spans']:
        if not row['kind'].startswith('enswright.cache'):continue
        a=row.get('attrs',{});name=a.get('cacheName',a.get('operation','unknown'));result=caches.setdefault(name,{'hits':0,'misses':0,'entries':None,'counter_mode':None,'inconsistent_modes':False})
        mode=a.get('counter_mode')
        if mode not in ('delta','cumulative'):continue
        if result['counter_mode'] and result['counter_mode']!=mode:result['inconsistent_modes']=True;continue
        result['counter_mode']=mode
        for k in ('hits','misses'):
            if k in a:
                value=finite(a[k],nonnegative=True);result[k]=result[k]+value if mode=='delta' else value
        if 'entries' in a:result['entries']=finite(a['entries'],nonnegative=True)
    for result in caches.values():
        total=result['hits']+result['misses'];result['hit_ratio']=result['hits']/total if total and not result['inconsistent_modes'] else None
    return {'measured':bool(caches),'caches':caches,'limits':['Only explicitly instrumented cache events; cumulative counters must not reset within the selected profile']}


def traffic_analysis(profile):
    groups={}
    for row in profile['spans']:
        if not row['kind'].startswith('enswright.packet'):continue
        attrs=row.get('attrs',{});key=(attrs.get('direction','unknown'),attrs.get('player','unknown'));item=groups.setdefault(key,{'observed_packets':0,'observed_bytes':0,'byte_measurements':0})
        item['observed_packets']+=finite(attrs.get('packets',1),nonnegative=True)
        if 'bytes' in attrs and attrs.get('bytesMeasured',True):item['observed_bytes']+=finite(attrs['bytes'],nonnegative=True);item['byte_measurements']+=1
    return {'measured':bool(groups),'groups':[{'direction':k[0],'player':k[1],**v} for k,v in groups.items()],
            'limits':['No packet interception is assumed; only events supplied by an instrumentation adapter are counted','Observed bytes do not include uninstrumented packets or network framing unless the adapter measures them']}


def region_analysis(profile):
    regions=defaultdict(list);locations={}
    for row in profile['spans']:
        if not row['kind'].startswith('enswright.region.tick'):continue
        attrs=row.get('attrs',{});region=str(attrs.get('region','unknown'));regions[region].append(row['duration_ms'])
        if 'x' in attrs and 'z' in attrs:locations[region]={'x':attrs['x'],'z':attrs['z']}
    return {'measured':bool(regions),'regions':[{'region':key,'observed_tick_ms':distribution(v),'location':locations.get(key)} for key,v in regions.items()],
            'limits':['Requires explicit region-tick instrumentation; global scheduler observation intervals are not substituted','No single Folia TPS or ownership inference is fabricated']}


def heap_growth(before,after,*,class_contains=None):
    from .heap import root_paths
    left=root_paths(before)['histogram'];right=root_paths(after)['histogram'];rows=[]
    for cls in left.keys()|right.keys():
        if class_contains and class_contains not in cls:continue
        a=left.get(cls,{'count':0,'shallow_bytes':0});b=right.get(cls,{'count':0,'shallow_bytes':0})
        rows.append({'class':cls,'count_delta':b['count']-a['count'],'shallow_bytes_delta':b['shallow_bytes']-a['shallow_bytes']})
    return {'rows':sorted(rows,key=lambda r:-r['shallow_bytes_delta']),
            'limits':['Class counts and shallow sizes compare snapshots; GC phase/load differences can explain growth','Use expected object lifecycle and root paths before calling growth a leak']}


def jar_ownership(profile,plugins):
    import copy
    from .discovery import inspect_jar
    if not 1<=len(plugins)<=64:raise ValueError('Need 1..64 explicit plugin JARs')
    wanted={f['class'] for f in profile['frames'].values()};candidates=defaultdict(list);sources={};total=0
    for name,path in plugins.items():
        jar=inspect_jar(path);total+=jar['class_count']
        if total>500000:raise ValueError('Plugin class ownership budget exceeded')
        sources[name]={'sha256':jar['sha256'],'name_hint':jar['name_hint']}
        for cls in wanted.intersection(jar['classes']):candidates[cls].append(name)
    result=copy.deepcopy(profile)
    for f in result['frames'].values():
        possible=candidates.get(f['class'],[]);f['owner_candidates']=possible
        if not f.get('owner') and len(possible)==1:f['owner']=possible[0];f['owner_basis']='unique-explicit-plugin-jar-class'
    result['plugin_sources']=sources
    result['warnings'].append('Plugin JAR origin is not automatically caller responsibility; shaded/shared classes may be ambiguous')
    return result
