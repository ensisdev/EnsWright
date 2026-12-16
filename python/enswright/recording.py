"""Portable action recording from controller calls and observed player events."""
import json
from pathlib import Path
import time
from .scenario import execute
from .errors import LabError, CapabilityError

_REPLAYABLE={'player.create','player.command','player.look','player.move','player.teleport','player.give','player.permission','player.op',
             'inventory.click','inventory.close','time.advance','bot.create','bot.disconnect','client.connect','client.mouse','client.key','client.text'}


def from_calls(calls,name='recorded',include_waits=False):
    steps=[];skipped=[]
    for row in calls:
        method=row.get('method')
        if method in _REPLAYABLE and row.get('ok',True):
            step={'method':method,'params':row.get('params',{})}
            if row.get('target'):step['target']=row['target']
            steps.append(step)
        else:skipped.append({'seq':row.get('seq'),'method':method})
    return {'scenario':{'schema':'enswright.scenario/v1','name':name,'steps':steps},'skipped':skipped,
            'limits':['Object handles and observation calls are not portable replay actions','Controller ordering is not deterministic JVM thread scheduling']}


def from_events(events,*,target='server',player=None):
    calls=[];unsupported=[]
    clicks={'LEFT':(0,'PICKUP'),'RIGHT':(1,'PICKUP'),'SHIFT_LEFT':(0,'QUICK_MOVE'),'SHIFT_RIGHT':(1,'QUICK_MOVE'),
            'DOUBLE_CLICK':(0,'PICKUP_ALL'),'DROP':(0,'THROW'),'CONTROL_DROP':(1,'THROW')}
    for row in events:
        data=row.get('data',{})
        if not isinstance(data,dict) or player and data.get('player')!=player:continue
        kind=row.get('type');params={'player':data.get('player')}
        if data.get('cancelled'):continue
        if kind=='player.command':params['command']=data['command'].lstrip('/');method='player.command'
        elif kind=='inventory.close':method='inventory.close'
        elif kind=='inventory.click' and data.get('click') in clicks:
            button,action=clicks[data['click']];params.update(slot=data['slot'],button=button,action=action);method='inventory.click'
        else:unsupported.append(kind);continue
        calls.append({'method':method,'params':params,'target':target,'ok':True})
    result=from_calls(calls,'player-recording');result['unsupported_events']=sorted(set(unsupported));return result


class Recorder:
    def __init__(self,session):self.session=session;self.calls=[]
    def call(self,method,**params):
        start=time.monotonic_ns()
        result=self.session.call(method,**params)
        self.calls.append({'method':method,'params':params,'ok':True,'elapsed_ns':time.monotonic_ns()-start})
        return result
    def save(self,path):
        result=from_calls(self.calls)
        Path(path).write_text(json.dumps(result,indent=2));return result


def replay(factory,scenario,*,targets_factory=None):
    with factory() as session:
        return execute(session,scenario,targets_factory(session) if targets_factory else None)


def persona(scenario,kind,*,repeats=2):
    """Action variants only. Correctness requires independent assertions/oracles."""
    import copy
    result=copy.deepcopy(scenario);steps=result['steps']
    if kind=='double-click':
        result['steps']=[{'repeat':{'count':repeats,'steps':[step]}} if step.get('method')=='inventory.click' else step for step in steps]
    elif kind=='impatient':result['steps']=[step for step in steps if 'wait' not in step]
    elif kind=='right-click':
        for step in steps:
            if step.get('method')=='inventory.click':step.setdefault('params',{})['button']=1
    elif kind=='shift-click':
        for step in steps:
            if step.get('method')=='inventory.click':step.setdefault('params',{})['action']='QUICK_MOVE'
    elif kind!='normal':raise ValueError('Unknown persona')
    result['name']=scenario.get('name','scenario')+'-'+kind
    return result


class LiveRecorder:
    """Poll real server events and optional position samples; replay positions by teleport."""
    def __init__(self,session,*,player=None,target='server',interval=.1,max_seconds=300,max_samples=10000,movement=False):
        import threading
        if not .01<=interval<=5 or not 0<max_seconds<=3600 or not 1<=max_samples<=10000:raise ValueError('Invalid recording limits')
        if movement and not player:raise ValueError('Movement recording needs a player')
        self.session=session;self.player=player;self.target=target;self.interval=interval;self.duration=max_seconds;self.limit=max_samples;self.movement=movement
        initial=session.call('events');self.after=initial.get('latest',0)
        self.stop_event=threading.Event();self.samples=[];self.error=None;self.result=None;self.bounded=False;self.last_position=None
        self.thread=threading.Thread(target=self._poll,daemon=True);self.thread.start()
    def _poll(self):
        started=time.monotonic();polls=0
        try:
            while not self.stop_event.is_set():
                if time.monotonic()-started>=self.duration or polls>=self.limit:self.bounded=True;break
                polls+=1;events=self.session.call('events',after=self.after)
                if events.get('truncated'):raise LabError('RECORDING_TRUNCATED','Server journal lost events between polls')
                now=time.monotonic()-started
                for event in events.get('events',[]):
                    if event.get('seq',0)<=self.after:continue
                    self.after=event['seq'];converted=from_events([event],target=self.target,player=self.player)
                    for step in converted['scenario']['steps']:self.samples.append({'seconds':now,'step':step})
                if self.movement:
                    state=self.session.call('player.state',player=self.player)
                    if not all(k in state for k in ('x','y','z')):raise CapabilityError('UNSUPPORTED','Movement recorder needs server XYZ player.state')
                    position={k:state[k] for k in ('world','x','y','z') if k in state}
                    if position!=self.last_position:
                        self.samples.append({'seconds':time.monotonic()-started,'step':{'target':'server','method':'player.teleport','params':{'player':self.player,**position}}})
                        self.last_position=position
                if len(self.samples)>self.limit:raise LabError('RECORDING_LIMIT','Action recording budget reached')
                if self.stop_event.wait(self.interval):break
        except (LabError,OSError,ValueError) as exc:self.error=exc.as_dict() if isinstance(exc,LabError) else {'message':str(exc)}
    def close(self):
        if self.result is not None:return self.result
        self.stop_event.set();self.thread.join(timeout=35)
        if self.thread.is_alive():raise LabError('RECORDING_STOP_TIMEOUT','Recorder is still waiting on a transport')
        steps=[];last=0
        for row in self.samples:
            gap=row['seconds']-last
            if gap>=.001:steps.append({'sleep':min(60,gap)})
            steps.append(row['step']);last=row['seconds']
        self.result={'scenario':{'schema':'enswright.scenario/v1','name':'live-player-recording','steps':steps},
                     'error':self.error,'passed':False if self.error else None,'bounded':self.bounded,'samples':len(self.samples),'interval_seconds':self.interval,
                     'limits':['Position sampling replays teleports, not original client movement physics','Event/sample timing is polling granularity, not deterministic JVM scheduling','Actor creation and clean world setup must be supplied by the replay fixture']}
        return self.result
