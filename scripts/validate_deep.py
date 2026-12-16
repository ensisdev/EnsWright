#!/usr/bin/env python3
"""Real parallel Paper/Spigot intentional-defect acceptance; explicit EULA required."""
import argparse,copy,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.deep import DeepTest,plan
p=argparse.ArgumentParser();p.add_argument('--java8',required=True);p.add_argument('--cache',required=True);p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--spigot');p.add_argument('--accept-eula',action='store_true');a=p.parse_args()
if not a.accept_eula:raise SystemExit('Explicit EULA acceptance required')
java=str(Path(a.java8).resolve());cache=str(Path(a.cache).resolve());targets=[]
for family,version in [('paper','1.8.8'),('paper','1.12.2')]+([('spigot','1.8.8')] if a.spigot else []):
 for fixed in [False,True]:
  target={'id':family+'-'+version+('-fixed' if fixed else '-bug'),'backend':'runtime','family':family,'version':version,'cache':cache,'java':java,
   'resources':{'cpu':1,'memory_mb':1536,'clients':1},'timeout':180,
   'options':{'accept_eula':True,'memory':'768M','plugins':[str(ROOT/'dist'/('EnsWright-DeepMarketFixed.jar' if fixed else 'EnsWright-DeepMarketFixture.jar'))]},
   'start':{'mode':'legacy','legacy_bridge':str(ROOT/'dist/EnsWright-LegacyBridge.jar'),'ready_timeout':120},
   'bots':{'runtime':str(ROOT/'bot-runtime/index.mjs'),'players':[{'name':'EnsDeepBot','port':'${port}','version':version}]}}
  if family=='spigot':target['options']['jar']=str(Path(a.spigot).resolve())
  targets.append(target)
setup={'schema':'enswright.scenario/v1','name':'market setup','steps':[
 {'method':'player.command','params':{'player':'EnsDeepBot','command':'deepreset'}},
 {'target':'bot','method':'player.command','params':{'player':'EnsDeepBot','command':'deepmarket'}},
 {'target':'bot','wait':{'method':'inventory.snapshot','params':{'player':'EnsDeepBot'},'until':{'path':'title','op':'equals','value':'EnsDeep Market'}}},
 {'target':'bot','method':'player.messages','params':{'player':'EnsDeepBot'}}]}
scenario={'schema':'enswright.scenario/v1','name':'single purchase charges exactly ten','steps':[
 {'method':'capabilities'},
 {'target':'bot','method':'inventory.click','params':{'player':'EnsDeepBot','slot':13}},
 {'target':'bot','wait':{'method':'player.messages','params':{'player':'EnsDeepBot'},'until':{'op':'not_equals','value':[]},'timeout':2},'save':'messages'},
 {'assert':{'actual':'$messages','contains':'balance:90'}},
 {'target':'bot','method':'inventory.close','params':{'player':'EnsDeepBot'}}]}
case={'id':'single-charge','feature':'market.exact-charge','setup':setup,'scenario':scenario}
spec=plan(targets,[case],seed=42,verify_failures=True)
# One bounded minimization test; all failed cells independently replayed.
spec['jobs'][0]['minimize_failure']=True;spec['jobs'][0]['payload']['budget']=8
perf=copy.deepcopy(spec['jobs'][1]);perf.update(id='performance-fixed-market',kind='performance',verify_failure=False,minimize_failure=False,role='performance',feature='market.performance',timeout=240)
perf['payload'].update(warmups=1,repeats=3,probes={'heap_bytes':{'method':'metrics','path':'heapUsedBytes'}},budgets={'heap_bytes':2_000_000_000});spec['jobs'].append(perf)
engine=DeepTest(a.runs);engine.submit(spec);report=engine.run(max_workers=2,capacity={'cpu':2,'memory_mb':3072,'clients':2},max_seconds=1200)
original=[r for r in report['jobs'] if not r['spec'].get('derived_from') and r['spec']['kind']=='scenario'];assert all(r['state']==('passed' if '-fixed--' in r['id'] else 'failed') for r in original),[(r['id'],r['state'],r['result']) for r in original]
assert any(f['classification']=='independently-reproduced' for f in report['findings']),report['findings']
assert not report['infrastructure'],report['infrastructure'];assert not report['pending'],report['pending']
minimized=next(r for r in report['jobs'] if r['spec']['kind']=='minimize');assert minimized['state']=='passed',minimized
out=Path(a.output);out.mkdir(parents=True,exist_ok=True);(out/'result.json').write_text(json.dumps({'passed':True,'peak_workers':report['peak_local_workers'],'counts':report['counts'],'findings':report['findings'],'minimized':minimized['result']['data'],'report_directory':str(engine.root)},indent=2));(out/'deep-report.json').write_text(json.dumps(report,indent=2));(out/'deep-report.html').write_bytes((engine.root/'report.html').read_bytes());print(json.dumps({'passed':True,'counts':report['counts'],'peak_workers':report['peak_local_workers']}))
