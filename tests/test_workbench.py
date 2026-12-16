import contextlib
import copy
import json
from pathlib import Path
import socket
import sqlite3
import struct
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from enswright import Lab
from enswright.errors import LabError,CapabilityError
from enswright.timeline import Timeline,CollectorRegistry
from enswright.adapters import AdapterRegistry,Operation,choose_backend,escalate,dependency_plan
from enswright.bytecode import analyze_jar,read_class,instructions
from enswright.intelligence import behavior_map,plan_goal,search_goal,suggest_rules
from enswright.recording import from_calls,from_events,persona,Recorder,replay
from enswright.testing import minimize,minimize_scenario,run_differential,run_metamorphic,run_roles,json_diff
from enswright.workloads import run_actors,lifecycle,capacity,causal_experiments
from enswright.checkpoints import checkpoint,restore,sqlite_backup
from enswright.network import FaultProxy
from enswright.resources import audit_pack,audit_layout,contrast
from enswright.knowledge import CaseBook,coverage,reproduction_pack,verify_reproduction
from enswright.heap import read_hprof,root_paths
from enswright.isolation import container_command,run_isolated
from enswright.migrations import inspect_sqlite,migration

ROOT=Path(__file__).resolve().parents[1]

class Fixture:
    def __init__(self,multiplier=1):self.value=0;self.multiplier=multiplier;self.scenario='fixture';self.closed=False;self.op=False;self.permissions={}
    def __enter__(self):return self
    def __exit__(self,*_):self.closed=True
    def capabilities(self):return {'operations':['scenario.begin','add','probe','discover','player.create','player.command','inventory.snapshot']}
    def call(self,method,**params):
        if method=='scenario.begin':return True
        if method=='add':self.value+=params.get('amount',1)*self.multiplier;return self.value
        if method=='probe':return {'value':self.value,'unstable':id(self)}
        if method=='player.op':self.op=params['value'];return True
        if method=='player.permission':self.permissions[params['permission']]=params['value'];return True
        if method=='attempt':
            if self.op or self.permissions.get('shop.buy'):self.value+=1
            return True
        if method=='discover':return {'commands':[{'name':'shop'},{'name':'help'}],'plugins':[{'name':'fixture'}], 'tasks':[],'listeners':[]}
        if method in ('player.create','player.command'):return True
        if method=='inventory.snapshot':return {'title':'Shop','items':[{'slot':13,'material':'DIAMOND','amount':1}]}
        raise CapabilityError('UNSUPPORTED',method)


def scenario(*steps):return {'schema':'enswright.scenario/v1','steps':list(steps)}

class TimelineTests(unittest.TestCase):
    def test_spans_parent_units_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline=Timeline(Path(tmp)/'events.sqlite','experiment')
            with timeline.span('purchase') as parent:timeline.emit('action',{'password':'hidden','nested':{'token':'secret'},'value':3})
            rows=timeline.query();self.assertEqual(rows[1]['parent'],parent);self.assertEqual(rows[1]['payload']['data']['password'],'[redacted]')
            self.assertEqual(rows[-1]['payload']['data']['ok'],True)
            collector=CollectorRegistry(timeline);collector.register('heap',lambda:123,unit='bytes',scope='JVM')
            sample=collector.sample()[0];self.assertEqual(sample['payload']['data']['unit'],'bytes')
            with self.assertRaises(ValueError):collector.register('heap',lambda:0,unit='bytes',scope='JVM')
            target=Path(tmp)/'events.jsonl';timeline.export(target);self.assertEqual(len(target.read_text().splitlines()),4)
    def test_checksum_tampering_and_budget_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline=Timeline(Path(tmp)/'events.sqlite',max_events=1);timeline.emit('a',{'x':1})
            with self.assertRaises(ValueError):timeline.emit('b',{})
            with contextlib.closing(sqlite3.connect(timeline.path)) as db:
                with db:db.execute("UPDATE events SET payload='{}'")
            with self.assertRaises(ValueError):timeline.query()
    def test_concurrent_events_get_unique_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline=Timeline(Path(tmp)/'events.sqlite')
            with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda n:timeline.emit('x',{'n':n}),range(20)))
            self.assertEqual([r['seq'] for r in timeline.query()],list(range(1,21)))

class AdapterTests(unittest.TestCase):
    def test_extension_contract_and_selection(self):
        registry=AdapterRegistry();registry.register(Operation('sum',lambda a,b:a+b,'sum',('a','b')))
        self.assertEqual(registry.call('sum',a=2,b=3),5)
        with self.assertRaises(ValueError):registry.call('sum',a=1)
        with self.assertRaises(CapabilityError):registry.call('missing')
        self.assertEqual(choose_backend(['world'],[{'name':'mock','capabilities':{'operations':['add']},'cost':0},{'name':'paper','capabilities':{'operations':['world']},'cost':10}]),'paper')
    def test_escalation_only_on_unsupported(self):
        instances=[]
        def factory():f=Fixture();instances.append(f);return f
        count=[0]
        def run(s):
            count[0]+=1
            if count[0]==1:raise CapabilityError('UNSUPPORTED','world')
            return s.call('probe')
        report=escalate([('mock',factory),('paper',factory)],run)
        self.assertEqual(report['backend'],'paper');self.assertTrue(all(s.closed for s in instances))
        def broken(s):raise LabError('PLUGIN_ERROR','bug')
        with self.assertRaises(LabError):escalate([('mock',factory),('paper',factory)],broken)
    def test_dependency_missing_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths=[]
            for name,depend in [('Shop','depend: [Vault]\n'),('Vault','')]:
                path=Path(tmp)/(name+'.jar')
                with zipfile.ZipFile(path,'w') as z:z.writestr('plugin.yml',f'name: {name}\nmain: dev.{name}\n'+depend)
                paths.append(path)
            self.assertEqual(dependency_plan(paths)['load_order'],['Vault','Shop'])
            self.assertEqual(dependency_plan(paths[:1])['missing'],['Vault'])

class AnalysisTests(unittest.TestCase):
    def test_real_kotlin_jar_bytecode(self):
        report=analyze_jar(ROOT/'dist/EnsWright-Fixture.jar','dev.ensisdev.')
        self.assertFalse(report['errors']);self.assertEqual(len(report['classes']),1)
        calls=[c for cls in report['classes'] for m in cls['methods'] for c in m['calls']]
        self.assertTrue(any(c.get('name')=='sendMessage' for c in calls))
        mapping=behavior_map(jar=ROOT/'dist/EnsWright-Fixture.jar',package_prefix='dev.ensisdev.')
        self.assertTrue(mapping['edges']);self.assertTrue(any(n['lines'] for n in mapping['nodes']))
    def test_invalid_class_and_truncated_instructions(self):
        with self.assertRaises(ValueError):read_class(b'bad')
        with self.assertRaises(ValueError):list(instructions(bytes([185,0])))
        self.assertEqual(list(instructions(bytes([16,1,177])))[-1][0],2)
    def test_goal_search_and_plan(self):
        plan={'schema':'enswright.goal/v1','goal':'bounded counter','seed':2,'paths':[[{'method':'add','params':{'amount':i}}] for i in range(4)],
              'probe':{'method':'probe'},'rules':[{'path':'value','op':'lte','value':1}]}
        result=search_goal(Fixture,plan);self.assertFalse(result['passed'])
        self.assertEqual(plan_goal(Fixture().call('discover'),'dupe')['goal'],'dupe')
        self.assertTrue(all(r['confidence']=='hypothesis' for r in suggest_rules({})['suggestions']))

class RecordingTests(unittest.TestCase):
    def test_record_events_and_replay(self):
        events=[{'type':'player.command','data':{'player':'A','command':'/shop'}},{'type':'inventory.click','data':{'player':'A','slot':13,'click':'SHIFT_RIGHT'}},
                {'type':'inventory.click','data':{'player':'A','slot':2,'click':'LEFT','cancelled':True}}]
        recorded=from_events(events,player='A')['scenario'];self.assertEqual(len(recorded['steps']),2)
        self.assertEqual(recorded['steps'][1]['params']['action'],'QUICK_MOVE')
        source=scenario({'method':'add','params':{'amount':2}})
        self.assertTrue(replay(Fixture,source)['passed'])
        self.assertEqual(len(from_calls([{'method':'object.invoke','ok':True}])['skipped']),1)
    def test_personas_are_copy_safe(self):
        original=scenario({'method':'inventory.click','params':{'slot':13}})
        self.assertIn('repeat',persona(original,'double-click')['steps'][0]);self.assertNotIn('repeat',original['steps'][0])
        self.assertEqual(persona(original,'shift-click')['steps'][0]['params']['action'],'QUICK_MOVE')

class ResearchTests(unittest.TestCase):
    def test_minimizer_and_infrastructure_errors(self):
        result=minimize(list(range(20)),lambda steps:7 in steps,budget=100)
        self.assertEqual(result['steps'],[7])
        with self.assertRaises(CapabilityError):minimize([1,2],lambda _:(_ for _ in ()).throw(CapabilityError('UNSUPPORTED','x')))
    def test_differential_and_metamorphic(self):
        plan={'scenario':scenario({'method':'add'}),'probes':{'counter':{'method':'probe'}},'ignore':['counter.unstable']}
        self.assertTrue(run_differential(Fixture,Fixture,plan)['passed'])
        self.assertFalse(run_differential(Fixture,lambda:Fixture(2),plan)['passed'])
        relation={'base':scenario({'method':'add','params':{'amount':2}}),'transformed':scenario({'method':'add'},{'method':'add'}),'probes':plan['probes'],'ignore':plan['ignore']}
        self.assertTrue(run_metamorphic(Fixture,relation)['passed'])
    def test_role_boundaries(self):
        plan={'player':'A','roles':[{'name':'user','expect_unchanged':True},{'name':'buyer','permissions':{'shop.buy':True},'expect_unchanged':False}],
              'scenario':scenario({'method':'attempt'}),'probes':{'counter':{'method':'probe'}},'ignore':['counter.unstable']}
        self.assertTrue(run_roles(Fixture,plan)['passed'])
    def test_actor_coordination_and_capacity(self):
        a,b=Fixture(),Fixture()
        result=run_actors({'a':a,'b':b},[{'name':'a','target':'a','scenario':scenario({'method':'add'})},{'name':'b','target':'b','scenario':scenario({'method':'add'})}])
        self.assertTrue(result['passed']);self.assertEqual(a.value,b.value)
        report=capacity(Fixture,[1,2,4],lambda s,n:s.call('add',amount=n),lambda s:{'value':s.value},budgets={'value':3})
        self.assertEqual(report['first_budget_failure'],4);self.assertEqual(report['highest_observed_passing_level'],2)
    def test_lifecycle_and_causal_interventions(self):
        result=lifecycle(Fixture(),{'plugin':'fixture','scenario':scenario({'method':'add'})});self.assertTrue(result['passed'])
        report=causal_experiments({'control':1,'candidate':2},lambda name,c:{'value':c},control='control')
        self.assertEqual(report['differences']['candidate'][0]['path'],'value')

class CheckpointTests(unittest.TestCase):
    def test_restore_and_checksum_reject(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir();(source/'config.json').write_text('{"v":1}')
            checkpoint(source,root/'cp',offline=True);restore(root/'cp',root/'restored')
            self.assertEqual((root/'restored/config.json').read_text(),'{"v":1}')
            (root/'cp/config.json').write_text('corrupt')
            with self.assertRaises(ValueError):restore(root/'cp',root/'bad')
            self.assertFalse((root/'bad').exists())
    def test_online_sqlite_backup_with_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=sqlite3.connect(root/'source.sqlite');db.execute('PRAGMA journal_mode=WAL');db.execute('CREATE TABLE money(value INTEGER)');db.execute('INSERT INTO money VALUES(42)');db.commit()
            sqlite_backup(root/'source.sqlite',root/'copy.sqlite');db.close()
            report=inspect_sqlite(root/'copy.sqlite');self.assertEqual(report['tables']['money']['rows'],[(42,)])
            self.assertTrue(migration({},report,rules=[{'path':'tables.money.count','op':'equals','value':1}])['passed'])
    def test_requires_offline_and_rejects_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir()
            with self.assertRaises(LabError):checkpoint(source,root/'cp')
            (source/'escape').symlink_to(root)
            with self.assertRaises(ValueError):checkpoint(source,root/'cp',offline=True)
            self.assertFalse((root/'cp').exists())

class ProxyTests(unittest.TestCase):
    def echo(self):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(3)
        def run():
            try:
                connection,_=listener.accept()
                with connection:
                    while data:=connection.recv(4096):connection.sendall(data)
            except OSError:pass
            finally:listener.close()
        thread=threading.Thread(target=run,daemon=True);thread.start();return listener.getsockname()[1],thread
    def test_loopback_echo_and_disconnect_fault(self):
        port,thread=self.echo()
        with FaultProxy(port,delay_ms=1) as proxy:
            with socket.create_connection(('127.0.0.1',proxy.port),timeout=3) as client:
                client.sendall(b'hello');self.assertEqual(client.recv(20),b'hello')
            self.assertEqual(proxy.stats['upstream_bytes'],5)
        thread.join(3)
        port,thread=self.echo()
        with FaultProxy(port,disconnect_after_bytes=3) as proxy:
            with socket.create_connection(('127.0.0.1',proxy.port),timeout=3) as client:
                client.sendall(b'abcdef')
                try:client.recv(20)
                except ConnectionResetError:pass
            self.assertLessEqual(proxy.stats['upstream_bytes'],3)
        thread.join(3)

class ResourceTests(unittest.TestCase):
    def test_pack_dependency_graph_and_missing_texture(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'pack.zip'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('pack.mcmeta','{"pack":{"pack_format":46,"description":"fixture"}}')
                z.writestr('assets/ens/models/item/shop.json',json.dumps({'parent':'minecraft:item/generated','textures':{'layer0':'ens:item/missing'}}))
                z.writestr('assets/ens/font/default.json',json.dumps({'providers':[{'type':'bitmap','file':'ens:font/glyph.png'}]}))
            report=audit_pack(path);self.assertFalse(report['passed']);self.assertEqual(len(report['issues']),2);self.assertEqual(len(report['external']),1)
    def test_layout_overflow_contrast_overlap(self):
        layout={'width':100,'height':100,'elements':[{'id':'a','x':0,'y':0,'width':30,'height':20,'text_width':40,'foreground':[100,100,100],'background':[110,110,110]},
                {'id':'b','x':20,'y':10,'width':30,'height':20}]}
        report=audit_layout(layout);self.assertEqual({i['kind'] for i in report['issues']},{'text-overflow','low-contrast','overlap'})
        self.assertAlmostEqual(contrast([0,0,0],[255,255,255]),21)

class EvidenceTests(unittest.TestCase):
    def test_casebook_dedup_tags_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            book=CaseBook(Path(tmp)/'cases.sqlite');s=scenario({'method':'add'})
            first=book.add('bug',s,tags=['menu']);self.assertEqual(first,book.add('duplicate',s,tags=['menu']))
            self.assertEqual(len(book.search(tags=['menu'])),1);self.assertEqual(book.search(tags=['other']),[])
        report=coverage([{'id':'buy','observations':['inventory.click']},{'id':'quit','observations':['player.quit']},{'id':'unknown'}],[{'type':'inventory.click'}])
        self.assertEqual(report['ratio'],.5);self.assertEqual(report['features'][-1]['status'],'unmapped')
    def test_reproduction_artifact_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);artifact=root/'config.json';artifact.write_text('{"a":1}');target=root/'repro.zip'
            reproduction_pack(target,scenario=scenario({'method':'add'}),files=[artifact],metadata={'password':'secret'})
            report=verify_reproduction(target);self.assertTrue(report['passed']);self.assertEqual(report['manifest']['metadata']['password'],'[redacted]')
            with zipfile.ZipFile(target,'a') as z:z.writestr('artifacts/000-config.json','changed')
            with self.assertRaises(ValueError):verify_reproduction(target)
    def test_isolation_requires_engine_and_limits(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            argv=container_command('fixture:latest',['java','-version'],tmp)
            self.assertIn('--cap-drop=ALL',argv);self.assertEqual(argv[argv.index('--network')+1],'none')
            with patch('enswright.isolation.shutil.which',return_value=None):
                with self.assertRaises(CapabilityError):run_isolated('fixture',['java'],tmp,Path(tmp)/'log')

class WorkbenchTests(unittest.TestCase):
    def test_dispatch_extensions_memory_and_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab=Lab(tmp)
            try:
                work=lab.workbench
                self.assertGreaterEqual(len(work.call('catalog')['actions']),40)
                work.adapters.register(Operation('custom.sum',lambda a,b:a+b,'custom',('a','b')))
                self.assertEqual(work.call('custom.sum',a=2,b=4),6)
                case=work.call('memory.add',title='regression',scenario=scenario({'method':'add'}))
                self.assertEqual(work.call('memory.search')[0]['id'],case['id'])
                self.assertTrue(work.call('timeline',kind='span.end'))
                with self.assertRaises(CapabilityError):work.call('unknown')
            finally:lab.close()


class CompletionTests(unittest.TestCase):
    def test_repair_fixes_known_bug_and_rejects_overfit(self):
        import sys
        from enswright.repair import repair_trials
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir()
            (source/'calc.py').write_text('def double(x):\n    return x * 3\n')
            (source/'reproduce.py').write_text('from calc import double\nassert double(3)==6\n')
            (source/'adversarial.py').write_text('from calc import double\nfor x in [-5,0,1,2,7,100]:assert double(x)==x*2\n')
            report=repair_trials({'project':str(source),'test':[[sys.executable,'reproduce.py']],'adversarial_tests':[[sys.executable,'adversarial.py']],
                'candidates':[{'name':'correct','edits':[{'path':'calc.py','before':'x * 3','after':'x * 2'}]},
                              {'name':'overfit','edits':[{'path':'calc.py','before':'x * 3','after':'6'}]}]},root/'repairs')
            self.assertTrue(report['baseline_reproduced']);self.assertEqual(report['accepted'],['correct']);self.assertTrue(report['source_unchanged'])
            self.assertTrue(Path(report['variants'][1]['patch']).read_text().startswith('--- a/calc.py'))
    def test_goal_generation_from_observed_menu(self):
        from enswright.intelligence import learn,generate_paths
        usage=learn(Fixture(),commands=['shop']);paths=generate_paths(usage)
        self.assertEqual(len(paths['paths']),4)
        self.assertEqual(len(paths['paths'][1]),4)
    def test_minimize_real_scenario_assertion(self):
        source=scenario({'method':'add'},{'method':'add','params':{'amount':8}},{'method':'probe','save':'probe'}, {'assert':{'actual':'$probe.value','equals':0}})
        result=minimize_scenario(Fixture,source,budget=30)
        self.assertLess(len(result['scenario']['steps']),len(source['steps']))
    def test_workflow_and_telemetry_integrate_with_session(self):
        from enswright.lab import Session
        class Transport:
            def request(self,operation,params):return {'value':3}
        with tempfile.TemporaryDirectory() as tmp:
            lab=Lab(Path(tmp)/'lab')
            try:
                session=Session(Path(tmp)/'session','fixture',Transport(),experiment_id=lab.experiment_id);lab.sessions[session.id]=session
                self.assertEqual(session.call('probe')['value'],3)
                events=session.timeline.query(kind='operation');self.assertEqual(events[0]['experiment'],lab.experiment_id)
                result=lab.workbench.call('workflow',steps=[{'action':'memory.add','arguments':{'title':'bug','scenario':scenario({'method':'add'})},'save':'case'},
                    {'action':'memory.search','arguments':{'text':'bug'}}])
                self.assertTrue(result['passed']);self.assertEqual(len(result['results']),2)
            finally:lab.close()
    def test_hprof_graph_excludes_weak_referent(self):
        graph={'nodes':{'1':{'class':'Root','edges':[{'to':'2','field':'referent','weak':True}]},'2':{'class':'Player','edges':[]}},'roots':{'1':'root'}}
        self.assertFalse(root_paths(graph,objects=['2'])['paths'][0]['reachable'])
        self.assertTrue(root_paths(graph,objects=['2'],include_weak=True)['paths'][0]['reachable'])
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.hprof';p.write_bytes(b'JAVA PROFILE 1.0.2\0'+struct.pack('>IQ',4,0)+b'\x1c'+struct.pack('>II',0,1)+b'\x99')
            with self.assertRaises(ValueError):read_hprof(p)
    def test_proxy_preserves_normal_half_close(self):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1]
        def server():
            connection,_=listener.accept()
            with connection:
                content=b''
                while chunk:=connection.recv(100):content+=chunk
                connection.sendall(content.upper())
            listener.close()
        thread=threading.Thread(target=server,daemon=True);thread.start()
        with FaultProxy(port) as proxy:
            with socket.create_connection(('127.0.0.1',proxy.port),timeout=3) as client:
                client.sendall(b'hello');client.shutdown(socket.SHUT_WR);self.assertEqual(client.recv(100),b'HELLO')
        thread.join(3)




class PerceptionAndContractsTests(unittest.TestCase):
    def test_world_query_releases_handles_and_enforces_bounds(self):
        from enswright.perception import observe_world
        released=[]
        class Block:
            def __init__(self,x):self.x=x
            def invoke(self,method,*args):return {'name':'AIR' if self.x==0 else 'STONE'}
            def release(self):released.append('block')
        class World:
            def invoke(self,method,types,args):return Block(args[0])
            def release(self):released.append('world')
        class Session:
            def object(self,*args):return World()
        report=observe_world(Session(),'world',[0,0,0],[1,0,0])
        self.assertEqual(report['blocks'],[{'x':1,'y':0,'z':0,'material':'STONE'}])
        self.assertEqual(released,['block','block','world'])
        with self.assertRaises(ValueError):observe_world(Session(),'world',[0,0,0],[100,100,100])
    def test_record_start_stop_excludes_old_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab=Lab(tmp)
            class Events:
                def __init__(self):self.rows=[{'seq':1,'type':'player.command','data':{'player':'A','command':'old'}}]
                def call(self,*args,**params):return {'events':self.rows,'latest':self.rows[-1]['seq'],'truncated':False}
                def close(self):pass
                id='events'
            session=Events();lab.sessions[session.id]=session
            try:
                ident=lab.workbench.call('record.start',session='events',player='A')['recording']
                session.rows.append({'seq':2,'type':'player.command','data':{'player':'A','command':'new'}})
                report=lab.workbench.call('record.stop',recording=ident)
                self.assertEqual([s['params']['command'] for s in report['scenario']['steps']],['new'])
            finally:lab.close()
    def test_dependency_catalog_identity_is_verified(self):
        from enswright.adapters import resolve_dependencies
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,descriptor in [('Shop','name: Shop\ndepend: [Vault]\n'),('Vault','name: Vault\n'),('Wrong','name: Other\n')]:
                with zipfile.ZipFile(root/(name+'.jar'),'w') as z:z.writestr('plugin.yml',descriptor)
            self.assertTrue(resolve_dependencies([root/'Shop.jar'],{'Vault':root/'Vault.jar'})['ready'])
            with self.assertRaises(ValueError):resolve_dependencies([root/'Shop.jar'],{'Vault':root/'Wrong.jar'})
    def test_reproduction_restore_into_clean_directory(self):
        from enswright.knowledge import materialize_reproduction
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);artifact=root/'data.json';artifact.write_text('{}')
            reproduction_pack(root/'repro.zip',scenario=scenario({'method':'add'}),files=[artifact])
            report=materialize_reproduction(root/'repro.zip',root/'restored')
            self.assertEqual((root/'restored/artifacts/000-data.json').read_text(),'{}')
            self.assertEqual(report['scenario']['steps'][0]['method'],'add')
    def test_crash_owned_stops_a_real_process_group(self):
        import sys
        from enswright.lab import OwnedProcess
        from enswright.checkpoints import crash_owned
        with tempfile.TemporaryDirectory() as tmp:
            owner=OwnedProcess([sys.executable,'-c','import time;time.sleep(60)'],tmp)
            class Session:pass
            session=Session();session.owned=owner;session.directory=Path(tmp);session.closed=False
            report=crash_owned(session)
            self.assertTrue(report['crashed']);self.assertTrue(session.closed);self.assertIsNotNone(owner.process.poll())
    def test_experiment_manifest_preserves_units_and_excludes_credentials(self):
        from enswright.timeline import experiment_manifest
        manifest=experiment_manifest('experiment',seed=42,metadata={'token':'hidden'})
        self.assertEqual(manifest['metadata']['token'],'[redacted]')
        self.assertIn('includes transport',manifest['measurement_contract']['controller_elapsed_ns'])




class RestorePathTests(unittest.TestCase):
    def test_absolute_manifest_path_cannot_redirect_restore(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);cp=root/'cp';cp.mkdir();data=cp/'data.txt';data.write_text('keep')
            (cp/'checkpoint.json').write_text(json.dumps({'schema':'enswright.checkpoint/v1','files':{str(data):{'sha256':hashlib.sha256(b'keep').hexdigest(),'bytes':4}}}))
            with self.assertRaises(ValueError):restore(cp,root/'restored')
            self.assertEqual(data.read_text(),'keep');self.assertFalse((root/'restored').exists())



class LiveCaptureTests(unittest.TestCase):
    def test_position_capture_is_bounded_and_replayable_as_teleports(self):
        from enswright.recording import LiveRecorder
        class Session:
            def __init__(self):self.x=0
            def call(self,method,**params):
                if method=='events':return {'events':[],'latest':0,'truncated':False}
                if method=='player.state':self.x+=1;return {'world':'world','x':self.x,'y':64,'z':0}
                raise CapabilityError('UNSUPPORTED',method)
        recorder=LiveRecorder(Session(),player='A',movement=True,interval=.01,max_samples=3)
        recorder.thread.join(timeout=1)
        report=recorder.close();teleports=[s for s in report['scenario']['steps'] if s.get('method')=='player.teleport']
        self.assertIsNone(report['error']);self.assertTrue(report['bounded']);self.assertEqual([s['params']['x'] for s in teleports],[1,2,3])
    def test_client_layout_uses_only_visible_widgets(self):
        from enswright.resources import layout_from_client
        class Client:
            def call(self,*args):return {'width':100,'height':100,'widgets':[{'text':'ok','x':1,'y':2,'width':20,'height':10},
                {'text':'hidden','x':200,'y':200,'width':20,'height':10,'visible':False}]}
        layout=layout_from_client(Client());self.assertEqual(len(layout['elements']),1);self.assertTrue(audit_layout(layout)['passed'])
    def test_recorded_sleep_is_valid_and_bounded(self):
        from enswright.scenario import execute
        self.assertTrue(execute(Fixture(),scenario({'sleep':0}))['passed'])
        self.assertFalse(execute(Fixture(),scenario({'sleep':100}))['passed'])

if __name__=='__main__':unittest.main()
