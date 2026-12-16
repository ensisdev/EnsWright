"""DeepTest coordinator: process workers, budgets, verification and resumable evidence."""
import copy,hashlib,json,os,signal,socket,subprocess,sys,time,uuid
from pathlib import Path
from .store import Queue,TERMINAL,identity,resources
from .io import save

LOCAL_KINDS=['inspect','scenario','workbench','profiler','command','minimize','performance','compare','repair']

def terminate(process):
    """Capture descendants before signalling; Lab servers can own separate process groups."""
    if process.poll() is not None:return
    if os.name=='nt':
        try:subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=2)
        except (OSError,subprocess.TimeoutExpired):pass
        if process.poll() is None:
            try:process.kill()
            except OSError:pass
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:pass
        return
    parents={}
    for item in Path('/proc').glob('[0-9]*/status'):
        try:
            lines=item.read_text().splitlines();parents[int(item.parent.name)]=int(next(x for x in lines if x.startswith('PPid:')).split()[1])
        except (OSError,StopIteration,ValueError):pass
    descendants={process.pid}
    while True:
        more={p for p,parent in parents.items() if parent in descendants}
        if more<=descendants:break
        descendants|=more
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    process.terminate()
    for pid in descendants-{process.pid}:
        try:os.kill(pid,signal.SIGTERM)
        except ProcessLookupError:pass
    try:process.wait(timeout=1)
    except subprocess.TimeoutExpired:pass
    for pid in descendants:
        try:os.kill(pid,signal.SIGKILL)
        except ProcessLookupError:pass
    process.wait(timeout=5)

class DeepTest:
    def __init__(self,root='.enswright-deep'):
        self.root=Path(root).resolve();self.queue=Queue(self.root);self._servers=[]
    def submit(self,plan):
        if plan.get('schema')!='enswright.deep-plan/v1':raise ValueError('Expected enswright.deep-plan/v1')
        jobs=copy.deepcopy(plan['jobs'])
        for s in jobs:
            if s['kind']=='performance':s['exclusive']=True
        result=self.queue.submit(jobs);save(self.root/'plan.json',plan);return result
    def followups(self):
        rows=self.queue.snapshot();ids={r['id'] for r in rows};jobs=[]
        for r in rows:
            spec=r['spec']
            if r['state']!='failed' or spec.get('derived_from') or spec['kind']=='research':continue
            if spec.get('verify_failure'):
                key=r['id']+'.verify'
                if len(key)>101:key=r['id'][:70]+'.'+identity(r['id'])[:12]+'.verify'
                if key not in ids:
                    s=copy.deepcopy(spec);s.update(id=key,derived_from=r['id'],role='verification',depends=[r['id']],after_any=True,verify_failure=False,minimize_failure=False);jobs.append(s)
            if spec.get('research_failure'):
                from .research import task
                key=r['id']+'.research'
                if len(key)>101:key=r['id'][:70]+'.'+identity(r['id'])[:12]+'.research'
                if key not in ids:
                    s=task({'feature':spec.get('feature'),'result':r['result'],'job':r['id']},job_id=key)
                    s.update(derived_from=r['id'],depends=[r['id']],after_any=True);jobs.append(s)
            if spec.get('minimize_failure') and spec['kind']=='scenario':
                key=r['id']+'.minimize'
                if len(key)>101:key=r['id'][:70]+'.'+identity(r['id'])[:12]+'.minimize'
                if key not in ids:
                    s=copy.deepcopy(spec);s.update(id=key,kind='minimize',derived_from=r['id'],role='minimizer',depends=[r['id']],after_any=True,verify_failure=False,minimize_failure=False);s['payload']['expected_signature']=r['result'].get('signature');jobs.append(s)
        if jobs:self.queue.submit(jobs)
    def run(self,*,max_workers=2,capacity=None,labels=(),host='local',max_seconds=3600,idle_seconds=1):
        if not isinstance(max_workers,int) or not 1<=max_workers<=128 or not 1<=max_seconds<=86400:raise ValueError('Invalid worker/run limit')
        cap=resources(capacity or {'cpu':max_workers,'memory_mb':max_workers*1024,'clients':max_workers*2});active={};started=time.monotonic();peak=0
        try:
            while time.monotonic()-started<max_seconds:
                self.followups()
                for token,task in list(active.items()):
                    proc=task['process'];claim=task['claim'];directory=task['directory']
                    accepted=self.queue.heartbeat(claim['id'],token)['accepted']
                    expired=time.monotonic()-task['started']>claim['spec']['timeout']
                    # Limit output/disk growth for owned directories. Host memory is admission-only.
                    disk_limit=claim['spec'].get('disk_mb',512)*1024*1024
                    disk=0
                    for file in directory.rglob('*'):
                        try:
                            if file.is_file() and not file.is_symlink():disk+=file.stat().st_size
                        except OSError:pass
                    if not accepted or expired or disk>disk_limit:
                        terminate(proc);result={'status':'cancelled' if not accepted else 'error','error':{'code':'CANCELLED' if not accepted else 'TIMEOUT' if expired else 'DISK_BUDGET','message':'Worker stopped by coordinator'}}
                        if accepted:self.queue.complete(claim['id'],token,result)
                        task['stream'].close();del active[token];continue
                    if proc.poll() is not None:
                        result_path=directory/'result.json'
                        try:result=json.loads(result_path.read_text()) if result_path.stat().st_size<=8*1024*1024 else {'status':'error','error':{'code':'RESULT_TOO_LARGE'}}
                        except (OSError,ValueError):result={'status':'error','error':{'code':'WORKER_CRASH','exit_code':proc.returncode}}
                        result['artifact_directory']=str(directory);result['spec_sha256']=identity(claim['spec'])
                        self.queue.complete(claim['id'],token,result);task['stream'].close();del active[token]
                self.followups()
                claimed=False
                while len(active)<max_workers:
                    claim=self.queue.claim('worker-'+uuid.uuid4().hex[:12],host=host,capacity=cap,labels=labels,kinds=LOCAL_KINDS)
                    if not claim:break
                    directory=self.root/'jobs'/claim['id']/str(claim['attempt']);directory.mkdir(parents=True,exist_ok=False);save(directory/'spec.json',claim['spec'])
                    stream=(directory/'worker.log').open('w',encoding='utf-8');env=dict(os.environ)
                    package_root=str(Path(__file__).resolve().parents[2]);env['PYTHONPATH']=package_root+os.pathsep+env.get('PYTHONPATH','')
                    proc=subprocess.Popen([sys.executable,'-m','enswright.deep.worker',str(directory/'spec.json'),str(directory)],stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=os.name!='nt')
                    active[claim['token']]={'process':proc,'claim':claim,'directory':directory,'stream':stream,'started':time.monotonic()};claimed=True;peak=max(peak,len(active))
                if not active:
                    self.followups();rows=self.queue.snapshot()
                    if not claimed:
                        # Unrunnable jobs remain queued, visible as pending, rather than silently passing.
                        break
                time.sleep(.05)
        finally:
            for token,task in active.items():
                terminate(task['process']);task['stream'].close();self.queue.complete(task['claim']['id'],token,{'status':'error','error':{'code':'RUN_INTERRUPTED','message':'Run budget exhausted or coordinator interrupted'}})
        report=self.report();report.update(peak_local_workers=peak,elapsed_seconds=time.monotonic()-started);save(self.root/'report.json',report)
        return report
    def report(self):
        from .reporting import report
        self.followups();return report(self)
    def call(self,action,**args):
        if action=='catalog':return {'schema':'enswright.deep-tools/v1','actions':ACTIONS,'limits':['No universal bug-free certificate','External agents provide reasoning and patches; existing engines perform observations','Local processes are not security sandboxes; Docker command jobs are optional']}
        if action=='specialists':
            from .research import SPECIALISTS
            return SPECIALISTS
        if action=='source.search':
            from .research import search
            return search(**args)
        if action=='research.apply':
            row=next(r for r in self.queue.snapshot() if r['id']==args['job'])
            if row['spec']['kind']!='research' or row['state']!='passed':raise ValueError('Completed research task required')
            proposed=row['result'].get('data',{}).get('proposed_jobs',[])
            if not 1<=len(proposed)<=20:raise ValueError('Need 1..20 proposed experiments')
            for spec in proposed:
                if spec['kind']=='research':raise ValueError('Submit concrete experiments rather than recursive research')
            return self.queue.submit(proposed)
        if action=='research.task':
            from .research import task
            job=task(**args);self.queue.submit([job]);return job
        if action=='evidence.read':
            from .research import evidence
            return evidence(self,**args)
        if action=='discover':
            from .planning import discover
            result=discover(**args);save(self.root/'discovery.json',result);return result
        if action=='generate':
            from .planning import generate
            return generate(**args)
        if action=='plan':
            from .planning import plan
            return plan(**args)
        if action=='submit':return self.submit(args['plan'])
        if action=='run':return self.run(**args)
        if action=='status':return {'jobs':self.queue.snapshot()}
        if action=='events':return self.queue.events(**args)
        if action=='cancel':return self.queue.cancel(**args)
        if action=='retry':return self.queue.retry(**args)
        if action=='claim':return self.queue.claim(**args)
        if action=='heartbeat':return self.queue.heartbeat(**args)
        if action=='complete':return self.queue.complete(**args)
        if action=='report':return self.report()
        if action=='export':
            from .reporting import bundle
            return bundle(self,args['output'])
        if action=='server.start':
            from .broker import start
            server,info=start(self,**args);self._servers.append(server);return info
        if action=='remote.work':
            from .broker import work
            return work(**args)
        raise ValueError('Unknown DeepTest action '+action)
    def close(self):
        for server in self._servers:server.shutdown();server.server_close()
        self._servers.clear()

ACTIONS=['research.apply','specialists','source.search','research.task','evidence.read','catalog','discover','generate','plan','submit','run','status','events','cancel','retry','claim','heartbeat','complete','report','export','server.start','remote.work']
