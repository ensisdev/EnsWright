import concurrent.futures,hashlib,json,os,sys,tempfile,threading,time,unittest,urllib.error,zipfile
from pathlib import Path
from enswright.deep import DeepTest
from enswright.deep.store import Queue
from enswright.deep.worker import repair_job,outcome
from enswright.deep.broker import request,work

class QueueTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=(os.name=='nt'));self.addCleanup(self.tmp.cleanup);self.q=Queue(self.tmp.name)
 def job(self,name='a',**options):return {'id':name,'kind':'command','payload':{'argv':[sys.executable,'-c','print(1)']},**options}
 def test_concurrent_claims_do_not_duplicate_work(self):
  self.q.submit([self.job(str(i)) for i in range(12)])
  with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
   claims=list(pool.map(lambda i:self.q.claim('w'+str(i),capacity={'cpu':20,'memory_mb':20000,'clients':0}),range(12)))
  self.assertEqual(len({c['id'] for c in claims}),12)
 def test_resources_and_exclusive_measurements(self):
  self.q.submit([self.job('bench',exclusive=True),self.job('other')]);c=self.q.claim('w',capacity={'cpu':4,'memory_mb':4096,'clients':2});self.assertEqual(c['id'],'bench');self.assertIsNone(self.q.claim('w2',capacity={'cpu':4,'memory_mb':4096,'clients':2}))
  self.q.complete(c['id'],c['token'],{'status':'passed'});self.assertEqual(self.q.claim('w2')['id'],'other')
 def test_stale_completion_and_recovery(self):
  self.q.submit([self.job()]);old=self.q.claim('w')
  with self.q.db() as db:db.execute('UPDATE jobs SET until=0')
  new=self.q.claim('w2');self.assertEqual(new['attempt'],2);self.assertFalse(self.q.complete('a',old['token'],{'status':'passed'})['accepted']);self.assertTrue(self.q.complete('a',new['token'],{'status':'passed'})['accepted'])
 def test_dependencies_and_cycle_rejection(self):
  with self.assertRaises(ValueError):self.q.submit([self.job('a',depends=['b']),self.job('b',depends=['a'])])
  self.q.submit([self.job('a'),self.job('b',depends=['a']),self.job('c',depends=['a'],after_any=True)])
  c=self.q.claim('w');self.q.complete(c['id'],c['token'],{'status':'failed'});self.assertEqual(self.q.claim('w')['id'],'c');self.assertEqual(next(r for r in self.q.snapshot() if r['id']=='b')['state'],'blocked')
 def test_idempotent_submission_rejects_spec_changes(self):
  self.q.submit([self.job()]);self.q.submit([self.job()]);self.assertEqual(len(self.q.snapshot()),1)
  with self.assertRaises(ValueError):self.q.submit([self.job(timeout=1)])
 def test_cancellation_revokes_lease(self):
  self.q.submit([self.job()]);c=self.q.claim('w');self.q.cancel();self.assertFalse(self.q.heartbeat('a',c['token'])['accepted']);self.assertFalse(self.q.complete('a',c['token'],{'status':'passed'})['accepted'])
 def test_nonfinite_and_negative_resources_rejected(self):
  for value in [-1,float('nan'),True]:
   with self.assertRaises(ValueError):self.q.submit([self.job(resources={'memory_mb':value})])

class DeepTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=(os.name=='nt'));self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.deep=DeepTest(self.root/'run');self.addCleanup(self.deep.close)
 def command(self,name,code,**extras):return {'id':name,'kind':'command','payload':{'argv':[sys.executable,'-c',code]},**extras}
 def submit(self,jobs):self.deep.submit({'schema':'enswright.deep-plan/v1','jobs':jobs})
 def test_real_process_parallelism_and_isolated_workspaces(self):
  self.submit([self.command(str(i),'import time,pathlib;pathlib.Path("marker").write_text("owned");time.sleep(.2)') for i in range(4)])
  report=self.deep.run(max_workers=2);self.assertTrue(report['passed']);self.assertEqual(report['peak_local_workers'],2)
  intervals=[(r['result']['started_at'],r['result']['finished_at']) for r in report['jobs']];self.assertTrue(any(a[0]<b[1] and b[0]<a[1] for i,a in enumerate(intervals) for b in intervals[i+1:]));self.assertEqual(len(list((self.deep.root/'jobs').glob('*/1/workspace/marker'))),4)
 def test_bug_verification_and_infrastructure_are_separate(self):
  self.submit([self.command('bug','raise SystemExit(1)',verify_failure=True,feature='economy'),self.command('infra','import time;time.sleep(10)',timeout=1)])
  report=self.deep.run(max_workers=2);self.assertFalse(report['passed']);self.assertEqual(report['findings'][0]['classification'],'independently-reproduced');self.assertIn('infra',report['infrastructure']);self.assertEqual(len(report['findings']),1)
 def test_unschedulable_work_is_pending_not_passed(self):
  self.submit([self.command('huge','print(1)',resources={'memory_mb':99999})]);r=self.deep.run();self.assertIsNone(r['passed']);self.assertEqual(r['pending'],['huge'])
 def test_resume_does_not_rerun_completed_jobs(self):
  self.submit([self.command('done','print(1)')]);self.deep.run();r=DeepTest(self.deep.root).run();self.assertTrue(r['passed']);self.assertEqual(r['jobs'][0]['attempt'],1)
 def test_research_is_external_and_fenced(self):
  self.submit([{'id':'research','kind':'research','payload':{'question':'why?'}}]);self.assertIsNone(self.deep.run()['passed']);c=self.deep.call('claim',worker='agent',kinds=['research']);self.assertTrue(self.deep.call('complete',job=c['id'],token=c['token'],result={'status':'passed','data':{'hypotheses':['needs experiment'],'citations':[]}})['accepted'])
 def test_repair_has_preimage_guard_and_never_changes_source(self):
  source=self.root/'project';source.mkdir();(source/'value.py').write_text('VALUE=1\n');before=hashlib.sha256((source/'value.py').read_bytes()).hexdigest()
  result=repair_job({'source':str(source),'edits':[{'path':'value.py','before_sha256':before,'content':'VALUE=2\n'}],'checks':[{'argv':[sys.executable,'-c','from value import VALUE;assert VALUE==2']}]},self.root/'repair')
  self.assertEqual(result['status'],'passed');self.assertEqual((source/'value.py').read_text(),'VALUE=1\n');self.assertTrue((self.root/'repair/repair.diff').exists())
 def test_broker_auth_remote_work_and_artifacts(self):
  self.submit([self.command('remote','print("REMOTE")')]);info=self.deep.call('server.start');token=Path(info['token_file']).read_text()
  with self.assertRaises(urllib.error.HTTPError):request(info['url'],'wrong','/status')
  result=work(info['url'],token,self.root/'remote-worker');self.assertEqual(result['completed'],1);report=self.deep.report();self.assertTrue(report['passed']);self.assertTrue(report['jobs'][0]['result']['remote_artifacts'])
 def test_bundle_hashes_and_html_escaping(self):
  self.submit([self.command('failure','raise SystemExit(1)',feature='<script>alert(1)</script>')]);self.deep.run();body=(self.deep.root/'report.html').read_text();self.assertNotIn('<script>alert(1)</script>',body)
  output=self.root/'bundle.zip';self.deep.call('export',output=str(output))
  with zipfile.ZipFile(output) as z:
   manifest=json.loads(z.read('evidence-manifest.json'))
   for entry in manifest:self.assertEqual(hashlib.sha256(z.read(entry['path'])).hexdigest(),entry['sha256'])
 def test_matrix_expansion_is_bounded_and_reproducible(self):
  from enswright.deep import plan
  targets=[{'id':'paper18','backend':'runtime','family':'paper','version':'1.8.8'},{'id':'folia','backend':'runtime','family':'folia','version':'1.21.11'}];scenarios=[{'id':'market','scenario':{'schema':'enswright.scenario/v1','steps':[{'method':'capabilities'}]}}]
  self.assertEqual(plan(targets,scenarios,seed=42),plan(targets,scenarios,seed=42));self.assertEqual(len(plan(targets,scenarios)['jobs']),2)
  with self.assertRaises(ValueError):plan(targets,scenarios,max_jobs=1)
 def test_invalid_scenario_is_not_reported_as_plugin_defect(self):
  self.assertEqual(outcome({'passed':False,'steps':[{'ok':False,'error':{'code':'INVALID_SCENARIO'}}]})['status'],'error')
 def test_agent_search_and_research_contract_do_not_fabricate_execution(self):
  source=self.root/'src';source.mkdir();(source/'Example.kt').write_text('fun buy() = chargeTwice()\n')
  hits=self.deep.call('source.search',source=str(source),needle='chargeTwice');self.assertEqual(hits['matches'][0]['line'],1)
  task=self.deep.call('research.task',finding={'feature':'market','signature':{'code':'ORACLE_FAILED'}},job_id='investigate',source=str(source));self.assertEqual(task['kind'],'research');self.assertIn('remaining_unknowns',task['payload']['response_contract'])
  with self.assertRaises(ValueError):self.deep.call('evidence.read',path='../secret')
 def test_timeout_kills_a_process_group_descendant(self):
  marker=self.root/'escaped-child'
  child='import time,pathlib;time.sleep(3);pathlib.Path('+repr(str(marker))+').write_text("leaked")'
  parent='import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",'+repr(child)+']);time.sleep(20)'
  self.submit([self.command('tree',parent,timeout=1)]);r=self.deep.run(max_workers=1);self.assertEqual(r['jobs'][0]['state'],'error');time.sleep(2.2);self.assertFalse(marker.exists())
 def test_missing_container_does_not_fall_back_to_unsandboxed_execution(self):
  from unittest.mock import patch
  from enswright.deep.worker import command_job,Unsupported
  with patch('enswright.deep.worker.shutil.which',return_value=None),self.assertRaises(Unsupported):command_job({'argv':['sh','-c','echo unsafe'],'isolation':'docker','image':'test'},self.root/'container',{'cpu':1,'memory_mb':64})
 def test_broker_origin_cannot_redirect_worker_credentials(self):
  with self.assertRaises(ValueError):request('http://127.0.0.1:80@evil.example','secret','/status')
 def test_retry_is_explicit_and_attempt_bounded(self):
  self.submit([self.command('retry','raise SystemExit(1)')]);self.deep.run()
  with self.assertRaises(ValueError):self.deep.call('retry',job='retry')
  self.deep.call('retry',job='retry',include_failure=True);self.deep.run()
  with self.assertRaises(ValueError):self.deep.call('retry',job='retry',include_failure=True)
 def test_research_can_propose_but_does_not_silently_execute_new_jobs(self):
  self.submit([self.command('bug','raise SystemExit(1)',research_failure=True)]);r=self.deep.run();research=next(j for j in r['jobs'] if j['spec']['kind']=='research');c=self.deep.call('claim',worker='agent',kinds=['research'])
  proposed=self.command('experiment','print("hypothesis probe")');self.deep.call('complete',job=c['id'],token=c['token'],result={'status':'passed','data':{'proposed_jobs':[proposed]}})
  self.assertEqual(len(self.deep.queue.snapshot()),2);self.deep.call('research.apply',job=c['id']);self.assertEqual(len(self.deep.queue.snapshot()),3);self.deep.run()
  self.assertEqual(next(j for j in self.deep.queue.snapshot() if j['id']=='experiment')['state'],'passed')
 def test_performance_does_not_pass_an_unmeasured_budget(self):
  from unittest.mock import patch
  from enswright.deep.worker import run_job
  with patch('enswright.deep.worker.scenario_run',return_value={'passed':True,'elapsed_ns':1000,'probes':{}}):
   r=run_job({'kind':'performance','payload':{'repeats':3,'warmups':0,'budgets':{'MSPT':50}}},self.root/'perf');self.assertEqual(r['status'],'unsupported');self.assertIsNone(r['data']['scores']['metrics']['MSPT']['score'])
 def test_last_failure_runs_its_followup_in_the_same_invocation(self):
  self.submit([self.command('x'*100,'raise SystemExit(1)',verify_failure=True)])
  r=self.deep.run();self.assertEqual(len(r['jobs']),2);self.assertFalse(r['pending']);self.assertEqual(r['findings'][0]['classification'],'independently-reproduced')
