#!/usr/bin/env python3
"""Opt-in acceptance against actual pinned H2 and Caffeine artifacts; downloads test-only JARs."""
import argparse,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.provision import fetch
from enswright.profile import from_jfr
from enswright.hooks import attach_status
from enswright.profiler_analysis import cache_analysis,event_summary
p=argparse.ArgumentParser();p.add_argument('--java',default='java');p.add_argument('--cache',required=True);p.add_argument('--output',required=True);args=p.parse_args()
cache=Path(args.cache);out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
libraries={}
for name,url in {
 'h2':'https://repo.maven.apache.org/maven2/com/h2database/h2/2.3.232/h2-2.3.232.jar',
 'caffeine':'https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.2.3/caffeine-3.2.3.jar'}.items():
    path=fetch(url,cache/(name+'.jar'));libraries[name]={'path':str(path.resolve()),'url':url,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
with tempfile.TemporaryDirectory() as tmp:
    def run(cmd):
        r=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,encoding='utf-8',timeout=60)
        if r.returncode:raise RuntimeError(r.stderr[-5000:])
        return r
    run([args.java,'-m','jdk.compiler/com.sun.tools.javac.Main','--release','17','-d',tmp,ROOT/'scripts/fixtures/hooks/demo/LibraryFixture.java'])
    jfr=(out/'libraries.jfr').resolve();status=(out/'status.json').resolve()
    r=run([args.java,f'-javaagent:{ROOT}/dist/EnsWright-Agent.jar=demo.','-Denswright.trace.enabled=false','-Denswright.hooks=jdbc,cache',f'-Denswright.hooks.jfr={jfr}',f'-Denswright.hooks.status={status}',
         '-cp',os.pathsep.join([tmp,*[v['path'] for v in libraries.values()]]),'demo.LibraryFixture'])
    (out/'process.txt').write_text(r.stdout+r.stderr);assert 'real-libraries-behavior-preserved' in r.stdout
    profile=attach_status(from_jfr(jfr,java=args.java),status);caches=cache_analysis(profile);db=event_summary(profile,'enswright.database');assert db['measured']
    assert sum(c['hits'] for c in caches['caches'].values())==3,caches
    assert sum(c['misses'] for c in caches['caches'].values())==1,caches
    assert any(s['attrs'].get('outcome','').startswith('org.h2.') for s in profile['spans'])
    assert 'invalid-secret-sql' not in json.dumps(profile) and 'secret-cache-value' not in json.dumps(profile)
    assert not profile['hook_coverage']['partial'],profile['hook_coverage']
    result={'passed':True,'libraries':libraries,'cache':caches,'database':db,'coverage':profile['hook_coverage'],'limits':['These exact H2/Caffeine versions and operations only; no guarantee for other drivers/shaded libraries']}
    (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps({'passed':True,'libraries':list(libraries),'coverage':profile['hook_coverage']},indent=2))
