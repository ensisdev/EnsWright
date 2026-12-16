#!/usr/bin/env python3
"""Validate multi-node target orchestration against two actual local proxies."""
import argparse,copy,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.deep import DeepTest
p=argparse.ArgumentParser();p.add_argument('--accepted-plan',required=True);p.add_argument('--java21',required=True);p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--accept-eula',action='store_true');a=p.parse_args()
if not a.accept_eula:raise SystemExit('Explicit EULA acceptance required')
original=json.loads(Path(a.accepted_plan).read_text());base=next(j for j in original['jobs'] if 'paper-1.8.8-fixed' in j['id']);jobs=[]
for family,version in [('velocity','3.4.0-SNAPSHOT'),('bungeecord','2107')]:
 job=copy.deepcopy(base);old=job['payload']['target'];backend={**old,'id':'backend'}
 proxy={'id':'proxy','family':family,'version':version,'cache':old['cache'],'java':str(Path(a.java21).resolve()),'options':{'backends':{'lobby':'127.0.0.1:${backend.port}'}},'start':{'mode':'agent','agent':str(ROOT/'dist/EnsWright-Agent.jar'),'ready_timeout':120}}
 job.update(id='network-'+family,verify_failure=False,minimize_failure=False,resources={'cpu':2,'memory_mb':2304,'clients':1},timeout=240)
 job['payload']['target']={'backend':'network','nodes':[backend,proxy],'primary':'backend','connect':'proxy','java':old['java'],'bots':old['bots']};jobs.append(job)
engine=DeepTest(a.runs);engine.submit({'schema':'enswright.deep-plan/v1','jobs':jobs});report=engine.run(max_workers=2,capacity={'cpu':4,'memory_mb':4608,'clients':2},max_seconds=500)
out=Path(a.output);out.mkdir(parents=True,exist_ok=True);(out/'result.json').write_text(json.dumps(report,indent=2));print(json.dumps({'passed':report['passed'],'counts':report['counts']}));raise SystemExit(report['passed'] is not True)
