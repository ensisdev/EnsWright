#!/usr/bin/env python3
"""Acceptance for real spark/JFR import, fresh JFR custom events and portable viewer."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.jvm import command
from enswright.profiler_analysis import cache_analysis,traffic_analysis,region_analysis

parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(ROOT/'verification'/('profiler-'+uuid.uuid4().hex[:8])));parser.add_argument('--java',default='java');parser.add_argument('--viewer')
args=parser.parse_args();out=Path(args.output).resolve()
if out.exists() and any(out.iterdir()):raise SystemExit('Use a new acceptance output directory')
out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    lab=Lab(Path(tmp)/'lab',args.java)
    try:
        profiler=lab.profiler
        spark_path=ROOT/'verification/game/profile.sparkprofile'
        spark=None
        if spark_path.exists():
            spark=profiler.call('import',path=str(spark_path),kind='spark',name='Paper 1.21.4 · historical spark')
            tree=profiler.call('query',profile=spark['id'],view='tree');assert tree['tree']['value']>0
            with (out/'spark-tree.json').open('w') as stream:json.dump(tree,stream)
        jfr_path=ROOT/'verification/game/recording.jfr'
        if not jfr_path.exists():jfr_path=ROOT/'verification/v0.6/hooks/normal.jfr'
        historical=profiler.call('import',path=str(jfr_path),kind='jfr',name='Paper 1.21.4 · historical JFR')
        historical_report=profiler.call('evidence',profile=historical['id']);assert historical_report['stack_views']
        (out/'historical-jfr.json').write_text(json.dumps(historical_report,indent=2))
        fresh=Path(tmp)/'fresh.jfr'
        run=subprocess.run(command(args.java,'--source','17',ROOT/'scripts/fixtures/EnsWrightProfilerFixture.java',fresh),capture_output=True,text=True,encoding='utf-8',timeout=45)
        if run.returncode:raise RuntimeError(run.stderr)
        imported=profiler.call('import',path=str(fresh),kind='jfr',name='Fresh JVM · instrumentation fixture')
        p=profiler.get(imported['id']);cache=cache_analysis(p);traffic=traffic_analysis(p);regions=region_analysis(p)
        assert cache['caches']['menu']['hit_ratio']==.75
        assert traffic['groups'][0]['observed_bytes']==1024
        assert regions['regions'][0]['observed_tick_ms']['count']==8
        (out/'fresh-jfr-summary.json').write_text(json.dumps(profiler.call('evidence',profile=p['id']),indent=2))
        profiler.call('source.link',profile=p['id'],root=str(ROOT/'scripts/fixtures'))
        profiler.call('annotate',profile=historical['id'],note={'text':'Historical real Paper recording; this import is not a new game run.'})
        target=args.viewer or str(out/'viewer.html')
        profiler.call('export',profile=historical['id'],path=target)
        profiler.call('bundle',profile=imported['id'],path=str(out/'fixture-evidence.zip'))
        requests=[{'jsonrpc':'2.0','id':1,'method':'initialize'},{'jsonrpc':'2.0','id':2,'method':'tools/list'},
                  {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'enswright_profiler','arguments':{'action':'catalog'}}}]
        result=subprocess.run([sys.executable,'-m','enswright','--root',str(Path(tmp)/'mcp'),'mcp'],input='\n'.join(json.dumps(r) for r in requests)+'\n',text=True,encoding='utf-8',capture_output=True,check=True)
        responses=[json.loads(line) for line in result.stdout.splitlines()];assert not responses[-1]['result']['isError']
        (out/'mcp.json').write_text(json.dumps(responses,indent=2))
        summary={'schema':'enswright.profiler-acceptance/v1','passed':True,'profiler_actions':len(profiler.call('catalog')['actions']),
                 'mcp_tools':len(responses[1]['result']['tools']),'historical_spark_samples':(spark or {}).get('samples',0),
                 'historical_jfr_samples':historical['samples'],'historical_jfr_spans':historical['spans'],
                 'fresh_fixture_cache_hit_ratio':.75,'fresh_fixture_packet_bytes':1024,'fresh_fixture_region_events':8,
                 'viewer':str(Path(target).resolve()),
                 'limits':['Historical Paper evidence was re-imported, not a newly launched game test','Fresh custom events are JVM fixtures, not SQL/packet/Folia instrumentation on a production Minecraft server','Browser rendering was not exercised; HTTP endpoints, UI core JS and syntax were tested separately']}
        (out/'result.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
    finally:lab.close()
