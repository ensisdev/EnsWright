"""Machine/HTML evidence reports, with independent-reproduction provenance."""
import hashlib,html,json,zipfile
from collections import Counter
from pathlib import Path
from .store import identity,TERMINAL
from .io import save

def report(engine):
    rows=engine.queue.snapshot();groups={};coverage={}
    for row in rows:
        spec=row['spec'];feature=spec.get('feature') or spec['id'];coverage.setdefault(feature,Counter())[row['state']]+=1
        if row['state']!='failed' or spec.get('derived_from') or spec['kind']=='research':continue
        result=row['result'] or {};signature=result.get('signature',{'code':'TEST_FAILED'});key=identity({'feature':feature,'signature':signature})[:20]
        group=groups.setdefault(key,{'id':key,'feature':feature,'signature':signature,'jobs':[],'targets':[],'reproductions':[],'classification':'observed-test-failure','hypotheses':[]})
        group['jobs'].append(row['id']);group['targets'].append(spec.get('target_label',spec.get('payload',{}).get('target',{})))
        for other in rows:
            if other['spec'].get('derived_from')==row['id'] and other['spec'].get('role')=='verification':
                same=other['state']=='failed' and (other['result'] or {}).get('signature')==signature
                group['reproductions'].append({'job':other['id'],'same_failure':same,'state':other['state']})
        if any(x['same_failure'] for x in group['reproductions']):group['classification']='independently-reproduced'
        elif any(x['state']=='passed' for x in group['reproductions']):group['classification']='intermittent-or-environment-sensitive'
    discovered=json.loads((engine.root/'discovery.json').read_text()) if (engine.root/'discovery.json').exists() else {}
    known={f['id'] for f in discovered.get('features',[])}
    for feature in known:coverage.setdefault(feature,Counter({'not-attempted':1}))
    counts=dict(Counter(r['state'] for r in rows));pending=any(r['state'] not in TERMINAL for r in rows)
    verdict=False if counts.get('failed') else None if pending or any(counts.get(k) for k in ('error','unsupported','blocked','cancelled')) or not rows else True
    result={'schema':'enswright.deep-report/v1','passed':verdict,'counts':counts,'jobs':rows,'findings':list(groups.values()),'feature_coverage':{k:dict(v) for k,v in coverage.items()},
        'research_results':[{'job':r['id'],'result':r['result'],'confidence':'external-agent report; experiments require separate execution'} for r in rows if r['spec']['kind']=='research'],
        'uncovered_features':sorted(f for f in known if not any(r['spec'].get('feature')==f and r['state']=='passed' for r in rows)),
        'infrastructure':[r['id'] for r in rows if r['state']=='error'],'unsupported':[r['id'] for r in rows if r['state']=='unsupported'],
        'pending':[r['id'] for r in rows if r['state'] not in TERMINAL],
        'limits':['Finite scenarios and explicit oracles; no guarantee of finding every defect','Independent reproduction means a fresh worker/environment, not a second independent business oracle','Host budgets are scheduling admission; only Docker command jobs enforce container memory/CPU limits','Local cleanup owns process groups and Lab processes; arbitrary detached descendants require a real sandbox','No implied acceptance of untested releases, proprietary plugins or graphical clients']}
    save(engine.root/'report.json',result)
    def esc(v):return html.escape(str(v))
    cards=''.join('<details open><summary>'+esc(f['feature'])+' — '+esc(f['classification'])+'</summary><pre>'+esc(json.dumps(f,ensure_ascii=False,indent=2))+'</pre></details>' for f in result['findings'])
    table=''.join('<tr><td>'+esc(r['id'])+'</td><td>'+esc(r['spec']['kind'])+'</td><td>'+esc(r['state'])+'</td><td>'+esc(r['attempt'])+'</td></tr>' for r in rows)
    body='''<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>EnsWright DeepTest</title><style>body{font:16px system-ui;background:#11121a;color:#eaebf5;max-width:1100px;margin:40px auto;padding:24px}h1{color:#bfacff}summary{cursor:pointer}details,section{background:#1c1e2b;padding:18px;margin:16px 0;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:12px;border-bottom:1px solid #393b4f}input{padding:10px;background:#222534;color:white;border:1px solid #68637a;width:90%}</style><h1>EnsWright DeepTest</h1>'''
    body+='<p>Kanıta bağlı paralel test raporu</p><section><b>'+esc(counts)+'</b><p>Sonuç: '+esc('Hata bulundu' if verdict is False else 'Tanımlanan işler geçti' if verdict is True else 'Eksik veya belirsiz')+'</p></section><input id="filter" placeholder="İşleri filtrele" aria-label="İşleri filtrele"><table><thead><tr><th>İş</th><th>Tür</th><th>Durum</th><th>Deneme</th></tr></thead><tbody>'+table+'</tbody></table><h2>Bulgular</h2>'+cards+'<h2>Kapsam sınırları</h2><ul>'+''.join('<li>'+esc(v)+'</li>' for v in result['limits'])+'</ul><script>document.getElementById("filter").oninput=e=>document.querySelectorAll("tbody tr").forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(e.target.value.toLowerCase()))</script></html>'
    (engine.root/'report.html').write_text(body,encoding='utf-8');return result

def bundle(engine,output):
    engine.report();output=Path(output).resolve()
    if output.is_relative_to(engine.root):raise ValueError('Bundle must be outside run directory')
    manifest=[]
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(engine.root.rglob('*')):
            if p.is_symlink() or not p.is_file() or p.name.startswith('deep.sqlite') or p.name.startswith('broker-token'):continue
            if p.suffix.lower() not in ('.json','.log','.html','.diff','.patch','.jfr','.txt','.png'):continue
            if p.stat().st_size>64*1024*1024:continue
            name=p.relative_to(engine.root).as_posix();archive.write(p,name);manifest.append({'path':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
        archive.writestr('evidence-manifest.json',json.dumps(manifest,indent=2))
    return {'path':str(output),'files':len(manifest),'sha256':hashlib.sha256(output.read_bytes()).hexdigest()}
