"""Bounded live metric capture, pre-trigger history and owned incident actions."""
from collections import deque
from contextlib import contextmanager
from pathlib import Path
import threading
import time
import uuid
from .errors import LabError,CapabilityError
from .profile import new_profile,finite,validate
from .model import select


class Probe:
    """Instrumentation for SDK operations or external adapters, with explicit ownership."""
    def __init__(self,profile=None):self.profile=profile or new_profile('instrumented operations');self.lock=threading.RLock()
    @contextmanager
    def operation(self,name,*,kind='enswright.operation',owner=None,**attrs):
        if not kind.startswith('enswright.'):raise ValueError('Custom instrumentation kinds must use enswright. prefix')
        started=time.monotonic_ns();wall=time.time()*1000;error=None
        try:yield
        except BaseException as exc:error=type(exc).__name__;raise
        finally:
            row={'start_ms':wall,'duration_ms':(time.monotonic_ns()-started)/1e6,'thread':threading.current_thread().name,
                 'kind':kind,'stack':[],'attrs':{'operation':name,'owner':owner,**attrs,'error':error}}
            with self.lock:
                if len(self.profile['spans'])>=100000:raise ValueError('Probe span budget exceeded')
                self.profile['spans'].append(row)
    def gauge(self,name,value,*,unit,scope,**attrs):
        with self.lock:
            if len(self.profile['series'])>=100000:raise ValueError('Probe series budget exceeded')
            self.profile['series'].append({'ts_ms':time.time()*1000,'name':name,'value':finite(value),'unit':unit,'scope':scope,'attrs':attrs})


def calibrate_clock(session):
    start_wall=time.time_ns();start=time.monotonic_ns()
    remote=session.call('object.static',**{'class':'java.lang.System','method':'nanoTime','parameterTypes':[],'arguments':[]})
    elapsed=time.monotonic_ns()-start
    return {'runtime_clock':'System.nanoTime','controller_clock':'unix-ms','offset_ms':(start_wall+elapsed/2)/1e6-remote/1e6,
            'uncertainty_ms':elapsed/2e6,'limits':['Midpoint transport estimate; latency asymmetry and clock changes add uncertainty']}


def import_journal(profile,journal,calibration):
    for event in journal.get('events',[]):
        if 'timeNs' not in event:continue
        stamp=event['timeNs']/1e6+calibration['offset_ms'];data=event.get('data')
        if event.get('type')=='operation' and isinstance(data,dict) and 'elapsedNs' in data:
            duration=data['elapsedNs']/1e6
            profile['spans'].append({'start_ms':stamp-duration,'duration_ms':duration,'thread':'runtime-bridge','kind':'enswright.runtime-rpc','stack':[],
                                    'attrs':{'operation':data.get('method'),'scope':'bridge handler; not isolated plugin cost'}})
        else:profile['markers'].append({'ts_ms':stamp,'name':event.get('type','event'),'attrs':data,'clock_uncertainty_ms':calibration['uncertainty_ms']})
    profile['clock_calibration']=calibration
    return validate(profile)


class LiveCapture:
    before_sessions=True
    def __init__(self,session,store,plan):
        self.session=session;self.store=store;self.plan=plan;self.stop_event=threading.Event();self.error=None;self.incidents=[]
        self.interval=plan.get('interval_seconds',1);self.duration=plan.get('duration_seconds',60);self.max_samples=plan.get('max_samples',1000)
        if not .1<=self.interval<=60 or not 0<self.duration<=3600 or not 1<=self.max_samples<=10000:raise ValueError('Invalid capture bounds')
        self.probes=plan.get('probes',[{'name':'heap.used','method':'metrics','path':'heapUsedBytes','unit':'bytes','scope':'JVM'},
                                    {'name':'threads','method':'metrics','path':'threadCount','unit':'threads','scope':'JVM'}])
        if not 1<=len(self.probes)<=50:raise ValueError('Need 1..50 probes')
        capabilities=session.capabilities();operations=set(capabilities.get('operations',[]))
        for probe in self.probes:
            if not probe.get('unit') or not probe.get('scope'):raise ValueError('Probe unit and scope required')
            if probe['method'] not in operations:raise CapabilityError('UNSUPPORTED',probe['method'])
        if len({p['name'] for p in self.probes})!=len(self.probes):raise ValueError('Probe names must be unique')
        if self.max_samples*(len(self.probes)+1)+10000>500000:raise ValueError('Capture plan exceeds canonical record budget')
        if not 0<=plan.get('cooldown_seconds',30)<=3600:raise ValueError('Invalid capture cooldown')
        if plan.get('jfr_seconds') is not None and (type(plan['jfr_seconds'])is not int or not 1<=plan['jfr_seconds']<=300):raise ValueError('jfr_seconds must be 1..300')
        known={p['name'] for p in self.probes}
        for trigger in plan.get('triggers',[]):
            if trigger['probe'] not in known or trigger.get('op','gt') not in ('gt','gte','lt','lte'):raise ValueError('Invalid trigger')
            finite(trigger['threshold'])
        self.profile=new_profile(plan.get('name','live capture'),experiment=getattr(session,'experiment_id',None))
        self.profile['warnings']=['RPC collector cost includes transport','Server tickIntervalMs is scheduler observation interval, not MSPT']
        self.id=self.profile['id'];self.samples=0;self.prelude=deque(maxlen=min(1000,plan.get('prelude_samples',30)));self.cooldown_until=0;self.active_jfr=False;self.jfr_deadline=None
        self.lock=threading.RLock();self.store.put(self.profile)
        self.thread=threading.Thread(target=self._loop,daemon=True);self.thread.start()
    def _finish_jfr(self):
        if not self.active_jfr:return
        try:
            exported=self.session.jfr_stop();self.incidents[-1]['jfr']=exported
        finally:self.active_jfr=False
    def _trigger(self,reason):
        incident={'id':uuid.uuid4().hex,'ts_ms':time.time()*1000,'reason':reason,'prelude':list(self.prelude),'artifacts':[]}
        self.incidents.append(incident);self.profile['markers'].append({'ts_ms':incident['ts_ms'],'name':'trigger: '+str(reason)})
        operations=set(self.session.capabilities().get('operations',[]))
        if self.plan.get('thread_dump',True) and 'debug.threads' in operations:
            try:incident['threads']=self.session.call('debug.threads')
            except LabError as exc:incident['thread_error']=exc.as_dict()
        seconds=self.plan.get('jfr_seconds')
        if seconds:
            if not isinstance(seconds,int) or not 1<=seconds<=300:raise ValueError('jfr_seconds must be 1..300')
            if getattr(self.session,'_jfr_active',False):incident['jfr_skipped']='Existing recording belongs to caller'
            else:
                try:self.session.jfr_start(duration_seconds=seconds);self.active_jfr=True;self.jfr_deadline=time.monotonic()+seconds
                except LabError as exc:incident['jfr_error']=exc.as_dict()
        self.cooldown_until=time.monotonic()+self.plan.get('cooldown_seconds',30)
    def _sample(self):
        cache={};values={};start=time.monotonic_ns();stamp=time.time()*1000
        for probe in self.probes:
            key=(probe['method'],str(probe.get('params',{})))
            if key not in cache:cache[key]=self.session.call(probe['method'],**probe.get('params',{}))
            value=select(cache[key],probe.get('path',''));value=len(value) if probe.get('count') else finite(value)
            values[probe['name']]=value
            self.profile['series'].append({'ts_ms':stamp,'name':probe['name'],'value':value,'unit':probe['unit'],'scope':probe['scope']})
        cost=(time.monotonic_ns()-start)/1e6
        self.profile['series'].append({'ts_ms':stamp,'name':'collector.elapsed','value':cost,'unit':'ms','scope':'controller'})
        self.prelude.append({'ts_ms':stamp,'values':values});self.samples+=1
        if time.monotonic()>=self.cooldown_until and not self.active_jfr:
            for trigger in self.plan.get('triggers',[]):
                value=values[trigger['probe']];limit=trigger['threshold'];op=trigger.get('op','gt')
                hit={'gt':value>limit,'gte':value>=limit,'lt':value<limit,'lte':value<=limit}[op]
                if hit:self._trigger({'probe':trigger['probe'],'value':value,'threshold':limit,'op':op});break
        self.store.put(self.profile)
    def _loop(self):
        started=time.monotonic()
        try:
            while not self.stop_event.is_set() and self.samples<self.max_samples and time.monotonic()-started<self.duration:
                with self.lock:
                    if self.active_jfr and time.monotonic()>=self.jfr_deadline:self._finish_jfr()
                    self._sample()
                if self.stop_event.wait(self.interval):break
        except (LabError,OSError,ValueError,KeyError,TypeError) as exc:
            self.error=exc.as_dict() if isinstance(exc,LabError) else {'message':str(exc)};self.profile['complete']=False
            try:
                if not self.incidents:self._trigger({'collector_failure':self.error})
            except Exception:pass
        finally:
            try:self._finish_jfr()
            except (LabError,OSError) as exc:self.error={'jfr_stop_error':str(exc)};self.profile['complete']=False
            self.profile['incidents']=self.incidents;self.profile['collector_error']=self.error;self.store.put(self.profile)
    def status(self):
        with self.lock:return {'capture':self.id,'profile':self.id,'running':self.thread.is_alive(),'samples':self.samples,'incidents':len(self.incidents),'error':self.error}
    def close(self):
        self.stop_event.set();self.thread.join(timeout=40)
        if self.thread.is_alive():raise LabError('CAPTURE_STOP_TIMEOUT','Collector transport did not return')
        return self.status()
