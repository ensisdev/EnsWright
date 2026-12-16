#!/usr/bin/env python3
"""Build the release's exact acceptance index from independently saved reports."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
directory=ROOT/'verification/v0.8'
cases=[]
for path in sorted((directory/'servers').glob('*.json')):
    if path.name=='result.json':continue
    report=json.loads(path.read_text());artifact=report['artifact']
    cases.append({'family':report['family'],'version':report['version'],
        'build':artifact.get('build'),'sha256':artifact.get('sha256'),
        'passed':report['passed'],'mode':report['launch']['mode'],
        'scope':'protocol menu and JFR' if report.get('menu') else 'startup, console and JFR; no player acceptance',
        'evidence':path.relative_to(ROOT).as_posix()})
for family,version in [('paper','1.8.8'),('paper','1.12.2'),('paper','1.16.5'),('spigot','1.8.8'),('craftbukkit','1.8.8')]:
    path=directory/(family+'-'+version)/'result.json';report=json.loads(path.read_text());artifact=report['artifact']
    cases.append({'family':family,'version':version,'build':artifact.get('build'),
        'sha256':artifact['sha256'],'passed':report['passed'],'mode':'legacy',
        'scope':'real bot menu, click, item delivery and close messages; not all Bukkit APIs',
        'click_confirmation':report.get('click',{}).get('confirmation'),
        'evidence':path.relative_to(ROOT).as_posix()})
routes=json.loads((directory/'proxy-routes/result.json').read_text())
coverage=json.loads((ROOT/'python/enswright/assets/version_coverage.json').read_text())
result={'schema':'enswright.compatibility-acceptance/v1','release':'0.8.0','cases':cases,
    'proxy_routes':routes['routes'],'passed':all(c['passed'] for c in cases) and routes['passed'],
    'availability':{'min':coverage['min_version'],'max':coverage['max_version'],'game_releases':coverage['release_count'],'cells':len(coverage['rows'])},
    'limits':['Availability cells are not execution tests; absent fork versions stay absent',
        '26.3 actual server/JFR acceptance only; bundled bot protocols stop at 26.1',
        'Proxy acceptance is six exact offline forwarding=none routes, not every intermediate protocol',
        'Mock and graphical Fabric bridge remain 1.21.4; full Folia Bukkit RPC is unavailable',
        'Java8 bridge does not generate JFR/agent measurements; tick intervals are not MSPT']}
(directory/'result.json').write_text(json.dumps(result,indent=2)+'\n')
(directory/'servers/result.json').write_text(json.dumps({'passed':all(c['passed'] for c in cases if c['mode']!='legacy'),'cases':[c for c in cases if c['mode']!='legacy']},indent=2)+'\n')
(ROOT/'python/enswright/assets/runtime_acceptance08.json').write_text(json.dumps({'schema':result['schema'],'release':'0.8.0','cases':cases,'proxy_routes':routes['routes'],'limits':result['limits']},indent=2)+'\n')
print(json.dumps({'passed':result['passed'],'runtime_cases':len(cases),'proxy_routes':len(routes['routes']),'availability_cells':len(coverage['rows'])}))
raise SystemExit(not result['passed'])
