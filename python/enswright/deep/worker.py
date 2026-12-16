"""Isolated job interpreter. Every test owns its Lab and fresh working directory."""
import contextlib,copy,hashlib,json,math,os,random,shutil,signal,statistics,subprocess,sys,time,traceback
from pathlib import Path
from .store import encoded,identity
from ..errors import LabError,CapabilityError

class Unsupported(Exception):pass

from .io import save

def expand(value,variables):
    if isinstance(value,str):
        if value in variables:return variables[value]
        for key,replacement in variables.items():value=value.replace(key,str(replacement))
        return value
    if isinstance(value,dict):return {k:expand(v,variables) for k,v in value.items()}
    if isinstance(value,list):return [expand(v,variables) for v in value]
    return value

@contextlib.contextmanager
def environment(target,directory):
    from .. import Lab
    from ..runtimes import prepare,start
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False)
    lab=Lab(directory/'lab',target.get('java'));session=None;targets={};port=None;node_labs=[]
    try:
        backend=target.get('backend','mock')
        options=copy.deepcopy(target.get('options',{}))
        if backend=='network':
            nodes=target.get('nodes',[])
            if not 1<=len(nodes)<=16:raise ValueError('Network needs 1..16 ordered nodes')
            variables={};launched_nodes={};sessions={}
            from .store import identifier
            for node in nodes:
                name=identifier(node['id'])
                if name in launched_nodes:raise ValueError('Duplicate network node')
                node_lab=Lab(directory/('lab-'+name),node.get('java',target.get('java')));node_labs.append(node_lab)
                prepared=prepare(node['family'],node['version'],node['cache'],directory/('server-'+name),**expand(node.get('options',{}),variables))
                launched=start(node_lab,prepared['manifest'],**node.get('start',{}));launched_nodes[name]=prepared
                variables['${'+name+'.port}']=prepared['runtime']['port']
                if launched.get('session'):sessions[name]=node_lab.sessions[launched['session']]
            if target['primary'] not in sessions:raise Unsupported('Network primary must expose a bridge session')
            targets.update(sessions);session=sessions[target['primary']];session.deep_runtime={k:v['runtime']['artifact'] for k,v in launched_nodes.items()};port=launched_nodes[target.get('connect',target['primary'])]['runtime']['port']
        elif backend=='runtime':
            if target.get('available') is False:raise Unsupported(target.get('reason','Runtime is not published'))
            prepared=prepare(target['family'],target['version'],target['cache'],directory/'server',**options)
            launched=start(lab,prepared['manifest'],**target.get('start',{}))
            if not launched.get('session'):raise Unsupported('Scenario needs a bridge session; native/console captures are profiling-only')
            session=lab.sessions[launched['session']];session.deep_runtime=prepared['runtime']['artifact'];port=prepared['runtime']['port']
        elif backend in ('mock','paper','method'):
            session=getattr(lab,backend)(**options)
            port=getattr(session,'port',None)
        else:raise Unsupported('Unknown scenario backend '+backend)
        if target.get('bots'):
            spec=target['bots'];bots=lab.bots(spec['runtime']);targets['bot']=bots
            for actor in spec.get('players',[]):bots.call('bot.create',**expand(actor,{'${port}':port}))
        targets['server']=session
        yield lab,session,targets,{'${port}':port}
    finally:
        for node_lab in reversed(node_labs):node_lab.close()
        lab.close()

def scenario_run(payload,directory):
    from ..scenario import execute
    from ..model import select
    from ..fuzz import check_rule
    target=payload['target']
    with environment(target,directory) as (lab,session,targets,variables):
        if payload.get('setup'):
            setup=execute(session,expand(payload['setup'],variables),targets)
            if not setup['passed']:raise LabError('SETUP_FAILED','Fixture setup failed',setup)
        started=time.perf_counter_ns();result=execute(session,expand(payload['scenario'],variables),targets);elapsed=time.perf_counter_ns()-started
        result.update(elapsed_ns=elapsed,probes={},checks=[],runtime_artifacts=getattr(session,'deep_runtime',None))
        if result['passed']:
            for name,probe in payload.get('probes',{}).items():
                handle=targets[probe.get('target','server')];result['probes'][name]=select(handle.call(probe['method'],**expand(probe.get('params',{}),variables)),probe.get('path',''))
            for rule in payload.get('rules',[]):result['checks'].append({'rule':rule,'passed':check_rule(rule,result['probes'],[])})
            if result['checks']:result['passed']=all(c['passed'] for c in result['checks'])
        return result

def failure_signature(data):
    if data.get('steps'):
        failed=next((s for s in reversed(data['steps']) if not s['ok']),None)
        if failed:
            error=failed['error'];return {'code':error.get('code'),'assert':error.get('details',{}).get('assert') if isinstance(error.get('details'),dict) else None,'actual':error.get('details',{}).get('actual') if isinstance(error.get('details'),dict) else None}
    if data.get('checks'):return {'code':'ORACLE_FAILED','rules':[c['rule'] for c in data['checks'] if not c['passed']]}
    return {'code':data.get('code','TEST_FAILED')}

def outcome(data):
    if isinstance(data,dict) and data.get('passed') is False:
        signature=failure_signature(data)
        code=signature['code']
        status='unsupported' if code in ('UNSUPPORTED','METHOD_NOT_SUPPORTED','CAPABILITY_UNSUPPORTED') else 'error' if code in ('INVALID_SCENARIO','SETUP_FAILED','WAIT_TIMEOUT','RPC_TIMEOUT') else 'failed'
        return {'status':status,'data':data,'signature':signature}
    if isinstance(data,dict) and data.get('passed') is None and 'passed' in data:return {'status':'unsupported','data':data,'reason':'No conclusive verdict'}
    return {'status':'passed','data':data}

def run_job(spec,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);p=spec.get('payload',{});kind=spec['kind'];random.seed(p.get('seed',0))
    if kind=='inspect':
        from .planning import discover
        return outcome(discover(**p))
    if kind=='research':raise Unsupported('External reasoning agent must claim this research job through MCP or the broker')
    if kind=='scenario':return outcome(scenario_run(p,directory/'environment'))
    if kind in ('workbench','profiler'):
        from .. import Lab
        lab=Lab(directory/'lab',p.get('java'))
        try:
            surface=lab.workbench if kind=='workbench' else lab.profiler
            results=[]
            for step in p.get('steps',[{'action':p.get('action'),'arguments':p.get('arguments',{})}]):
                results.append(surface.call(step['action'],**step.get('arguments',{})))
                if isinstance(results[-1],dict) and results[-1].get('passed') is False:return outcome(results[-1])
            return outcome({'passed':True,'results':results})
        finally:lab.close()
    if kind=='command':return command_job(p,directory,spec['resources'])
    if kind=='minimize':
        from ..testing import minimize
        reference=p.get('expected_signature');counter=0
        def reproduces(steps):
            nonlocal reference,counter
            counter+=1;data=scenario_run({**p,'scenario':{**p['scenario'],'steps':steps}},directory/f'candidate-{counter}');result=outcome(data)
            if result['status']=='error':
                if result.get('signature',{}).get('code') in ('INVALID_SCENARIO','WAIT_TIMEOUT'):return False
                raise LabError('UNRELATED_FAILURE','Infrastructure failure during minimization',result)
            if result['status']!='failed':return False
            signature=result['signature']
            if reference is None:reference=signature
            return signature==reference
        result=minimize(p['scenario']['steps'],reproduces,budget=p.get('budget',30));result['scenario']={**p['scenario'],'steps':result.pop('steps')};result['signature']=reference
        return outcome(result)
    if kind=='performance':
        warmups=p.get('warmups',1);repeats=p.get('repeats',5)
        if not isinstance(repeats,int) or not 3<=repeats<=100 or not isinstance(warmups,int) or not 0<=warmups<=20:raise ValueError('Performance requires 3..100 repeats and 0..20 warmups')
        records=[]
        for i in range(warmups+repeats):
            result=scenario_run(p,directory/f'repeat-{i}')
            if not result['passed']:return outcome(result)
            if i>=warmups:records.append({'scenario_elapsed_ms':result['elapsed_ns']/1e6,**result['probes']})
        names=set.intersection(*(set(r) for r in records));stats={}
        for name in names:
            values=[r[name] for r in records]
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):continue
            rng=random.Random(p.get('seed',0));means=sorted(statistics.mean(rng.choices(values,k=len(values))) for _ in range(1000))
            stats[name]={'samples':values,'mean':statistics.mean(values),'median':statistics.median(values),'min':min(values),'max':max(values),'bootstrap_mean_95':[means[24],means[974]]}
        from ..performance import budget_score
        scores=budget_score({n:s['median'] for n,s in stats.items()},p.get('budgets',{}))
        failed=any(m.get('passed') is False for m in scores['metrics'].values())
        unmeasured=any(m.get('status')=='unmeasured' for m in scores['metrics'].values())
        return {'status':'failed' if failed else 'unsupported' if unmeasured else 'passed','signature':{'code':'PERFORMANCE_BUDGET'} if failed else None,'data':{'passed':False if failed else None if unmeasured else True,'statistics':stats,'scores':scores,'warmups':warmups,'repeats':repeats,'limits':['Controller scenario duration is not MSPT or method CPU time','Fresh environment per repeat; warmups do not imply JVM JIT steady state','Confidence intervals are bootstrap estimates, not proof of causality']}}
    if kind=='compare':
        from ..testing import json_diff,normalize
        left=json.loads(Path(p['before']).read_text());right=json.loads(Path(p['after']).read_text())
        differences=json_diff(normalize(left,p.get('ignore',[])),normalize(right,p.get('ignore',[])))
        return outcome({'passed':not differences,'differences':differences})
    if kind=='repair':return repair_job(p,directory)
    raise ValueError('Unknown job kind')

def command_job(p,directory,budgets):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    argv=p['argv']
    if not isinstance(argv,list) or not argv or not all(isinstance(v,str) and '\x00' not in v for v in argv):raise ValueError('argv must be an argument array')
    cwd=directory/'workspace';cwd.mkdir()
    if p.get('source'):
        source=Path(p['source']).resolve()
        if source==directory or directory.is_relative_to(source):raise ValueError('Workspace copy cannot contain job directory')
        shutil.copytree(source,cwd,dirs_exist_ok=True,ignore=shutil.ignore_patterns('.git','node_modules','.enslab-downloads','.enslab-game-runs','__pycache__'))
    elif p.get('isolation')=='docker':pass
    if p.get('isolation')=='docker':
        if not shutil.which('docker'):raise Unsupported('Docker is not installed; no sandbox was substituted')
        image=p['image']
        if not isinstance(image,str) or not image or image.startswith('-'):raise ValueError('Invalid image')
        argv=['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','256','--cpus',str(budgets['cpu']),'--memory',str(int(budgets['memory_mb']))+'m','--tmpfs','/tmp:rw,noexec,nosuid,size=128m','-v',str(cwd)+':/work:rw','-w','/work',image,*argv]
    substitutions={'${workspace}':str(cwd),'${python}':sys.executable}
    argv=[substitutions.get(x,x) for x in argv]
    with (directory/'stdout.log').open('w',encoding='utf-8') as out,(directory/'stderr.log').open('w',encoding='utf-8') as err:
        result=subprocess.run(argv,cwd=cwd,stdout=out,stderr=err,timeout=p.get('command_timeout',300),env={**os.environ,'ENSWRIGHT_JOB_DIR':str(directory),'ENSWRIGHT_SEED':str(p.get('seed',0))})
    data={'passed':result.returncode==0,'exit_code':result.returncode,'isolation':'docker' if p.get('isolation')=='docker' else 'owned-process; not a security sandbox'}
    if p.get('result_file'):
        path=(cwd/p['result_file']).resolve()
        if not path.is_relative_to(cwd) or path.is_symlink() or path.stat().st_size>4*1024*1024:raise ValueError('Invalid result file')
        observation=json.loads(path.read_text());data['observation']=observation
        if isinstance(observation,dict) and observation.get('passed') is False:data['passed']=False
    return outcome(data)

def repair_job(p,directory):
    source=Path(p['source']).resolve();workspace=directory/'repair-workspace'
    if directory.is_relative_to(source):raise ValueError('Repair workspace must be outside original source')
    shutil.copytree(source,workspace,ignore=shutil.ignore_patterns('.git','node_modules','__pycache__','.enslab-downloads','.enslab-game-runs'))
    changes=[]
    for edit in p.get('edits',[]):
        path=(workspace/edit['path']).resolve()
        if not path.is_relative_to(workspace) or path.is_symlink():raise ValueError('Edit escapes repair workspace')
        before=path.read_bytes() if path.exists() else b''
        if hashlib.sha256(before).hexdigest()!=edit['before_sha256']:raise ValueError('Repair preimage changed')
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(edit['content'],encoding='utf-8');changes.append({'path':edit['path'],'before_sha256':edit['before_sha256'],'after_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    import difflib
    diffs=[]
    for edit in p.get('edits',[]):
        original=source/edit['path'];before=original.read_text().splitlines(True) if original.exists() else []
        diffs.extend(difflib.unified_diff(before,(workspace/edit['path']).read_text().splitlines(True),fromfile='a/'+edit['path'],tofile='b/'+edit['path']))
    (directory/'repair.diff').write_text(''.join(diffs))
    checks=[]
    if not p.get('checks'):raise ValueError('Repair requires regression checks')
    for i,check in enumerate(p['checks']):checks.append(command_job({**check,'source':str(workspace)},directory/f'check-{i}',{'cpu':1,'memory_mb':512,'clients':0}))
    return outcome({'passed':all(c['status']=='passed' for c in checks),'changes':changes,'checks':checks,'diff':str(directory/'repair.diff'),'limits':['Explicit agent-supplied edits; no embedded code-writing model','Original source is unchanged; publication/merge is outside this operation']})

def main():
    spec=json.loads(Path(sys.argv[1]).read_text());directory=Path(sys.argv[2]);started=time.time()
    def interrupted(signum,frame):raise InterruptedError('Job cancelled')
    signal.signal(signal.SIGTERM,interrupted)
    try:result=run_job(spec,directory)
    except (Unsupported,CapabilityError) as e:result={'status':'unsupported','error':{'code':getattr(e,'code','UNSUPPORTED'),'message':str(e)}}
    except BaseException as e:
        result={'status':'cancelled' if isinstance(e,InterruptedError) else 'error','error':e.as_dict() if isinstance(e,LabError) else {'code':type(e).__name__,'message':str(e)}}
        (directory/'traceback.log').write_text(traceback.format_exc())
    result.update(started_at=started,finished_at=time.time(),worker_pid=os.getpid(),machine={'platform':__import__('platform').platform(),'architecture':__import__('platform').machine(),'logical_cpus':os.cpu_count(),'python':sys.version.split()[0]});save(directory/'result.json',result)

if __name__=='__main__':main()
