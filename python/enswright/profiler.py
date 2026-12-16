"""Agent-facing optimization workspace. One API serves SDK, CLI, MCP and local UI."""
import copy
import hashlib
import json
from pathlib import Path
import zipfile
from .errors import CapabilityError
from .profile import from_spark,from_jfr,from_trace,from_jmh,read_profile,write_profile,validate
from .profiler_store import ProfileStore
from . import profiler_analysis as analysis


class Profiler:
    def __init__(self,root,lab=None):self.root=Path(root).resolve();self.store=ProfileStore(self.root);self.lab=lab;self.captures={};self.servers={};self.processes={}
    def get(self,ident):return self.store.get(ident)
    def call(self,action,**args):
        if action.startswith('runtime.'):
            from . import runtimes
            operation=action[8:]
            if operation in ('build.plan','build.run'):
                from .legacy_providers import buildtools_plan,buildtools_run
                if operation=='build.plan':
                    args['family']=runtimes.canonical_family(args['family'])
                    return buildtools_plan(**args)
                return {'server_jar':str(buildtools_run(args['plan'],timeout=args.get('timeout',1800),jvm_args=args.get('jvm_args',())))}
            if operation=='start':
                if self.lab is None:raise CapabilityError('SESSION_REQUIRED','Runtime start needs a Lab')
                return runtimes.start(self.lab,**args)
            functions={'catalog':runtimes.catalog,'versions':runtimes.versions,'resolve':runtimes.resolve,'prepare':runtimes.prepare,'verify':runtimes.verify,'matrix':runtimes.matrix,'coverage':runtimes.coverage}
            if operation not in functions:raise ValueError('Unknown runtime operation')
            return functions[operation](**args)
        if action=='catalog':return {'schema':'enswright.profiler-tools/v1','actions':ACTIONS,'profile_schema':'enswright.profile/v1',
            'limits':['Typed filters and explicit unit-safe metrics; no eval or embedded LLM','Automatic hooks are opt-in and signature-specific; query hooks.status for actual observations']}
        if action=='import':
            kind=args.get('kind','canonical');path=args['path']
            if kind=='spark':p=from_spark(path,unit=args.get('unit','spark-native-weight'),metric=args.get('metric','spark-weight'))
            elif kind=='jfr':p=from_jfr(path,java=args.get('java',self.lab.java if self.lab else 'java'),max_events=args.get('max_events',200000))
            elif kind=='trace':p=from_trace(path)
            elif kind=='jmh':p=from_jmh(path)
            elif kind=='canonical':p=read_profile(path)
            else:raise ValueError('Unknown import kind')
            if args.get('name'):p['name']=args['name']
            if args.get('environment'):p['environment']=args['environment']
            return {'id':self.store.put(p),'name':p['name'],'samples':len(p['samples']),'spans':len(p['spans']),'warnings':p['warnings']}
        if action=='hooks.plan':
            from .hooks import launch_plan
            return launch_plan(**args)
        if action=='hooks.status':
            from .hooks import coverage,read_status
            return coverage(read_status(args['path']))
        if action=='hooks.import':
            from .hooks import attach_status,select_recording
            path,checkpoint=select_recording(args['path'])
            p=attach_status(from_jfr(path,java=args.get('java',self.lab.java if self.lab else 'java')),args['status'])
            if checkpoint:p['warnings'].append('Exit recording unavailable; using explicit pre-shutdown checkpoint, excluding later events')
            p['pre_shutdown_checkpoint']=checkpoint
            return {'profile':self.store.put(p),'coverage':p['hook_coverage']}
        if action=='process.start':
            from .profiler_process import ProcessCapture,NativeCapture,ConsoleCapture
            console_only=args.pop('console_only',False)
            capture_type=ConsoleCapture if console_only else NativeCapture if args.pop('native',False) else ProcessCapture
            process=capture_type(self,**args);self.processes[process.id]=process
            if self.lab:self.lab.fixtures.append(process)
            return process.status()
        if action=='process.status':return self.processes[args['capture']].status()
        if action=='process.send':return self.processes[args['capture']].send(args['text'])
        if action=='process.stop':return self.processes[args['capture']].close()
        if action=='process.collect':return self.processes[args['capture']].collect()
        if action=='compatibility':
            from .linkage import check_linkage
            return check_linkage(**args)
        if action=='list':return self.store.list(args.get('limit',100))
        if action=='get':return self.get(args['profile'])
        if action=='query':
            views={'hotspots':analysis.hotspots,'tree':analysis.call_tree,'timings':analysis.timings,'owners':analysis.owner_cost,'hypotheses':analysis.hypotheses}
            if args.get('view','hotspots') not in views:raise ValueError('Unknown query view')
            return views[args.get('view','hotspots')](self.get(args['profile']),**args.get('filters',{}))
        if action=='compare':return analysis.compare_profiles(self.get(args['before']),self.get(args['after']),**args.get('filters',{}))
        if action=='ownership.discover':
            p=analysis.jar_ownership(self.get(args['profile']),args['plugins']);self.store.put(p)
            return {'profile':p['id'],'mapped_frames':sum(bool(f.get('owner')) for f in p['frames'].values()),'plugin_sources':p['plugin_sources']}
        if action=='capture.presets':
            return {'light':{'interval_seconds':1,'duration_seconds':60,'max_samples':1000},
                    'incident':{'interval_seconds':.5,'duration_seconds':60,'thread_dump':True,'jfr_seconds':15,'cooldown_seconds':30,
                        'triggers':[{'probe':'heap.used','op':'gt','threshold':512*1024*1024}]},
                    'limits':['Incident threshold is an example budget, not an automatic recommendation for every server','JFR uses the existing runtime profile configuration; detailed method instrumentation remains opt-in']}
        if action=='attribute':
            p=analysis.attribute(self.get(args['profile']),args['mappings']);self.store.put(p);return {'profile':p['id'],'mapped_frames':sum(bool(f.get('owner')) for f in p['frames'].values())}
        if action=='benchmarks.compare':
            from .performance import compare_jmh
            import tempfile
            before,after=self.get(args['before']),self.get(args['after'])
            if not before.get('benchmarks') or not after.get('benchmarks'):raise ValueError('Both profiles must contain JMH benchmark rows')
            with tempfile.TemporaryDirectory() as tmp:
                a,b=Path(tmp)/'a.json',Path(tmp)/'b.json';a.write_text(json.dumps(before['benchmarks']));b.write_text(json.dumps(after['benchmarks']))
                report=compare_jmh(a,b,args.get('max_regression',.05))
            return report
        if action=='threads':return analysis.thread_dump(args['text'])
        if action=='summary':
            p=self.get(args['profile']);return {'profile':p['id'],'timings':analysis.timings(p),
                'cache':analysis.cache_analysis(p),'traffic':analysis.traffic_analysis(p),'regions':analysis.region_analysis(p),
                'specialized':{key:analysis.event_summary(p,prefix) for key,prefix in [('database','enswright.database'),('client','enswright.client'),('gc','jdk.GC')]}}
        if action=='source.link':
            p=self.get(args['profile']);root=Path(args['root']).resolve();links={};cache={}
            if not root.is_dir():raise ValueError('Source root must be a directory')
            # Exact class/package candidate locations plus a bounded explicit source scan.
            import os
            candidates={};count=0
            for base,dirs,files in os.walk(root):
                dirs[:]=[d for d in dirs if d not in ('.git','build','node_modules','.gradle')]
                for name in files:
                    if not name.endswith(('.java','.kt')):continue
                    path=Path(base)/name
                    if path.is_symlink() or not path.resolve().is_relative_to(root):continue
                    count+=1
                    if count>10000:raise ValueError('Source file budget exceeded')
                    candidates.setdefault(path.stem,[]).append(path)
            for key,f in p['frames'].items():
                cls=f['class'].split('$')[0].rsplit('.',1)[-1];possible=candidates.get(cls,[])
                if len(possible)!=1:continue
                path=possible[0]
                if path not in cache:
                    if path.stat().st_size>2*1024*1024:continue
                    cache[path]=path.read_text(encoding='utf-8',errors='replace').splitlines()
                line=f.get('line');line=line if isinstance(line,int) and line>0 else 1
                start=max(1,line-8);end=min(len(cache[path]),line+8)
                links[key]={'path':str(path.relative_to(root)),'line':line,'start_line':start,'snippet':'\n'.join(cache[path][start-1:end]),'basis':'unique class-name candidate; verify generated/relocated sources'}
                if len(links)>=5000:break
            p['source_links']=links;self.store.put(p);return {'profile':p['id'],'linked':len(links),'scanned_source_files':count}
        if action=='annotate':return {'id':self.store.annotate(args['profile'],args['note'])}
        if action=='notes':return self.store.notes(args['profile'])
        if action=='export':
            p=self.get(args['profile'])
            if args.get('kind','html')=='json':return {'path':write_profile(p,args['path'])}
            from .profiler_ui import export_view
            return {'path':export_view(p,args['path'],self.store.notes(p['id']))}
        if action=='evidence':
            from .profiler_experiments import evidence_report
            return evidence_report(self.get(args['profile']),filters=args.get('filters'),budgets=args.get('budgets'),measurements=args.get('measurements'))
        if action=='bundle':
            from .profiler_ui import render_view
            from .profiler_experiments import evidence_report
            from .timeline import scrub
            p=self.get(args['profile']);target=Path(args['path']).resolve()
            if target.exists():raise ValueError('Bundle destination must be new')
            bodies={'profile.json':json.dumps(scrub(p),ensure_ascii=False), 'evidence.json':json.dumps(evidence_report(p,filters=args.get('filters')),ensure_ascii=False),
                    'viewer.html':render_view(p,self.store.notes(p['id']))}
            if sum(len(v.encode()) for v in bodies.values())>128*1024*1024:raise ValueError('Evidence bundle exceeds 128MiB')
            manifest={'schema':'enswright.profiler-bundle/v1','profile':p['id'],'files':{name:hashlib.sha256(body.encode()).hexdigest() for name,body in bodies.items()}}
            with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED) as archive:
                for name,body in bodies.items():archive.writestr(name,body)
                archive.writestr('manifest.json',json.dumps(manifest))
            return {'path':str(target),'manifest':manifest}
        if action=='trials.compare':return analysis.compare_trials(args['before'],args['after'],**args.get('options',{}))
        if action=='tune':
            from .profiler_experiments import parameter_sweep
            return parameter_sweep(args['plan'],args['output'])
        if action=='heap.compare':
            from .heap import read_hprof
            return analysis.heap_growth(read_hprof(args['before']),read_hprof(args['after']),class_contains=args.get('class_contains'))
        if action=='clock.calibrate':
            from .profiler_live import calibrate_clock
            return calibrate_clock(self._session(args['session']))
        if action=='journal.import':
            from .profiler_live import import_journal
            p=import_journal(self.get(args['profile']),args['journal'],args['calibration']);self.store.put(p);return {'profile':p['id']}
        if action=='live.start':
            from .profiler_live import LiveCapture
            capture=LiveCapture(self._session(args['session']),self.store,args['plan']);self.captures[capture.id]=capture
            if self.lab:self.lab.fixtures.append(capture)
            return capture.status()
        if action=='live.status':return self.captures[args['capture']].status()
        if action=='live.stop':return self.captures[args['capture']].close()
        if action=='server.start':
            from .profiler_ui import WorkspaceServer
            server=WorkspaceServer(self,args.get('port',0));self.servers[str(server.port)]=server
            if self.lab:self.lab.fixtures.append(server)
            return {'server':str(server.port),'url':server.url,'lifetime':'until Profiler/Lab/MCP shutdown'}
        if action=='server.stop':self.servers.pop(args['server']).close();return {'closed':True}
        raise CapabilityError('UNSUPPORTED','Unknown profiler action: '+action)
    def _session(self,ident):
        if self.lab is None:raise CapabilityError('SESSION_REQUIRED','Live capture needs a Lab session')
        return self.lab.sessions[ident]
    def close(self):
        for process in self.processes.values():process.close()
        for capture in self.captures.values():capture.close()
        for server in self.servers.values():server.close()
        self.servers.clear()


ACTIONS=['runtime.coverage','runtime.build.plan','runtime.build.run','runtime.catalog','runtime.versions','runtime.resolve','runtime.prepare','runtime.verify','runtime.start','runtime.matrix','hooks.plan','hooks.status','hooks.import','process.start','process.status','process.send','process.stop','process.collect','compatibility','catalog','import','list','get','query','compare','ownership.discover','capture.presets','attribute','threads','summary','source.link','annotate','notes','export','evidence','bundle',
         'trials.compare','benchmarks.compare','tune','heap.compare','clock.calibrate','journal.import','live.start','live.status','live.stop','server.start','server.stop']
