import json,os,subprocess,tempfile,time,unittest,zipfile
from pathlib import Path
from enswright.hooks import launch_plan,coverage,attach_status
from enswright.profile import new_profile,from_jfr_json
from enswright.profiler import Profiler
from enswright.linkage import check_linkage
ROOT=Path(__file__).resolve().parents[1]

class HookTests(unittest.TestCase):
    def test_explicit_plan_preserves_argument_boundaries(self):
        with tempfile.TemporaryDirectory(prefix='hook space ') as tmp:
            plan=launch_plan(ROOT/'dist/EnsWright-Agent.jar',tmp,categories=['jdbc','packet'])
            self.assertIn('-Denswright.trace.enabled=false',plan['jvm_options'])
            self.assertEqual(len([a for a in plan['jvm_options'] if a.startswith('-javaagent:')]),1)
            with self.assertRaises(ValueError):launch_plan(ROOT/'dist/EnsWright-Agent.jar',tmp,categories=['unknown'])
            with self.assertRaises(ValueError):launch_plan(ROOT/'dist/EnsWright-Agent.jar',tmp,max_events=True)
    def test_coverage_never_turns_absent_events_into_zero_cost(self):
        receipt={'schema':'enswright.hook-status/v1','state':'closed','enabled':['jdbc','cache','packet'],
                 'transformed':{'jdbc':['driver.Statement'],'cache':['cache.Impl']},'observed':{'jdbc':3},'limited':0,'failures':0}
        states={r['category']:r['state'] for r in coverage(receipt)['categories']}
        self.assertEqual(states['jdbc'],'measured');self.assertEqual(states['cache'],'transformed-unobserved');self.assertEqual(states['packet'],'unmatched');self.assertEqual(states['world'],'disabled')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'status.json';receipt['limited']=2;path.write_text(json.dumps(receipt));p=attach_status(new_profile('test'),path)
            self.assertFalse(p['complete']);self.assertTrue(p['hook_coverage']['partial']);self.assertEqual(len(p['sources']),1)
    def test_limited_jfr_summary_marks_profile_partial(self):
        p=from_jfr_json([{'type':'enswright.hooks.summary','start_ms':1,'attrs':{'limited':1,'failures':0}}]);self.assertFalse(p['complete'])
    def test_codec_bytes_are_not_counted_when_not_measured(self):
        from enswright.profiler_analysis import traffic_analysis
        p=new_profile('codec');p['spans']=[{'kind':'enswright.packet.codec','start_ms':1,'duration_ms':2,'thread':'net','stack':[],
            'attrs':{'packets':0,'bytes':0,'bytesMeasured':False,'direction':'inbound'}}]
        r=traffic_analysis(p)['groups'][0];self.assertEqual(r['observed_packets'],0);self.assertEqual(r['byte_measurements'],0)
    def test_owned_process_real_agent_console_shutdown_and_collect(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);src=tmp/'FixtureCache.java'
            src.write_text('''package com.github.benmanes.caffeine.cache;
public class FixtureCache {
 public Object getIfPresent(Object key){return key;}
 public static void main(String[] a)throws Exception {var c=new FixtureCache();c.getIfPresent("key");System.out.println("READY");new java.io.BufferedReader(new java.io.InputStreamReader(System.in)).readLine();}
}''')
            profiler=Profiler(tmp/'lab')
            try:
                result=profiler.call('process.start',agent=str(ROOT/'dist/EnsWright-Agent.jar'),argv=['--source','17',str(src)],cwd=str(tmp),categories=['cache'],stop_command='stop')
                ident=result['capture'];deadline=time.monotonic()+25
                while time.monotonic()<deadline:
                    s=profiler.call('process.status',capture=ident)
                    if 'READY' in s['logs']:break
                    if not s['running']:self.fail(str(s))
                    time.sleep(.1)
                else:self.fail('JVM fixture did not become ready')
                stopped=profiler.call('process.stop',capture=ident);self.assertFalse(stopped['running']);self.assertEqual(stopped['exit_code'],0)
                # Reproduce an unavailable exit dump; the explicit checkpoint must remain usable.
                (Path(stopped['directory'])/'hooks.jfr').write_bytes(b'')
                report=profiler.call('process.collect',capture=ident);self.assertTrue(any(c['category']=='cache' and c['observed']>=1 for c in report['coverage']['categories']))
                self.assertIn('hook_coverage',profiler.get(report['profile']));self.assertTrue(profiler.get(report['profile'])['pre_shutdown_checkpoint'])
                with self.assertRaises(ValueError):profiler.processes[ident].send('bad\nline')
            finally:profiler.close()

    def test_status_read_survives_transient_replacement_gap(self):
        import io
        from unittest.mock import patch
        from enswright.hooks import read_status
        with patch('pathlib.Path.open',side_effect=[FileNotFoundError(),io.BytesIO(b'{"schema":"enswright.hook-status/v1"}')]) as opened:
            self.assertEqual(read_status('status.json')['schema'],'enswright.hook-status/v1');self.assertEqual(opened.call_count,2)

    def test_legacy_trace_uses_bootstrap_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'TraceFixture.java';trace=root/'trace.jsonl'
            source.write_text('package demo; public class TraceFixture {public static int calculate(int n){return n+1;} public static void main(String[] args){if(calculate(6)!=7)throw new AssertionError();}}')
            result=subprocess.run(['java',f'-javaagent:{ROOT}/dist/EnsWright-Agent.jar=demo.',f'-Denswright.trace.file={trace}','--source','17',str(source)],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            rows=[json.loads(line) for line in trace.read_text().splitlines()]
            self.assertTrue(any('calculate' in row.get('method','') for row in rows));self.assertEqual(rows[-1]['dropped'],0)
            from enswright.profile import from_trace
            self.assertTrue(from_trace(trace)['complete'])
    def test_coverage_rejects_invalid_observation_counters(self):
        with self.assertRaises(ValueError):coverage({'schema':'enswright.hook-status/v1','enabled':['jdbc'],'observed':{'jdbc':'measured'}})

class LinkageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        def compile_(root,sources,classpath=None):
            root.mkdir();files=[]
            for name,body in sources.items():
                file=root/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text(body);files.append(str(file))
            dest=root/'classes';dest.mkdir();cmd=['java','-m','jdk.compiler/com.sun.tools.javac.Main','--release','17','-d',str(dest)]
            if classpath:cmd+=['-cp',str(classpath)]
            subprocess.run([*cmd,*files],capture_output=True,check=True)
            jar=root/'compiled.jar'
            with zipfile.ZipFile(jar,'w') as z:
                for file in dest.rglob('*.class'):z.write(file,file.relative_to(dest))
            return jar
        cls.new=compile_(cls.root/'new',{'api/Base.java':'package api; public class Base { public String feature(){return "ok";} }','api/API.java':'package api; public class API extends Base {}'})
        cls.old=compile_(cls.root/'old',{'api/API.java':'package api; public class API {}'})
        cls.plugin=compile_(cls.root/'plugin',{'plug/Plugin.java':'package plug; public class Plugin {public String call(api.API a){return a.feature();}}'},cls.new)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_missing_method_is_found_before_runtime(self):
        r=check_linkage(self.plugin,[str(self.old)],java_release=17)
        self.assertEqual(r['status'],'incompatible');self.assertEqual(r['missing_methods'][0]['method'],'feature')
    def test_inherited_method_is_resolved(self):
        r=check_linkage(self.plugin,[str(self.new)],java_release=17);self.assertFalse(r['missing_methods']);self.assertEqual(r['status'],'no-static-method-conflict-found')
    def test_duplicate_api_classes_remain_inconclusive(self):
        r=check_linkage(self.plugin,[str(self.old),str(self.new)],java_release=17);self.assertEqual(r['status'],'inconclusive');self.assertIn('api.API',r['duplicate_classes'])
