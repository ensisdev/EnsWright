#!/usr/bin/env python3
"""Real JVM locale/UTF-8 regression, portable across Java17+ hosts; not a game test."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'python'))
from enswright.jvm import command


def validate(java='java'):
    environment={**os.environ,'JAVA_TOOL_OPTIONS':'-Duser.language=tr -Duser.country=TR -Dfile.encoding=US-ASCII -Dsun.stdout.encoding=US-ASCII -Dsun.stderr.encoding=US-ASCII'}
    source=ROOT/'scripts/fixtures/EnsWrightPortabilityFixture.java';results={}
    for name,overrides in [('turkish-control',['-Duser.language=tr','-Duser.country=TR']),('normalized-defaults',[])]:
        argv=command(java,'--source','17',source,extra=overrides)
        process=subprocess.run(argv,env=environment,capture_output=True,text=True,encoding='utf-8',errors='strict',timeout=45)
        if process.returncode:raise RuntimeError(process.stderr)
        lines=process.stdout.splitlines()
        results[name]={'locale':lines[0],'uppercase_codepoints':lines[1],'charset':lines[2],'unicode':lines[3],
                       'unicode_stderr':'Türkçe stderr: ıİşŞğĞ' in process.stderr}
    assert results['turkish-control']['locale']=='tr-TR'
    assert '130' in results['turkish-control']['uppercase_codepoints'].split(',')
    fixed=results['normalized-defaults']
    assert fixed['locale']=='en-US' and fixed['charset']=='UTF-8'
    assert '130' not in fixed['uppercase_codepoints'].split(',')
    assert fixed['unicode']=='İstanbul ışık çığ öçşüğ ✓' and fixed['unicode_stderr']
    return {'schema':'enswright.portability/v1','passed':True,'cases':results,
            'limits':['Real JVM source fixture; not a fresh MockBukkit/Paper test','Host is not assumed to be Windows; dedicated Windows CI is separate','Explicit JVM options may intentionally select Turkish for plugin locale tests']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--java',default='java');parser.add_argument('--output');args=parser.parse_args()
    report=validate(args.java)
    if args.output:Path(args.output).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(report,indent=2))
