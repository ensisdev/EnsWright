#!/usr/bin/env python3
"""JVM-independent acceptance. Real Git/processes; ledger uses explicit fixtures."""
import argparse
import uuid
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from decimal import Decimal

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'python'))
from enswright.model import run_model
from enswright.regression import run_bisect
from enswright.performance import performance_gate

parser=argparse.ArgumentParser()
parser.add_argument('--output',default=str(ROOT/'verification'/('orchestration-'+uuid.uuid4().hex[:8])))
args=parser.parse_args()
out=Path(args.output).resolve()
out.mkdir(parents=True,exist_ok=True)
ledger=[]
for duplicate in (False,True):
    state={'buyer':Decimal('10.00'),'merchant':Decimal('0.00'),'items':0,'stock':20}
    def purchase(_):
        state['buyer']-=Decimal('.10');state['merchant']+=Decimal('.10')
        state['items']+=2 if duplicate else 1;state['stock']-=1
    result=run_model(lambda:dict(state),purchase,[{'name':'buy','delta':{'buyer':'-.10','merchant':'.10','items':1,'stock':-1}}],steps=10,seed=42)
    ledger.append({'fixture_duplicate':duplicate,'result':result})
assert ledger[0]['result']['passed'] and not ledger[1]['result']['passed']
(out/'ledger.json').write_text(json.dumps(ledger,indent=2))
with tempfile.TemporaryDirectory() as tmp:
    repo=Path(tmp)
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
    git('init','-q');git('config','user.email','fixture@localhost');git('config','user.name','EnsWright acceptance fixture')
    commits=[]
    for value in range(8):
        (repo/'value.txt').write_text(str(value));git('add','.');git('commit','-qm',f'value-{value}')
        commits.append(git('rev-parse','HEAD'))
    target=out/'bisect'
    if target.exists():raise SystemExit('Use a new bisect acceptance directory')
    report=run_bisect({'schema':'enswright.bisect/v1','repository':str(repo),'good':commits[0],'bad':commits[-1],
        'repetitions':2,'oracle':[sys.executable,'-c',"from pathlib import Path;raise SystemExit(0 if int(Path('value.txt').read_text())<4 else 1)"]},target)
    assert report['first_bad_commit']==commits[4] and report['repository_head_and_status_unchanged']
    (out/'bisect-expected.json').write_text(json.dumps({'expected_first_bad':commits[4],'actual':report['first_bad_commit']},indent=2))
gate=performance_gate(ROOT/'verification/optimization/0-jmh.json',ROOT/'verification/optimization/1-jmh.json')
assert gate['passed'] is True
(out/'historical-jmh-gate.json').write_text(json.dumps(gate,indent=2))
requests=[{'jsonrpc':'2.0','id':1,'method':'initialize'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'},
    {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'enswright_profiles','arguments':{}}},
    {'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'enswright_gate','arguments':{'before':str(ROOT/'verification/optimization/0-jmh.json'),'after':str(ROOT/'verification/optimization/1-jmh.json')}}}]
with tempfile.TemporaryDirectory() as tmp:
    proc=subprocess.run([sys.executable,'-m','enswright','--root',tmp,'mcp'],input='\n'.join(json.dumps(r) for r in requests)+'\n',capture_output=True,text=True,check=True)
responses=[json.loads(line) for line in proc.stdout.splitlines()]
assert len(responses)==4 and len(responses[1]['result']['tools'])==24
assert not responses[2]['result']['isError'] and not responses[3]['result']['isError']
(out/'mcp-smoke.json').write_text(json.dumps(responses,indent=2))
summary={'schema':'enswright.orchestration-acceptance/v1','passed':True,'mcp_tools':24,
    'checks':['correct-ledger','injected-duplicate-detected','real-git-first-bad','repository-preserved','historical-jmh-gate','mcp-profiles-and-gate'],
    'limits':['No new JVM/Paper/Fabric run on this host','Ledger is a Python fixture, not Vault acceptance','JMH gate reuses historical 0.2 measurements']}
(out/'result.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
