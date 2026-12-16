"""Unified agent action surface for the 36-feature execution workbench."""
import json
from pathlib import Path
import uuid
from .adapters import AdapterRegistry,Operation
from .errors import LabError,CapabilityError
from .timeline import Timeline,CollectorRegistry


class Workbench:
    def __init__(self,lab):
        self.lab=lab;self.adapters=AdapterRegistry();self.proxies={};self.recordings={}
        self.timeline=Timeline(lab.root/'workbench.sqlite',lab.experiment_id)
        from .knowledge import CaseBook
        self.cases=CaseBook(lab.root/'regressions.sqlite')
    def session(self,ident):return self.lab.sessions[ident]
    def factory(self,spec):
        backend=spec['backend']
        if backend not in ('mock','paper','method','bots'):raise ValueError('Unknown backend')
        return lambda:getattr(self.lab,backend)(**spec.get('options',{}))
    def catalog(self):
        return {'schema':'enswright.workbench/v1','actions':ACTIONS,'extensions':self.adapters.describe(),
                'limits':['No embedded LLM; external coding agent supplies reasoning, oracles and patches','Runtime acceptance remains version-specific','Profiler UI and automatic instrumentation are available through enswright_profiler; runtime coverage is explicit']}
    def call(self,action,**args):
        with self.timeline.span(action):
            if action in self.adapters.operations:return self.adapters.call(action,**args)
            return self._call(action,args)
    def _call(self,action,a):
        if action=='catalog':return self.catalog()
        if action=='doctor':
            from .diagnostics import doctor
            return doctor(self.lab.java,a.get('plugins',[]))
        if action=='workflow':
            from .scenario import resolve
            variables={};results=[]
            if not 1<=len(a['steps'])<=1000:raise ValueError('Workflow needs 1..1000 steps')
            for step in a['steps']:
                if step['action']=='workflow':raise ValueError('Nested workflows are not supported')
                value=self.call(step['action'],**resolve(step.get('arguments',{}),variables))
                results.append({'action':step['action'],'result':value})
                if step.get('save'):variables[step['save']]=value
                if isinstance(value,dict) and value.get('passed') is False:return {'passed':False,'results':results}
            return {'passed':True,'results':results}
        if action=='session.start':
            session=self.factory(a)()
            return {'session':session.id,'capabilities':session.capabilities()}
        if action=='session.stop':
            session=self.session(a['session']);session.close();return {'closed':True}
        if action=='scenario':
            from .scenario import execute
            return execute(self.session(a['session']),a['scenario'],{key:self.session(ident) for key,ident in a.get('targets',{}).items()})
        if action=='analyze.jar':
            from .bytecode import analyze_jar
            return analyze_jar(a['path'],a.get('package_prefix'),a.get('max_classes',1000))
        if action=='analyze.behavior':
            from .intelligence import behavior_map
            return behavior_map(**a)
        if action=='dependencies':
            from .adapters import dependency_plan
            return dependency_plan(a['jars'],a.get('provided',[]))
        if action=='dependencies.resolve':
            from .adapters import resolve_dependencies
            return resolve_dependencies(a['jars'],a['catalog'])
        if action=='backend.choose':
            from .adapters import choose_backend
            return {'backend':choose_backend(a['requirements'],a['candidates'])}
        if action=='backend.escalate':
            from .adapters import escalate
            from .scenario import execute
            def run(session):
                result=execute(session,a['scenario'])
                if not result['passed']:
                    error=result['steps'][-1]['error']
                    if error['code']=='UNSUPPORTED':raise CapabilityError('UNSUPPORTED',error['message'])
                    raise LabError('SCENARIO_FAILED','Escalation does not hide behavior failures',result)
                return result
            return escalate([(s['backend'],self.factory(s)) for s in a['backends']],run)
        if action=='learn':
            from .intelligence import learn
            return learn(self.session(a.pop('session')),**a)
        if action=='goal.generate':
            from .intelligence import generate_paths
            return generate_paths(a['usage'],player=a.get('player','EnsWrightLearner'),max_paths=a.get('max_paths',100))
        if action=='goal.plan':
            from .intelligence import plan_goal
            return plan_goal(**a)
        if action=='goal.search':
            from .intelligence import search_goal
            return search_goal(self.factory(a['backend']),a['plan'])
        if action=='rules.suggest':
            from .intelligence import suggest_rules
            return suggest_rules(a['discovery'])
        if action=='state':
            from .perception import observe
            return observe(self.session(a.pop('session')),**a)
        if action=='entities':
            from .perception import observe_entities
            return observe_entities(self.session(a.pop('session')),**a)
        if action=='targeted-block':
            from .perception import targeted_block
            return targeted_block(self.session(a.pop('session')),**a)
        if action=='world':
            from .perception import observe_world
            return observe_world(self.session(a.pop('session')),**a)
        if action=='console':
            from .perception import Console
            return Console(self.session(a['session']),self.adapters).execute(a['operation'],**a.get('params',{}))
        if action=='record.start':
            if a.get('movement') or a.get('poll',False):
                from .recording import LiveRecorder
                recorder=LiveRecorder(self.session(a['session']),player=a.get('player'),target=a.get('target','server'),
                                      interval=a.get('interval',.1),max_seconds=a.get('max_seconds',300),movement=a.get('movement',False))
                ident=uuid.uuid4().hex;self.recordings[ident]=recorder;self.lab.fixtures.append(recorder)
                return {'recording':ident,'live':True}
            session=self.session(a['session']);events=session.call('events')
            ident=uuid.uuid4().hex
            self.recordings[ident]={'session':session.id,'after':events.get('latest',max((r.get('seq',0) for r in events.get('events',[])),default=0)), 'target':a.get('target','server'),'player':a.get('player')}
            return {'recording':ident}
        if action=='record.stop':
            from .recording import from_events
            recording=self.recordings.pop(a['recording'])
            if not isinstance(recording,dict):return recording.close()
            events=self.session(recording['session']).call('events',after=recording['after'])
            filtered=[e for e in events.get('events',[]) if e.get('seq',0)>recording['after']]
            result=from_events(filtered,target=recording['target'],player=recording['player'])
            result['truncated']=events.get('truncated',False)
            return result
        if action in ('record.calls','record.events','persona'):
            from .recording import from_calls,from_events,persona
            if action=='record.calls':return from_calls(a['calls'] if 'calls' in a else self.session(a['session']).calls,a.get('name','recorded'))
            if action=='record.events':return from_events(a['events'],target=a.get('target','server'),player=a.get('player'))
            return persona(a['scenario'],a['kind'],repeats=a.get('repeats',2))
        if action=='replay':
            from .recording import replay
            return replay(self.factory(a['backend']),a['scenario'])
        if action=='minimize':
            from .testing import minimize_scenario
            return minimize_scenario(self.factory(a['backend']),a['scenario'],setup=a.get('setup'),failure_code=a.get('failure_code','ASSERTION_FAILED'),budget=a.get('budget',100))
        if action=='metamorphic':
            from .testing import run_metamorphic
            return run_metamorphic(self.factory(a['backend']),a['plan'])
        if action=='differential':
            from .testing import run_differential
            return run_differential(self.factory(a['before']),self.factory(a['after']),a['plan'])
        if action=='roles':
            from .testing import run_roles
            return run_roles(self.factory(a['backend']),a['plan'])
        if action=='actors':
            from .workloads import run_actors
            return run_actors({key:self.session(ident) for key,ident in a['targets'].items()},a['actors'],max_workers=a.get('max_workers',16))
        if action=='lifecycle':
            from .workloads import lifecycle
            return lifecycle(self.session(a['session']),a['plan'])
        if action=='capacity':
            from .workloads import capacity
            from .scenario import execute
            from .testing import observe_plan
            from .model import select
            plan=a['plan']
            def workload(session,level):
                if plan.get('setup'):
                    setup=execute(session,plan['setup'])
                    if not setup['passed']:raise LabError('SETUP_FAILED','Capacity fixture failed',setup)
                for _ in range(level):
                    result=execute(session,plan['scenario'])
                    if not result['passed']:raise LabError('ACTION_FAILED','Capacity workload failed',result)
            def measure(session):
                return {name:select(session.call(p['method'],**p.get('params',{})),p.get('path','')) for name,p in plan['measurements'].items()}
            return capacity(self.factory(a['backend']),plan['levels'],workload,measure,budgets=plan['budgets'])
        if action=='timing.crash':
            from .workloads import timing_sweep
            from .checkpoints import crash_owned
            return timing_sweep(self.factory(a['backend']),a['plan'],fault=crash_owned)
        if action=='checkpoint.create':
            from .checkpoints import checkpoint
            if 'session' in a:a['session']=self.session(a['session'])
            return checkpoint(**a)
        if action=='checkpoint.restore':
            from .checkpoints import restore
            return restore(a['path'],a['destination'])
        if action=='process.crash':
            from .checkpoints import crash_owned
            return crash_owned(self.session(a['session']))
        if action=='process.restart':
            from .checkpoints import restart_paper
            session=restart_paper(self.lab,self.session(a['session']),a.get('timeout',120))
            return {'session':session.id,'capabilities':session.capabilities()}
        if action=='sqlite.inspect':
            from .migrations import inspect_sqlite
            return inspect_sqlite(a['path'],a.get('max_rows',1000))
        if action=='migration':
            from .migrations import migration
            return migration(a['before'],a['after'],rules=a.get('rules',[]))
        if action=='network.start':
            from .network import FaultProxy
            proxy=FaultProxy(**a);ident=uuid.uuid4().hex;self.proxies[ident]=proxy;self.lab.fixtures.append(proxy)
            return {'proxy':ident,'host':'127.0.0.1','port':proxy.port}
        if action=='network.stop':
            proxy=self.proxies.pop(a['proxy']);proxy.close();return proxy.stats
        if action=='heap.analyze':
            from .heap import read_hprof,root_paths
            graph=read_hprof(a['path'],max_bytes=a.get('max_bytes',256*1024*1024),max_objects=a.get('max_objects',1000000))
            return root_paths(graph,class_contains=a.get('class_contains'),objects=a.get('objects',[]),limit=a.get('limit',20))
        if action=='resources.audit':
            from .resources import audit_pack
            return audit_pack(a['path'],references=a.get('references',[]))
        if action=='layout.client':
            from .resources import layout_from_client,audit_layout
            layout=layout_from_client(self.session(a['session']))
            return {'layout':layout,'audit':audit_layout(layout,allowed_overlaps=a.get('allowed_overlaps',[]))}
        if action=='layout.audit':
            from .resources import audit_layout
            return audit_layout(a['layout'],min_contrast=a.get('min_contrast',4.5),allowed_overlaps=a.get('allowed_overlaps',[]))
        if action=='coverage':
            from .knowledge import coverage
            return coverage(a['features'],a['observations'])
        if action=='memory.add':return {'id':self.cases.add(a['title'],a['scenario'],tags=a.get('tags',[]),evidence=a.get('evidence'))}
        if action=='memory.search':return self.cases.search(tags=a.get('tags',[]),text=a.get('text',''),limit=a.get('limit',20))
        if action=='reproduction.create':
            from .knowledge import reproduction_pack
            return reproduction_pack(**a)
        if action=='reproduction.verify':
            from .knowledge import verify_reproduction
            return verify_reproduction(a['path'])
        if action=='reproduction.restore':
            from .knowledge import materialize_reproduction
            return materialize_reproduction(a['path'],a['destination'])
        if action=='reproduction.run':
            from .knowledge import verify_reproduction
            from .recording import replay
            manifest=verify_reproduction(a['path'])['manifest']
            return replay(self.factory(a['backend']),manifest['scenario'])
        if action=='repair':
            from .repair import repair_trials
            return repair_trials(a['plan'],a['output'])
        if action=='isolate':
            from .isolation import run_isolated
            return run_isolated(**a)
        if action=='experiment.manifest':
            from .timeline import experiment_manifest
            manifest=experiment_manifest(self.lab.experiment_id,**a)
            (self.lab.root/'experiment.json').write_text(json.dumps(manifest,indent=2))
            return manifest
        if action=='mark':return self.timeline.emit('experiment.marker',a,evidence='asserted')
        if action=='timeline':return self.timeline.query(**a)
        if action=='collect':
            session=self.session(a['session']);registry=CollectorRegistry(self.timeline)
            for spec in a['collectors']:
                registry.register(spec['name'],lambda p=spec:session.call(p['method'],**p.get('params',{})),unit=spec['unit'],scope=spec['scope'])
            return registry.sample()
        raise CapabilityError('UNSUPPORTED','Unknown workbench action: '+action)


ACTIONS=['catalog','doctor','workflow','session.start','session.stop','scenario','goal.generate','entities','targeted-block','record.start','record.stop','analyze.jar','analyze.behavior','dependencies','dependencies.resolve','backend.choose','backend.escalate','learn','goal.plan','goal.search','rules.suggest',
    'state','world','console','record.calls','record.events','persona','replay','minimize','metamorphic','differential','roles','actors','lifecycle','capacity',
    'timing.crash','checkpoint.create','checkpoint.restore','process.crash','process.restart','sqlite.inspect','migration','network.start','network.stop',
    'heap.analyze','resources.audit','layout.audit','layout.client','coverage','memory.add','memory.search','reproduction.create','reproduction.verify','reproduction.restore','reproduction.run','repair','isolate','timeline','collect','experiment.manifest','mark']
