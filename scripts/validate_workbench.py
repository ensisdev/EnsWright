#!/usr/bin/env python3
"""Real JAR analysis, JVM heap references and MCP workbench acceptance; no game claim."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.heap import read_hprof,root_paths

parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(ROOT/'verification'/('workbench-'+uuid.uuid4().hex[:8])));parser.add_argument('--java',default='java')
args=parser.parse_args();output=Path(args.output).resolve()
if output.exists() and any(output.iterdir()):raise SystemExit('Use a new output directory')
output.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    lab=Lab(Path(tmp)/'lab')
    try:
        work=lab.workbench
        analysis=work.call('analyze.jar',path=str(ROOT/'dist/EnsWright-Fixture.jar'),package_prefix='dev.ensisdev.')
        assert analysis['classes'] and not analysis['errors']
        (output/'bytecode.json').write_text(json.dumps(analysis,indent=2))
        manifest=work.call('experiment.manifest',artifacts=[str(ROOT/'dist/EnsWright-Fixture.jar')],seed=42)
        (output/'experiment.json').write_text(json.dumps(manifest,indent=2))
        heap=Path(tmp)/'fixture.hprof'
        process=subprocess.run([args.java,'--source','17',str(ROOT/'scripts/fixtures/EnsWrightHeapFixture.java'),str(heap)],capture_output=True,text=True,timeout=60)
        if process.returncode:raise RuntimeError(process.stderr)
        graph=read_hprof(heap);report=root_paths(graph,class_contains='EnsWrightHeapFixture$Player')
        assert any(row['reachable'] and row['path'][-1]['class']=='EnsWrightHeapFixture$Player' for row in report['paths'])
        (output/'heap.json').write_text(json.dumps(report,indent=2))
        action_count=len(work.call('catalog')['actions'])
        work.timeline.export(output/'timeline.jsonl')
    finally:lab.close()
    requests=[{'jsonrpc':'2.0','id':1,'method':'initialize'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'},
        {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'enswright_workbench','arguments':{'action':'catalog'}}},
        {'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'enswright_workbench','arguments':{'action':'analyze.jar','arguments':{'path':str(ROOT/'dist/EnsWright-Fixture.jar'),'package_prefix':'dev.ensisdev.'}}}}]
    proc=subprocess.run([sys.executable,'-m','enswright','--root',str(Path(tmp)/'mcp'),'mcp'],input='\n'.join(json.dumps(r) for r in requests)+'\n',capture_output=True,text=True,check=True)
    responses=[json.loads(line) for line in proc.stdout.splitlines()]
    assert len(responses)==4 and all(not r['result'].get('isError') for r in responses[2:])
    (output/'mcp.json').write_text(json.dumps(responses,indent=2))
summary={'schema':'enswright.workbench-acceptance/v1','passed':True,'mcp_tools':len(responses[1]['result']['tools']),'workbench_actions':action_count,
         'heap_objects':report['objects'],'checks':['real Kotlin JAR invoke-site analysis','real JVM HPROF root chain','experiment provenance','MCP catalog and bytecode execution'],
         'limits':['Heap fixture runs Java 17 source launcher; it is not Paper','No new Paper/Fabric/Folia or OCI-container acceptance in this host']}
(output/'result.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
