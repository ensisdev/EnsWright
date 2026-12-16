"""Unit-safe canonical profile data and loss-aware spark/JFR/trace adapters."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import uuid
from .jvm import command

MAX_RECORDS=500000


def finite(value,*,nonnegative=False):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or nonnegative and value<0:raise ValueError('Finite numeric measurement required')
    return value


def new_profile(name='profile',*,experiment=None,environment=None):
    return {'schema':'enswright.profile/v1','id':uuid.uuid4().hex,'name':name,'experiment':experiment,
            'environment':environment or {},'frames':{},'samples':[],'spans':[],'series':[],'markers':[],
            'sources':[],'warnings':[],'complete':True}


def frame(profile,cls,method,descriptor='',line=None,owner=None):
    value={'class':cls or '<unknown>','method':method or '<unknown>','descriptor':descriptor or '', 'line':line,'owner':owner}
    key=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()[:20]
    profile['frames'][key]=value;return key


def provenance(path,kind):
    path=Path(path)
    with path.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    return {'kind':kind,'name':path.name,'sha256':digest,'bytes':path.stat().st_size}


def validate(profile):
    if profile.get('schema')!='enswright.profile/v1':raise ValueError('Expected enswright.profile/v1')
    frames=profile['frames'];count=sum(len(profile.get(k,[])) for k in ('samples','spans','series','markers'))
    if count>MAX_RECORDS or len(frames)>200000:raise ValueError('Profile record budget exceeded')
    for row in profile['samples']:
        finite(row['weight'],nonnegative=True)
        if not row.get('metric') or not row.get('unit'):raise ValueError('Samples require explicit metric/unit')
        if row.get('ts_ms') is not None:finite(row['ts_ms'])
        if len(row['stack'])>512 or any(key not in frames for key in row['stack']):raise ValueError('Invalid stack frame reference')
    for row in profile['spans']:
        finite(row['start_ms']);finite(row['duration_ms'],nonnegative=True)
        if any(key not in frames for key in row.get('stack',[])):raise ValueError('Invalid span frame reference')
    for row in profile['series']:
        finite(row['ts_ms']);finite(row['value'])
        if not row.get('unit') or not row.get('scope'):raise ValueError('Series requires unit and scope')
    for row in profile['markers']:finite(row['ts_ms'])
    return profile


def from_spark(path,*,unit='spark-native-weight',metric='spark-weight',name=None):
    from .spark import read_profile
    source=read_profile(path);p=new_profile(name or Path(path).stem);p['sources']=[provenance(path,'spark')]
    p['source_metadata']=source.get('metadata',{});owners=source.get('classSources',{})
    for thread in source['threads']:
        nodes=thread.get('children',[]);parents=Counter()
        for node in nodes:
            for ref in node.get('childrenRefs',node.get('children_refs',[])):
                if type(ref)is not int or not 0<=ref<len(nodes):raise ValueError('Invalid spark child reference')
                parents[ref]+=1
        if any(n>1 for n in parents.values()):raise ValueError('Shared spark frame has ambiguous path weights')
        roots=thread.get('childrenRefs',thread.get('children_refs',[])) or [i for i in range(len(nodes)) if not parents[i]]
        seen=set();active=set();todo=[(root,[],False) for root in reversed(roots)]
        while todo:
            index,path,leaving=todo.pop()
            if type(index)is not int or not 0<=index<len(nodes):raise ValueError('Invalid spark root')
            if leaving:active.remove(index);continue
            if index in active:raise ValueError('Cyclic spark frame graph')
            if index in seen:raise ValueError('Repeated spark root/path')
            seen.add(index);active.add(index);node=nodes[index]
            cls=node.get('className',node.get('class_name',''));key=frame(p,cls,node.get('methodName',node.get('method_name')),node.get('methodDesc',''),node.get('lineNumber'),owners.get(cls))
            path=[*path,key]
            if len(path)>512:raise ValueError('Spark stack depth exceeds 512')
            weight=finite(sum(node.get('times',[])),nonnegative=True)
            children=node.get('childrenRefs',node.get('children_refs',[]));child_weight=sum(finite(sum(nodes[c].get('times',[])),nonnegative=True) for c in children)
            if child_weight>weight+max(1e-6,weight*.001):raise ValueError('Spark children exceed inclusive parent weight')
            own=max(0,weight-child_weight)
            if own:p['samples'].append({'ts_ms':None,'thread':thread.get('name','unknown'),'metric':metric,'unit':unit,'weight':own,'stack':path})
            todo.append((index,path,True));todo.extend((c,path,False) for c in reversed(children))
        if len(seen)!=len(nodes):raise ValueError('Unreachable/cyclic spark frames')
    p['warnings']=['Spark time-window mapping is not decoded; imported stacks are untimed',
                   'Spark weights retain declared native units; no CPU-ms or allocation-byte conversion is inferred']
    return validate(p)


def from_jfr_json(events,*,name='JFR'):
    p=new_profile(name)
    if isinstance(events,dict):events=events.get('recording',{}).get('events',events.get('events',[]))
    if len(events)>MAX_RECORDS:raise ValueError('JFR event budget exceeded')
    def millis(value):
        if isinstance(value,(int,float)):return finite(value)
        return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()*1000
    for event in events:
        kind=event.get('type',event.get('kind'));data=event.get('values',event)
        ts=millis(data.get('start_ms',data.get('startTime')))
        duration=data.get('duration_ms',0)
        finite(duration,nonnegative=True)
        thread=data.get('thread','unknown')
        if isinstance(thread,dict):thread=thread.get('javaName',thread.get('name','unknown'))
        stack=[]
        for f in data.get('stack',[]):stack.append(frame(p,f.get('class'),f.get('method'),f.get('descriptor',''),f.get('line')))
        attrs=data.get('attrs',{})
        if kind in ('jdk.ExecutionSample','jdk.NativeMethodSample'):
            p['samples'].append({'ts_ms':ts,'thread':thread,'metric':'execution-samples','unit':'samples','weight':1,'stack':stack,'attrs':attrs})
        elif kind in ('jdk.ObjectAllocationSample','jdk.ObjectAllocationOutsideTLAB','jdk.ObjectAllocationInNewTLAB'):
            field,metric={'jdk.ObjectAllocationSample':('weight','allocation-estimated-bytes'),
                          'jdk.ObjectAllocationOutsideTLAB':('allocationSize','allocation-outside-tlab-bytes'),
                          'jdk.ObjectAllocationInNewTLAB':('tlabSize','tlab-reserved-bytes')}[kind]
            if field in attrs:p['samples'].append({'ts_ms':ts,'thread':thread,'metric':metric,'unit':'bytes','weight':finite(attrs[field],nonnegative=True),'stack':stack,'attrs':attrs})
        elif kind=='jdk.CPULoad':
            for key in ('jvmUser','jvmSystem','machineTotal'):
                if key in attrs:p['series'].append({'ts_ms':ts,'name':'cpu.'+key,'value':attrs[key],'unit':'ratio','scope':'JVM' if key!='machineTotal' else 'machine'})
        elif kind=='jdk.GCHeapSummary' and 'heapUsed' in attrs:
            p['series'].append({'ts_ms':ts,'name':'heap.used.'+str(attrs.get('when','unknown')),'value':attrs['heapUsed'],'unit':'bytes','scope':'JVM'})
        elif kind in ('jdk.JavaMonitorEnter','jdk.JavaMonitorWait','jdk.ThreadPark','jdk.ThreadSleep','jdk.SocketRead','jdk.SocketWrite',
                       'jdk.FileRead','jdk.FileWrite','jdk.GarbageCollection','jdk.GCPhasePause') or kind and kind.startswith('enswright.'):
            p['spans'].append({'start_ms':ts,'duration_ms':duration,'thread':thread,'kind':kind,'stack':stack,'attrs':attrs})
    for row in p['spans']:
        if row['kind']=='enswright.hooks.summary':
            p['hook_summary']=row['attrs']
            if row['attrs'].get('limited',0) or row['attrs'].get('failures',0):
                p['complete']=False;p['warnings'].append('Automatic hooks reached an event limit or reported failures')
    if any(event.get('attrs',{}).get('unresolvedFrames') for event in events):p['warnings'].append('JFR contains unresolved frame metadata; placeholders preserve stack position')
    frame_warnings=list(p['warnings'])
    p['warnings']=frame_warnings+['Execution samples are not elapsed CPU milliseconds','Allocation sampling/reserved TLAB bytes are distinct metrics',
                   'Durations and series retain JFR provenance; missing event types are unmeasured']
    return validate(p)


def from_jfr(path,*,java='java',max_events=200000):
    path=Path(path).resolve()
    if not 1<=max_events<=MAX_RECORDS or path.stat().st_size>256*1024*1024:raise ValueError('JFR import budget exceeded')
    exporter=Path(__file__).parent/'assets/JfrExport.java'
    with tempfile.TemporaryDirectory() as tmp:
        output=Path(tmp)/'events.jsonl'
        result=subprocess.run(command(java,'--source','17',exporter,path,output,str(max_events)),capture_output=True,
                              text=True,encoding='utf-8',errors='replace',timeout=90)
        if result.returncode:raise ValueError('JFR exporter failed: '+result.stderr[-4000:])
        if output.stat().st_size>128*1024*1024:raise ValueError('Expanded JFR event budget exceeded')
        events=[json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
    p=from_jfr_json(events,name=path.stem);p['sources']=[provenance(path,'JFR')];return p


def from_trace(path,*,experiment=None):
    p=new_profile(Path(path).stem,experiment=experiment);p['sources']=[provenance(path,'method-trace')]
    if Path(path).stat().st_size>128*1024*1024:raise ValueError('Trace import byte budget exceeded')
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        row=json.loads(line)
        if len(p['spans'])>=MAX_RECORDS:raise ValueError('Trace record budget exceeded')
        if row.get('kind')=='dropped' or 'dropped' in row:
            dropped=row.get('dropped')
            if dropped is None or finite(dropped,nonnegative=True)>0:
                p['complete']=False;p['warnings'].append('Trace dropped events: '+str(dropped))
            continue
        if not any(k in row for k in ('durationNs','elapsed_ns','elapsedNs')):continue
        import re
        signature=row.get('method','');match=re.search(r'([\w.$]+)\.([\w$<>]+)\(',signature)
        key=frame(p,row.get('class') or (match[1] if match else None),match[2] if match else signature,row.get('descriptor',signature if match else ''))
        p['spans'].append({'start_ms':finite(row.get('startEpochMs',row.get('ts_ms',row.get('timeNs',0)/1e6))),
            'duration_ms':finite(row.get('durationNs',row.get('elapsed_ns',row.get('elapsedNs'))),nonnegative=True)/1e6,
            'thread':str(row.get('thread','unknown')),'kind':'enswright.method','stack':[key],
            'attrs':{'controller_clock_unknown':'startEpochMs' not in row and 'ts_ms' not in row}})
    p['clock']='runtime-monotonic-ms unless explicit epoch timestamps are provided'
    p['warnings'].append('Method durations overlap; trace clock is not aligned to JFR without calibration')
    return validate(p)


def read_profile(path):
    path=Path(path)
    if path.stat().st_size>256*1024*1024:raise ValueError('Canonical profile exceeds size budget')
    return validate(json.loads(path.read_text(encoding='utf-8')))


def write_profile(profile,path):
    validate(profile);Path(path).write_text(json.dumps(profile,ensure_ascii=False,allow_nan=False),encoding='utf-8');return str(Path(path).resolve())


def from_jmh(path):
    path=Path(path)
    if path.stat().st_size>32*1024*1024:raise ValueError('JMH import exceeds 32MiB')
    rows=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(rows,list) or not 1<=len(rows)<=10000:raise ValueError('JMH requires 1..10000 benchmark rows')
    for row in rows:
        if row.get('mode') not in ('avgt','thrpt','sample','ss') or not row.get('benchmark'):raise ValueError('Invalid JMH benchmark/mode')
        metric=row['primaryMetric'];finite(metric['score'],nonnegative=True)
        if not isinstance(metric.get('scoreUnit'),str):raise ValueError('JMH score unit is required')
        if 'scoreConfidence' in metric:metric['scoreConfidence']=[v if isinstance(v,(int,float)) and math.isfinite(v) else 'NaN' for v in metric['scoreConfidence']]
    p=new_profile(path.stem);p['sources']=[provenance(path,'JMH')];p['benchmarks']=rows
    p['environment']={'kind':'JMH metadata','runs':[{'jvm':r.get('jvm'),'jvmArgs':r.get('jvmArgs'),'jdkVersion':r.get('jdkVersion'),'jmhVersion':r.get('jmhVersion')} for r in rows]}
    p['warnings']=['JMH score rows have no event timestamps and are not converted into synthetic stack samples','Compare matching benchmark/params/mode/unit on equivalent hardware and settings']
    return validate(p)
