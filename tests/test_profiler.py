import copy
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from enswright.profile import new_profile,frame,validate,from_spark,from_jfr_json,from_trace,write_profile
from enswright.profiler import Profiler
from enswright.profiler_analysis import hotspots,call_tree,timings,distribution,attribute,owner_cost,compare_profiles,thread_dump,cache_analysis,traffic_analysis,region_analysis,compare_trials
from enswright.profiler_live import Probe,LiveCapture,import_journal
from enswright.profiler_store import ProfileStore
from enswright.profiler_ui import export_view,WorkspaceServer
from enswright.profiler_experiments import repeated_trials,evidence_report,parameter_sweep
from enswright import Lab,LabError
ROOT=Path(__file__).resolve().parents[1]


def fixture():
    p=new_profile('fixture');a=frame(p,'dev.Menu','open','()V',12);b=frame(p,'dev.DB','find','()V',20)
    p['samples']=[{'ts_ms':1000,'thread':'server','metric':'execution-samples','unit':'samples','weight':4,'stack':[a]},
                  {'ts_ms':1010,'thread':'server','metric':'execution-samples','unit':'samples','weight':6,'stack':[a,b]}]
    p['spans']=[{'start_ms':1000,'duration_ms':5,'thread':'server','kind':'enswright.database.query','stack':[a,b],'attrs':{'operation':'find','owner':'fixture'}}]
    return p,a,b

class ProfileTests(unittest.TestCase):
    def test_hotspots_and_tree_preserve_exclusive_weights(self):
        p,a,b=fixture();r=hotspots(p);self.assertEqual(r['total'],10)
        rows={h['frame']:h for h in r['hotspots']};self.assertEqual(rows[a]['inclusive'],10);self.assertEqual(rows[a]['self'],4);self.assertEqual(rows[b]['self'],6)
        tree=call_tree(p)['tree'];self.assertEqual(tree['value'],10);self.assertEqual(tree['children'][0]['children'][0]['self'],4)
    def test_recursive_frame_is_not_double_counted_in_hotspots(self):
        p,a,b=fixture();p['samples'][1]['stack']=[a,a,b]
        row=next(r for r in hotspots(p)['hotspots'] if r['frame']==a);self.assertEqual(row['inclusive'],10)
    def test_incomparable_dimensions_are_rejected(self):
        p,a,b=fixture();p['samples'].append({'ts_ms':1000,'thread':'server','metric':'allocation-estimated-bytes','unit':'bytes','weight':100,'stack':[a]})
        with self.assertRaises(ValueError):hotspots(p)
        self.assertEqual(hotspots(p,metric='allocation-estimated-bytes')['total'],100)
    def test_time_window_does_not_fabricate_untimed_samples(self):
        p,a,b=fixture();p['samples'][0]['ts_ms']=None
        r=hotspots(p,start_ms=1005);self.assertEqual(r['total'],6);self.assertEqual(r['excluded_untimed'],1)
    def test_invalid_measurement_and_frame_references(self):
        p,a,b=fixture();p['samples'][0]['weight']=float('nan')
        with self.assertRaises(ValueError):validate(p)
        p,a,b=fixture();p['samples'][0]['stack']=['missing']
        with self.assertRaises(ValueError):validate(p)
    def test_spark_graph_self_weights_and_cycles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'spark.json';path.write_text(json.dumps({'threads':[{'name':'server','times':[10],'childrenRefs':[0],
                'children':[{'className':'dev.Menu','methodName':'open','times':[10],'childrenRefs':[1]},{'className':'dev.DB','methodName':'find','times':[6],'childrenRefs':[]}]}]}))
            p=from_spark(path);self.assertEqual(sum(r['weight'] for r in p['samples']),10);self.assertTrue(all(s['ts_ms'] is None for s in p['samples']))
            obj=json.loads(path.read_text());obj['threads'][0]['children'][1]['childrenRefs']=[0];path.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):from_spark(path)
    def test_jfr_event_types_keep_units_separate(self):
        events=[{'type':'jdk.ExecutionSample','start_ms':1,'stack':[{'class':'dev.A','method':'x'}]},
                {'type':'jdk.ObjectAllocationSample','start_ms':2,'attrs':{'weight':128}},
                {'type':'jdk.ObjectAllocationInNewTLAB','start_ms':3,'attrs':{'tlabSize':2048}},
                {'type':'jdk.SocketRead','start_ms':4,'duration_ms':20,'attrs':{'bytesRead':50}},
                {'type':'jdk.CPULoad','start_ms':5,'attrs':{'jvmUser':.25}}]
        p=from_jfr_json(events);self.assertEqual({s['metric'] for s in p['samples']},{'execution-samples','allocation-estimated-bytes','tlab-reserved-bytes'})
        self.assertEqual(p['spans'][0]['duration_ms'],20);self.assertEqual(p['series'][0]['unit'],'ratio')
    def test_actual_agent_trace_field_names_and_drops(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'trace.jsonl';path.write_text(json.dumps({'method':'public void dev.Menu.open()','elapsedNs':5000000,'thread':'server','timeNs':10000000})+'\n'+json.dumps({'dropped':5})+'\n')
            p=from_trace(path);self.assertEqual(p['spans'][0]['duration_ms'],5);self.assertFalse(p['complete']);self.assertEqual(next(iter(p['frames'].values()))['class'],'dev.Menu')

class AnalysisTests(unittest.TestCase):
    def test_timing_quantiles_and_attribution(self):
        self.assertAlmostEqual(distribution(list(range(1,101)))['p95'],95.05)
        p,a,b=fixture();self.assertEqual(timings(p)['groups'][0]['p99'],5)
        mapped=attribute(p,{'dev.':'base','dev.DB':'database'});cost=owner_cost(mapped)
        self.assertEqual({r['owner']:r['exclusive_weight'] for r in cost['owners']},{'base':4,'database':6})
        self.assertIsNone(p['frames'][a]['owner'])
    def test_profile_diff_is_not_a_speed_claim(self):
        p,a,b=fixture();other=copy.deepcopy(p);other['samples'][0]['weight']=2
        report=compare_profiles(p,other);self.assertEqual(report['performance_verdict'],'ungraded');self.assertFalse(report['environment_metadata_matches'])
    def test_thread_wait_for_cycle(self):
        text='"A" #1\n java.lang.Thread.State: BLOCKED\n - locked <0x1>\n - waiting to lock <0x2>\n"B" #2\n java.lang.Thread.State: BLOCKED\n - locked <0x2>\n - waiting to lock <0x1>\nFound one Java-level deadlock'
        report=thread_dump(text);self.assertEqual(len(report['potential_cycles']),1);self.assertTrue(report['jvm_reported_deadlock'])
    def test_specialized_counters_require_real_adapter_data(self):
        p,a,b=fixture();self.assertFalse(cache_analysis(p)['measured']);self.assertFalse(region_analysis(p)['measured'])
        for _ in range(2):p['spans'].append({'start_ms':1,'duration_ms':0,'thread':'server','kind':'enswright.cache','stack':[],'attrs':{'cacheName':'menu','hits':3,'misses':1,'counter_mode':'delta'}})
        p['spans'].append({'start_ms':1,'duration_ms':0,'thread':'server','kind':'enswright.packet','stack':[],'attrs':{'direction':'out','bytes':100}})
        p['spans'].append({'start_ms':1,'duration_ms':25,'thread':'region','kind':'enswright.region.tick','stack':[],'attrs':{'region':'r','x':10,'z':20}})
        self.assertEqual(cache_analysis(p)['caches']['menu']['hit_ratio'],.75);self.assertEqual(traffic_analysis(p)['groups'][0]['observed_bytes'],100)
        self.assertEqual(region_analysis(p)['regions'][0]['observed_tick_ms']['p95'],25)
    def test_independent_trial_gate_and_small_samples(self):
        self.assertIsNone(compare_trials([1],[2])['passed'])
        self.assertEqual(compare_trials([100]*5,[80]*5,bootstrap=100)['status'],'improved')
        self.assertEqual(compare_trials([100]*5,[120]*5,bootstrap=100)['status'],'regression')
        self.assertEqual(compare_trials([100]*5,[101]*5,bootstrap=100)['status'],'within-budget')
    def test_randomized_controlled_runner(self):
        report=repeated_trials({'control':100,'candidate':80},lambda n,c:{'metric':'latency','unit':'ms','value':c},control='control',metric='latency',unit='ms',seed=5)
        self.assertEqual(report['comparisons']['candidate']['status'],'improved');self.assertEqual(len(report['records']),10)

class LiveTests(unittest.TestCase):
    class Session:
        def __init__(self):self.n=0;self._jfr_active=False;self.started=0;self.stopped=0
        def capabilities(self):return {'operations':['metrics','debug.threads']}
        def call(self,method,**params):
            if method=='metrics':self.n+=1;return {'heapUsedBytes':self.n*100,'threadCount':3}
            if method=='debug.threads':return '"server"\n java.lang.Thread.State: RUNNABLE'
        def jfr_start(self,**kw):self.started+=1;self._jfr_active=True
        def jfr_stop(self):self.stopped+=1;self._jfr_active=False;return {'complete':True}
    def test_live_trigger_prelude_and_owned_jfr_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProfileStore(tmp);s=self.Session();capture=LiveCapture(s,store,{'interval_seconds':.1,'duration_seconds':2,'max_samples':3,
                'triggers':[{'probe':'heap.used','op':'gt','threshold':150}],'jfr_seconds':1})
            capture.thread.join(3);status=capture.close();self.assertEqual(status['samples'],3);self.assertEqual(status['incidents'],1)
            self.assertEqual(s.started,1);self.assertEqual(s.stopped,1)
            profile=store.get(capture.id);self.assertEqual(len(profile['incidents'][0]['prelude']),2)
    def test_existing_recording_is_not_stopped_by_monitor(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.Session();s._jfr_active=True;capture=LiveCapture(s,ProfileStore(tmp),{'interval_seconds':.1,'max_samples':1,'triggers':[{'probe':'heap.used','threshold':0}],'jfr_seconds':1})
            capture.thread.join(2);capture.close();self.assertEqual(s.stopped,0);self.assertEqual(s.started,0)
    def test_probe_and_clock_calibration_import(self):
        probe=Probe()
        with probe.operation('buy',kind='enswright.database.query',owner='fixture'):pass
        probe.gauge('cache.entries',3,unit='entries',scope='cache')
        self.assertEqual(probe.profile['spans'][0]['attrs']['operation'],'buy')
        p=import_journal(probe.profile,{'events':[{'timeNs':10000000,'type':'inventory.open','data':{'player':'A'}}]},{'offset_ms':1000,'uncertainty_ms':1})
        self.assertEqual(p['markers'][0]['ts_ms'],1010)
    def test_captures_stop_before_owned_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            order=[];lab=Lab(tmp)
            class Capture:
                before_sessions=True
                def close(self):order.append('capture')
            class Session:
                def close(self):order.append('session')
            lab.fixtures.append(Capture());lab.sessions['s']=Session();lab.close();lab.sessions.clear()
            self.assertEqual(order,['capture','session'])

class WorkspaceTests(unittest.TestCase):
    def test_store_annotations_export_and_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,a,b=fixture();profiler=Profiler(root/'store');profiler.store.put(p)
            profiler.call('annotate',profile=p['id'],note={'text':'Investigate this','token':'hidden'})
            self.assertEqual(profiler.call('notes',profile=p['id'])[0]['token'],'[redacted]')
            profiler.call('export',profile=p['id'],path=str(root/'viewer.html'))
            self.assertIn('EnsWright Profiler',(root/'viewer.html').read_text())
            result=profiler.call('bundle',profile=p['id'],path=str(root/'evidence.zip'));self.assertTrue(Path(result['path']).is_file())
    def test_local_api_auth_origin_and_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiler=Profiler(tmp);p,a,b=fixture();profiler.store.put(p);server=WorkspaceServer(profiler)
            base='http://127.0.0.1:'+str(server.port)
            try:
                with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(base+'/api/profiles')
                self.assertEqual(error.exception.code,401)
                request=urllib.request.Request(base+'/api/profiles',headers={'Authorization':'Bearer '+server.token})
                with urllib.request.urlopen(request) as response:self.assertEqual(json.load(response)[0]['id'],p['id'])
                request=urllib.request.Request(base+'/api/profiles',headers={'Authorization':'Bearer '+server.token,'Origin':'https://untrusted.invalid'})
                with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(request)
                request=urllib.request.Request(base+'/api/import?kind=canonical',data=json.dumps(p).encode(),headers={'Authorization':'Bearer '+server.token})
                with urllib.request.urlopen(request) as response:self.assertEqual(json.load(response)['id'],p['id'])
            finally:server.close()
    def test_export_cannot_break_out_of_embedded_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,a,b=fixture();p['name']='</script><img src=x onerror=alert(1)>';path=Path(tmp)/'viewer.html';export_view(p,path)
            text=path.read_text();self.assertNotIn('</script><img src=x',text);self.assertIn('\\u003c/script>',text)
    def test_browser_core_matches_python_and_script_syntax(self):
        p,a,b=fixture();html=(ROOT/'python/enswright/assets/profiler.html').read_text();core=html.split('/* ENSWRIGHT_CORE_BEGIN */')[1].split('/* ENSWRIGHT_CORE_END */')[0]
        script=core+"\nconst fs=require('fs');const p=JSON.parse(fs.readFileSync(0,'utf8'));console.log(JSON.stringify(Core.hotspots(p,Core.select(p).samples)));"
        result=subprocess.run(['node','-e',script],input=json.dumps(p),text=True,capture_output=True,check=True)
        rows=json.loads(result.stdout);self.assertEqual(rows[0]['self'],6);self.assertEqual(rows[0]['inclusive'],6)
        with tempfile.TemporaryDirectory() as tmp:
            js=Path(tmp)/'viewer.js';js.write_text(html.split('<script>')[1].split('</script>')[0]);subprocess.run(['node','--check',str(js)],check=True,capture_output=True)
    def test_source_linking_and_unmeasured_specialized_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir();(source/'Menu.java').write_text('class Menu { void open() {} }\n')
            profiler=Profiler(root/'store');p,a,b=fixture();profiler.store.put(p)
            result=profiler.call('source.link',profile=p['id'],root=str(source));self.assertEqual(result['linked'],1)
            report=profiler.call('evidence',profile=p['id']);self.assertFalse(report['regions']['measured']);self.assertTrue(report['specialized']['database']['measured'])
    def test_parameter_sweep_has_behavior_gate_and_keeps_source(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir();(source/'calc.py').write_text('VALUE = 2\n')
            (source/'check.py').write_text('from calc import VALUE\nassert VALUE==2\n')
            report=parameter_sweep({'project':str(source),'test':[[sys.executable,'check.py']],
                'parameters':[{'name':'value','path':'calc.py','before':'VALUE = 2','template':'VALUE = {value}','values':[2,3]}]},root/'experiment')
            self.assertTrue(report['source_unchanged']);self.assertFalse(report['variants'][2]['eligible']);self.assertEqual(report['accepted'],[])




class RegressionTests(unittest.TestCase):
    def test_multi_dimension_evidence_bundle_keeps_metrics_separate(self):
        p,a,b=fixture();p['samples'].append({'ts_ms':1000,'thread':'server','metric':'allocation-estimated-bytes','unit':'bytes','weight':128,'stack':[b]})
        report=evidence_report(p)
        self.assertIsNone(report['hotspots']);self.assertEqual(len(report['stack_views']),2)
        self.assertEqual({r['hotspots']['unit'] for r in report['stack_views']},{'samples','bytes'})
    def test_live_plan_rejects_excessive_record_budget_before_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            probes=[{'name':str(i),'method':'metrics','path':'threadCount','unit':'threads','scope':'JVM'} for i in range(50)]
            with self.assertRaises(ValueError):LiveCapture(LiveTests.Session(),ProfileStore(tmp),{'probes':probes,'max_samples':10000})




class JmhWorkspaceTests(unittest.TestCase):
    def test_real_historical_jmh_import_and_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiler=Profiler(tmp)
            before=profiler.call('import',kind='jmh',path=str(ROOT/'verification/optimization/0-jmh.json'))
            after=profiler.call('import',kind='jmh',path=str(ROOT/'verification/optimization/1-jmh.json'))
            self.assertEqual(before['samples'],0)
            report=profiler.call('benchmarks.compare',before=before['id'],after=after['id'])
            self.assertTrue(report['results']);self.assertTrue(any(r['status']=='improved' for r in report['results']))
            self.assertTrue(profiler.call('evidence',profile=before['id'])['benchmarks'])




class DirectionAndOwnershipTests(unittest.TestCase):
    def test_throughput_direction_is_explicit(self):
        result=compare_trials([100]*5,[120]*5,bootstrap=100,lower_is_better=False)
        self.assertEqual(result['status'],'improved')
    def test_owner_mapping_requires_actual_class_presence(self):
        from enswright.profiler_analysis import jar_ownership
        from enswright.discovery import inspect_jar
        jar=ROOT/'dist/EnsWright-Fixture.jar';info=inspect_jar(jar)
        cls=next(c for c in info['classes'] if c.startswith('dev.ensisdev.'))
        p=new_profile();key=frame(p,cls,'example')
        mapped=jar_ownership(p,{'fixture':str(jar)});self.assertEqual(mapped['frames'][key]['owner'],'fixture')
        shared=jar_ownership(p,{'fixture':str(jar),'same-classes':str(jar)});self.assertIsNone(shared['frames'][key]['owner'])

if __name__=='__main__':unittest.main()
