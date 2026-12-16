"""Automatic hook launch plans and honest coverage from actual agent receipts."""
import copy,json
from pathlib import Path
from .profile import provenance,validate

CATEGORIES=('jdbc','cache','listener','task','packet','world','region','client')
SCOPES={
 'jdbc':'Outermost Statement.execute* wall duration; SQL/bind values are not collected',
 'cache':'getIfPresent null/non-null hits; loading get/bulk/async hit ratios are not inferred',
 'listener':'RegisteredListener.callEvent dispatch including cancelled/filtered dispatch overhead',
 'task':'CraftTask.run and ScheduledTask implementation run bodies; unsupported internal entry points remain unmatched',
 'packet':'Mojang-named PacketEncoder/Decoder codec bytes; excludes unseen framing/encryption and player identity',
 'world':'Mojang-named ServerLevel.tick body; not all entity/chunk costs',
 'region':'ConcreteRegionTickHandle.tickRegion body; JVM-local identity, no fabricated coordinates',
 'client':'Mojang/Yarn/intermediary 1.21.4 GameRenderer render body; graphical runtime acceptance is separate; not GPU time'}

def launch_plan(agent,output,*,categories=CATEGORIES,max_events=200000,trace_prefix=None):
    if isinstance(categories,str) or not categories or len(categories)!=len(set(categories)) or set(categories)-set(CATEGORIES):raise ValueError('Choose explicit known hook categories')
    if not isinstance(max_events,int) or isinstance(max_events,bool) or not 1<=max_events<=500000:raise ValueError('max_events must be 1..500000')
    agent=Path(agent).resolve();out=Path(output).resolve()
    if not agent.is_file():raise ValueError('Agent JAR does not exist')
    prefix=trace_prefix or 'enswright.disabled.'
    import re
    if not re.fullmatch(r'[A-Za-z_$][A-Za-z0-9_$.]*\.',prefix):raise ValueError('Invalid trace package prefix')
    options=[f'-javaagent:{agent}={prefix}',f'-Denswright.trace.enabled={str(bool(trace_prefix)).lower()}',
        '-Denswright.hooks='+','.join(categories),f'-Denswright.hooks.maxEvents={max_events}',
        f'-Denswright.hooks.jfr={out}/hooks.jfr',f'-Denswright.hooks.status={out}/hooks-status.json',f'-Denswright.trace.file={out}/method-trace.jsonl']
    return {'schema':'enswright.hook-plan/v1','jvm_options':options,'output':str(out),'categories':{c:SCOPES[c] for c in categories},
            'retention':'Rolling JFR at most 64MiB / 5min; shutdown status records lifetime counters',
            'limits':['Install at JVM startup; does not attach or retransform already loaded classes','The hooks do not require the Paper bridge or execute Bukkit world calls','Transformation receipts and runtime observations are separate; no server-version compatibility is implied']}

def coverage(status):
    if status.get('schema')!='enswright.hook-status/v1':raise ValueError('Unknown hook status schema')
    enabled=status.get('enabled',[])
    if not isinstance(enabled,list) or not all(isinstance(x,str) for x in enabled):raise ValueError('Invalid enabled hook list')
    for key in ('limited','failures'):
        if not isinstance(status.get(key,0),int) or isinstance(status.get(key,0),bool) or status.get(key,0)<0:raise ValueError('Invalid hook counter')
    for values in status.get('transformed',{}).values():
        if not isinstance(values,list) or len(values)>2048 or not all(isinstance(x,str) for x in values):raise ValueError('Invalid transformation receipt')
    for value in status.get('observed',{}).values():
        if not isinstance(value,int) or isinstance(value,bool) or value<0:raise ValueError('Invalid observation counter')
    if set(enabled)-set(CATEGORIES):raise ValueError('Unknown hook category in status')
    limited=status.get('limited',0);failures=status.get('failures',0);rows=[]
    for category in CATEGORIES:
        classes=status.get('transformed',{}).get(category,[]);observed=status.get('observed',{}).get(category,0)
        state='disabled' if category not in enabled else 'measured' if observed else 'transformed-unobserved' if classes else 'unmatched'
        rows.append({'category':category,'state':state,'observed':observed,'transformed_classes':classes,'scope':SCOPES[category]})
    return {'schema':'enswright.hook-coverage/v1','process_state':status.get('state'),'categories':rows,
            'limited':limited,'failures':failures,'partial':bool(limited or failures or status.get('state')!='closed'),
            'errors':status.get('errors',[]),'retention':status.get('retention'),
            'limits':['Coverage describes this run only; fixture coverage does not certify a server implementation','Measured duration includes instrumentation disturbance; compare independent control runs']}

def read_status(path):
    # Some Java filesystem providers replace the target via unlink+rename.
    # Readers tolerate the short gap, but do not hide persistent corruption.
    import time
    path=Path(path)
    for attempt in range(3):
        try:
            with path.open('rb') as stream:body=stream.read(4*1024*1024+1)
            if len(body)>4*1024*1024:raise ValueError('Hook status exceeds 4MiB')
            return json.loads(body.decode('utf-8'))
        except (FileNotFoundError,json.JSONDecodeError):
            if attempt==2:raise
            time.sleep(.01)


def attach_status(profile,path):
    result=copy.deepcopy(profile);status=read_status(path);result['hook_coverage']=coverage(status)
    result['sources'].append(provenance(path,'automatic-hook-status'))
    if result['hook_coverage']['partial']:result['complete']=False;result['warnings'].append('Hook coverage is partial: running capture, limited events or failures')
    missing=[row['category'] for row in result['hook_coverage']['categories'] if row['state'] in ('unmatched','transformed-unobserved')]
    if missing:result['warnings'].append('Enabled hook categories without observations: '+', '.join(missing))
    result['warnings'].append('Hook JFR has rolling 64MiB/5min retention; status counts cover process lifetime, duration distributions cover retained events')
    return validate(result)


def snapshot_agent(directory,*,timeout=15):
    """Private authenticated loopback snapshot before terminating an owned JVM."""
    import urllib.request
    path=Path(directory)/'hooks-status.json'
    if not path.is_file():return {'snapshot':False,'reason':'No agent status'}
    status=read_status(path);control=status.get('control',{});port=control.get('port');token=control.get('token')
    if not isinstance(port,int) or not 1<=port<=65535 or not isinstance(token,str):return {'snapshot':False,'reason':'Agent has no snapshot control'}
    request=urllib.request.Request(f'http://127.0.0.1:{port}/snapshot',data=b'',method='POST',headers={'Authorization':'Bearer '+token})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=timeout) as response:
        return json.loads(response.read(4096))


def select_recording(path):
    path=Path(path)
    def valid(candidate):
        if not candidate.is_file() or candidate.stat().st_size<4:return False
        with candidate.open('rb') as stream:return stream.read(4)==b'FLR\x00'
    if valid(path):return path,False
    backup=path.with_name('hooks-checkpoint.jfr')
    if path.name=='hooks.jfr' and valid(backup):return backup,True
    raise ValueError('No valid final recording or pre-shutdown checkpoint')
