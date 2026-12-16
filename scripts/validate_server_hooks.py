#!/usr/bin/env python3
"""Real, local Paper bridge + protocol menu + automatic hook acceptance.
Server JARs are supplied; EULA acceptance is explicit. Does not certify all plugins.
"""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.lab import unused_port
from enswright.discovery import inspect_jar
p=argparse.ArgumentParser();p.add_argument('--servers',required=True,help='JSON list with version/server_jar');p.add_argument('--java',default='java');p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--accept-eula',action='store_true');p.add_argument('--bots',action='store_true');p.add_argument('--bootstrap-cache');args=p.parse_args()
if not args.accept_eula:raise SystemExit('Explicit --accept-eula required')
out=Path(args.output);out.mkdir(parents=True,exist_ok=True);results=[]
for spec in json.loads(Path(args.servers).read_text()):
    if spec.get('kind')=='folia' or 'server_jar' not in spec:continue
    lab=Lab(Path(args.runs)/spec['version'],args.java);row={'version':spec['version'],'passed':False,'server_sha256':inspect_jar(spec['server_jar'])['sha256'],'agent_sha256':inspect_jar(ROOT/'dist/EnsWright-Agent.jar')['sha256']}
    try:
        port=unused_port();server=lab.paper(spec['server_jar'],ROOT/'dist/EnsWright-PaperBridge.jar',[ROOT/'dist/EnsWright-Fixture.jar'],accept_eula=True,timeout=240,game_port=port,memory='1G',agent_jar=ROOT/'dist/EnsWright-Agent.jar',hooks=['listener','task','packet','world'],bootstrap_cache=args.bootstrap_cache)
        row['bridge_capabilities']=server.capabilities();row['metrics']=server.call('metrics')
        if args.bots:
            bots=lab.bots(ROOT/'bot-runtime/index.mjs');bots.call('bot.create',name='EnsHookBot',port=port,version=spec['version'])
            bots.call('player.command',player='EnsHookBot',command='labmenu');menu=bots.wait_for('inventory.snapshot',lambda value:value['title']=='EnsWright Market',player='EnsHookBot')
            bots.call('inventory.click',player='EnsHookBot',slot=13);bots.call('inventory.close',player='EnsHookBot')
            observed=[]
            def complete(value):observed.extend(value);return 'Purchase accepted' in observed and 'Market closed' in observed
            bots.wait_for('player.messages',complete,player='EnsHookBot');row['menu']={'title':menu['title'],'messages':observed};bots.close()
        server.close();receipt=lab.profiler.call('hooks.import',path=str(server.directory/'hooks.jfr'),status=str(server.directory/'hooks-status.json'))
        profile=lab.profiler.get(receipt['profile']);row['coverage']=receipt['coverage'];row['evidence']=lab.profiler.call('evidence',profile=profile['id'])
        assert not receipt['coverage']['partial'],receipt
        states={c['category']:c for c in receipt['coverage']['categories']}
        for category in ('listener','task','world'):assert states[category]['observed']>0,(category,receipt)
        if args.bots:assert states['packet']['observed']>0,receipt
        lab.profiler.call('export',profile=profile['id'],path=str(out/(spec['version']+'.html')))
        (out/(spec['version']+'-profile.json')).write_text(json.dumps(profile))
        row['passed']=True
    except Exception as error:
        row['error']={'type':type(error).__name__,'message':str(error),'details':getattr(error,'details',None)}
    finally:
        try:lab.close()
        except Exception as error:row['cleanup_error']=str(error);row['passed']=False
    (out/(spec['version']+'.json')).write_text(json.dumps(row,indent=2));results.append(row);print(json.dumps({'version':row['version'],'passed':row['passed'],'error':row.get('error')},default=str),flush=True)
summary={'passed':bool(results) and all(r['passed'] for r in results),'servers':[{'version':r['version'],'passed':r['passed']} for r in results],
         'limits':['This exact bridge/fixture/protocol menu flow only; does not certify arbitrary plugins','No graphical Fabric client or Folia bridge acceptance in this script']}
(out/'result.json').write_text(json.dumps(summary,indent=2));raise SystemExit(not summary['passed'])
