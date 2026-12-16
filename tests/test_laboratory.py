import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from enswright.model import run_model, observe
from enswright.matrix import plugin_sets, run_matrix
from enswright.regression import run_bisect
from enswright.soak import analyze_samples, run_soak
from enswright.performance import performance_gate
from enswright.errors import LabError


class LedgerTests(unittest.TestCase):
    def test_exact_decimal_money_and_duplicate_purchase(self):
        state = {"buyer":"10.00","merchant":"0.00","items":0,"stock":10}
        from decimal import Decimal
        def buy(action):
            state['buyer']=str(Decimal(state['buyer'])-Decimal('.10'))
            state['merchant']=str(Decimal(state['merchant'])+Decimal('.10'))
            # injected duplication: stock removes one but player receives two
            state['items']+=2; state['stock']-=1
        action={"name":"buy","delta":{"buyer":"-.10","merchant":".10","items":1,"stock":-1}}
        result=run_model(lambda:state.copy(),buy,[action],steps=20,seed=3,bounds={'buyer':{'min':0}})
        self.assertFalse(result['passed']);self.assertEqual(result['failure'][0]['quantity'],'items')
        self.assertEqual(result['replay'],['buy'])
        self.assertEqual(result['trace'][0]['actual']['merchant'],'0.10')

    def test_seed_and_clean_replay(self):
        actions=[{'name':'add','delta':{'x':1}},{'name':'remove','delta':{'x':-1}}]
        def run():
            state={'x':100}
            def action(a):state['x']+=a['delta']['x']
            return run_model(lambda:state,action,actions,steps=30,seed=5)
        self.assertEqual(run(),run());self.assertTrue(run()['passed'])

    def test_snapshot_failures_are_not_reported_as_dupes(self):
        def snapshot():raise LabError('DISCONNECTED','lost transport')
        with self.assertRaises(LabError):run_model(snapshot,lambda _:None,[{'name':'a'}])
        with self.assertRaises(ValueError):run_model(lambda:{'x':1.2},lambda _:None,[{'name':'a'}])

    def test_invalid_action_and_schema_keys(self):
        with self.assertRaises(ValueError):run_model(lambda:{'x':0},lambda _:None,[{'name':'a','delta':{'missing':1}}])
        with self.assertRaises(LabError):run_model(lambda:{'x':0},lambda _:{'passed':False},[{'name':'a'}])

    def test_conservation_rejects_a_wrong_delta_oracle(self):
        state={'buyer':10,'merchant':0}
        def action(_):state['merchant']+=1
        result=run_model(lambda:state,action,[{'name':'mint','delta':{'merchant':1}}],
            invariants=[{'name':'money-total','terms':{'buyer':1,'merchant':1}}])
        self.assertFalse(result['passed']);self.assertEqual(result['failure'][0]['rule'],'conservation')

    def test_explicit_replay_overrides_generation(self):
        state={'x':0}
        def action(a):state['x']+=a['delta']['x']
        actions=[{'name':'a','delta':{'x':1}},{'name':'b','delta':{'x':2}}]
        report=run_model(lambda:state,action,actions,replay=['b','a','b'])
        self.assertTrue(report['passed']);self.assertEqual(report['replay'],['b','a','b']);self.assertEqual(state['x'],5)

    def test_inventory_observation_sums_selected_material(self):
        class Session:
            def call(self,*a,**k):return {'playerItems':[{'material':'DIAMOND','amount':2},{'material':'STONE','amount':4},{'material':'DIAMOND','amount':3}]}
        result=observe(Session(),{'diamonds':{'method':'inventory.snapshot','path':'playerItems','sum':{'where':{'material':'DIAMOND'}}}})
        self.assertEqual(result['diamonds'],5)


class MatrixTests(unittest.TestCase):
    def test_pairs_and_dependency_closure(self):
        plugins={'vault':{},'shop':{'requires':['vault']},'menu':{}}
        rows=plugin_sets(plugins,base=['shop'])
        self.assertEqual(rows,[['vault','shop'],['vault','shop','menu']])
        self.assertEqual(len(plugin_sets({'a':{},'b':{},'c':{}},mode='pairs')),7)

    def test_cycles_and_exponential_limit_rejected(self):
        with self.assertRaises(ValueError):plugin_sets({'a':{'requires':['b']},'b':{'requires':['a']}})
        with self.assertRaises(ValueError):plugin_sets({str(i):{} for i in range(10)},mode='all',limit=20)


class TrendTests(unittest.TestCase):
    def test_slope_budget_with_warmup(self):
        rows=[{'seconds':0,'values':{'heap':999}},*({'seconds':i,'values':{'heap':100+2*i}} for i in range(1,5))]
        result=analyze_samples(rows,{'heap':{'slope_per_second':1}},warmup=1)
        self.assertEqual(result['metrics']['heap']['slope_per_second'],2)
        self.assertFalse(result['passed'])
        self.assertIsNone(analyze_samples(rows)['passed'])

    def test_invalid_time_and_missing_budget(self):
        rows=[{'seconds':0,'values':{'x':1}},{'seconds':0,'values':{'x':2}}]
        with self.assertRaises(ValueError):analyze_samples(rows)
        rows[1]['seconds']=1
        with self.assertRaises(ValueError):analyze_samples(rows,{'unknown':{'max':10}})


class BisectTests(unittest.TestCase):
    def make_repo(self, root, values):
        repo=root/'repo';repo.mkdir()
        def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
        git('init','-q');git('config','user.email','fixture@localhost');git('config','user.name','EnsWright Fixture')
        commits=[]
        for i,value in enumerate(values):
            (repo/'value.txt').write_text(str(value))
            git('add','.');git('commit','-qm',f'fixture-{i}');commits.append(git('rev-parse','HEAD'))
        return repo,commits,git

    def test_first_bad_without_touching_dirty_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,commits,git=self.make_repo(root,[0,1,2,3,4,5])
            (repo/'untracked.txt').write_text('keep me')
            (repo/'value.txt').write_text('dirty')
            result=run_bisect({'schema':'enswright.bisect/v1','repository':str(repo),'good':commits[0],'bad':commits[-1],
                'oracle':[sys.executable,'-c',"from pathlib import Path;raise SystemExit(0 if int(Path('value.txt').read_text())<3 else 1)"]},root/'out')
            self.assertEqual(result['first_bad_commit'],commits[3]);self.assertTrue(result['repository_head_and_status_unchanged'])
            self.assertEqual((repo/'value.txt').read_text(),'dirty')
            self.assertFalse((repo/'.git/BISECT_LOG').exists())

    def test_skipped_boundary_remains_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,commits,_=self.make_repo(root,[0,1,2])
            result=run_bisect({'schema':'enswright.bisect/v1','repository':str(repo),'good':commits[0],'bad':commits[-1],
                'oracle':[sys.executable,'-c',"from pathlib import Path;x=int(Path('value.txt').read_text());raise SystemExit(125 if x==1 else 0 if x==0 else 1)"]},root/'out')
            self.assertEqual(result['status'],'inconclusive');self.assertIsNone(result['first_bad_commit']);self.assertEqual(len(result['candidates']),2)


class GateTests(unittest.TestCase):
    def test_regression_and_uncertainty(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b=Path(tmp)/'a.json',Path(tmp)/'b.json'
            def write(p,score,confidence):p.write_text(json.dumps([{'benchmark':'x','mode':'avgt','primaryMetric':{'score':score,'scoreConfidence':confidence,'scoreUnit':'ns/op'}}]))
            write(a,100,[99,101]);write(b,150,[149,151])
            self.assertFalse(performance_gate(a,b)['passed'])
            write(b,101,[95,105]);self.assertIsNone(performance_gate(a,b)['passed'])
            b.write_text('[]');self.assertIsNone(performance_gate(a,b)['passed'])


class WorkflowTests(unittest.TestCase):
    def test_matrix_keeps_failures_and_closes_every_session(self):
        class Session:
            def __init__(self,root,plugins):self.directory=root;self.plugins=plugins;self.closed=False
            def call(self,method,**params):
                if method=='metrics':return {'heapUsedBytes':100}
                return bool(self.plugins)
            def close(self):self.closed=True
        class Lab:
            def __init__(self,root):self.root=root;self.sessions=[]
            def mock(self,plugins,**options):
                session=Session(self.root,plugins);self.sessions.append(session);return session
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);lab=Lab(root)
            jar=Path(__file__).parents[1]/'dist/EnsWright-Fixture.jar'
            plan={'schema':'enswright.matrix/v1','options':{},'plugins':{'fixture':{'path':str(jar)}},
                'scenario':{'schema':'enswright.scenario/v1','steps':[{'method':'plugin-present','save':'present'}, {'assert':{'actual':'$present','equals':True}}]}}
            report=run_matrix(lab,plan,root/'out')
            self.assertFalse(report['passed']);self.assertEqual([r['passed'] for r in report['results']],[False,True])
            self.assertTrue(all(s.closed for s in lab.sessions));self.assertEqual(len(report['plugin_sha256']['fixture']),64)

    def test_soak_records_measurements_and_budget(self):
        class Session:
            def __init__(self,root):self.directory=root;self.n=0
            def call(self,method,**params):
                if method=='metrics':self.n+=1;return {'heapUsedBytes':100+self.n,'threadCount':3}
                if method=='discover':return {'tasks':[1]*self.n}
                return True
        with tempfile.TemporaryDirectory() as tmp:
            report=run_soak(Session(Path(tmp)),{'schema':'enswright.soak/v1','samples':4,'interval_seconds':0,'budgets':{'tasks':{'delta':1}}})
            self.assertFalse(report['passed']);self.assertTrue(report['complete'])
            self.assertEqual(len(Path(report['samples_path']).read_text().splitlines()),4)

    def test_visual_profiles_copy_framebuffer_and_do_not_grade_without_baseline(self):
        from PIL import Image
        from enswright.visual_matrix import run_visual_matrix
        class Client:
            def __init__(self,game):self.game=game;self.closed=False;self.frames=0
            def call(self,method,**params):
                if method=='client.state':self.frames+=3;return {'overlay':'','screen':'TitleScreen','renderedFrames':self.frames}
                if method=='client.screenshot':
                    path=self.game/params['filename'];Image.new('RGB',(10,10)).save(path);return {'path':str(path)}
                return True
            def wait_for(self,method,predicate,**options):assert predicate(self.call(method))
            def close(self):self.closed=True
        class Server:
            def __init__(self):self.clients=[]
            def call(self,*a,**k):return True
            def launch_client(self,argv,cwd,**options):
                self.clients.append(Client(Path(cwd)));return self.clients[-1]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);baseline=root/'baseline.png';Image.new('RGB',(10,10)).save(baseline)
            plan={'schema':'enswright.visual-matrix/v1','launch':{'argv':['java','--gameDir','old','--width','1280','--height','720']},'mods':[],
                'scenario':{'schema':'enswright.scenario/v1','steps':[{'method':'client.screen','target':'client'}]},
                'variants':[{'name':'tr','language':'tr_tr','gui_scale':3,'baseline':str(baseline)}, {'name':'en'}]}
            server=Server();report=run_visual_matrix(server,plan,root/'out')
            self.assertIsNone(report['passed']);self.assertTrue(report['results'][0]['passed'])
            self.assertEqual(report['results'][1]['status'],'captured-ungraded')
            self.assertTrue(all(c.closed for c in server.clients))
            self.assertIn('lang:tr_tr',(root/'out/variant-0/game/options.txt').read_text())


class IncompleteSoakTest(unittest.TestCase):
    def test_deadline_does_not_turn_missing_evidence_into_success(self):
        import time
        class Session:
            def __init__(self,root):self.directory=root
            def call(self,method,**params):
                time.sleep(.01)
                return {'heapUsedBytes':100,'threadCount':2} if method=='metrics' else {'tasks':[]}
        with tempfile.TemporaryDirectory() as tmp:
            report=run_soak(Session(Path(tmp)),{'schema':'enswright.soak/v1','samples':20,'interval_seconds':0,'max_seconds':.005})
            self.assertFalse(report['passed']);self.assertFalse(report['complete'])
            self.assertEqual(report['reason'],'insufficient-post-warmup-samples')


if __name__=='__main__':unittest.main()
