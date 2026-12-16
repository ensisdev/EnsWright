#!/usr/bin/env python3
"""Actual -javaagent + JFR acceptance against interface/signature fixtures.
These fixtures are not Paper/Folia/Caffeine/Netty production acceptance.
"""
import argparse,json,subprocess,sys,tempfile,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.profile import from_jfr
from enswright.profiler_analysis import cache_analysis,traffic_analysis,region_analysis
p=argparse.ArgumentParser();p.add_argument('--java',default='java');p.add_argument('--output',default=str(ROOT/'verification'/('hooks-'+uuid.uuid4().hex[:8])));args=p.parse_args()
out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    tmp=Path(tmp);sources=ROOT/'scripts/fixtures/hooks';classes=tmp/'classes';classes.mkdir()
    def run(cmd,timeout=60):
        result=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,encoding='utf-8',timeout=timeout)
        if result.returncode:raise RuntimeError(result.stderr[-6000:])
        return result
    generated=tmp/'demo/StatementImpl.java'
    run([args.java,'--source','17',sources/'GenerateStatement.java',generated])
    files=[str(x) for x in sources.rglob('*.java') if x.name!='GenerateStatement.java']+[str(generated)]
    run([args.java,'-m','jdk.compiler/com.sun.tools.javac.Main','--release','17','-d',classes,*files])
    records=[]
    for name,maximum in [('normal',200000),('isolated',200000),('bounded',2)]:
        jfr=out/(name+'.jfr');status=out/(name+'-status.json')
        cmd=[args.java,f'-javaagent:{ROOT}/dist/EnsWright-Agent.jar=demo.','-Denswright.trace.enabled=false',
             '-Denswright.hooks=jdbc,cache,listener,task,packet,world,region,client',f'-Denswright.hooks.maxEvents={maximum}',f'-Denswright.hooks.jfr={jfr}',f'-Denswright.hooks.status={status}',
             '-cp',classes,('demo.IsolatedMain' if name=='isolated' else 'demo.HooksFixture'),*([str(classes)] if name=='isolated' else [])]
        result=run(cmd);(out/(name+'-process.txt')).write_text(result.stdout+result.stderr)
        assert 'behavior-preserved' in result.stdout
        report=json.loads(status.read_text());assert report['failures']==0,report
        profile=from_jfr(jfr,java=args.java);(out/(name+'-profile.json')).write_text(json.dumps(profile))
        if name!='bounded':
            assert set(report['observed'])==set('jdbc,cache,listener,task,packet,world,region,client'.split(',')),report
            assert sum(x['hits'] for x in cache_analysis(profile)['caches'].values())==3
            assert sum(x['misses'] for x in cache_analysis(profile)['caches'].values())==1
            assert sum(x['observed_bytes'] for x in traffic_analysis(profile)['groups'])==10
            assert region_analysis(profile)['regions'][0]['observed_tick_ms']['count']==1
            assert any(s['attrs'].get('outcome')=='java.sql.SQLException' for s in profile['spans'])
            assert any(s['attrs'].get('owner')=='FixturePlugin' for s in profile['spans'])
            assert all('secret-sql' not in str(s) and 'secret-cache-value' not in str(s) for s in profile['spans'])
        else:assert report['limited']>0 and sum(report['observed'].values())<=2,report
        records.append({'case':name,'observed':report['observed'],'limited':report['limited'],'failures':report['failures']})
    summary={'passed':True,'cases':records,'limits':['Real JVM instrumentation and JFR tested against interface/signature fixtures','No production Paper/Folia/client or JDBC-driver/Caffeine/Netty library acceptance was run']}
    (out/'result.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
