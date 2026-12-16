import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Sandbox
import argparse
p=argparse.ArgumentParser();p.add_argument("--java");p.add_argument("--cycles",type=int,default=3);a=p.parse_args()
if not 1<=a.cycles<=100:raise SystemExit("cycles must be 1..100")
java=a.java or str(ROOT/'.enslab-downloads/jdk-21.0.2/bin/java');reports=[]
for cycle in range(a.cycles):
 for faulty in (False,True):
  jar=ROOT/'dist'/('EnsWrightReference'+('-Faulty' if faulty else '')+'.jar');checks=[]
  with Sandbox(str(ROOT/'dist/EnsWright-MockRuntime.jar'),[str(jar)],root=str(ROOT/'.enslab-game-runs/reference'/str(cycle)/str(faulty)),java=java) as box:
   s=box.session;box.player('Tester')
   def cmd(command):s.call('player.command',player='Tester',command='rtref '+command)
   cmd('reset');s.call('player.messages',player='Tester');cmd('menu');assert s.call('inventory.snapshot',player='Tester')['title']=='EnsWright Reference';checks.append('menu')
   s.call('inventory.click',player='Tester',slot=13);messages=s.call('player.messages',player='Tester');expected='balance:80' if faulty else 'balance:90';assert expected in messages,messages;checks.append('fault-detected' if faulty else 'purchase-correct')
   s.call('inventory.close',player='Tester');assert 'menu-closed' in s.call('player.messages',player='Tester');checks.append('close')
   cmd('restricted');assert 'denied' in s.call('player.messages',player='Tester');checks.append('permission')
   cmd('save');cmd('reset');cmd('load');assert 'loaded:'+('80' if faulty else '90') in s.call('player.messages',player='Tester');checks.append('persistence')
   cmd('task');box.tick(5);assert 'task-complete' in s.call('player.messages',player='Tester');checks.append('scheduler')
   cmd('hud');assert 'hud-ready' in s.call('player.messages',player='Tester');checks.append('tab-command')
   cmd('work');assert any(x.startswith('work:') for x in s.call('player.messages',player='Tester'));checks.append('workload')
  reports.append({'cycle':cycle,'faulty':faulty,'checks':checks,'passed':True});print(reports[-1],flush=True)
out=ROOT/'verification/v0.10';out.mkdir(parents=True,exist_ok=True);(out/'reference.json').write_text(json.dumps({'passed':True,'runs':reports,'scope':'MockBukkit 1.21.4; real-server/client/Folia not certified by this run'},indent=2))
