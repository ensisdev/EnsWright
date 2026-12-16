#!/usr/bin/env python3
"""Opt-in exact-family/version acceptance. No acceptance is inferred from download success."""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.runtimes import prepare,start
from enswright.discovery import inspect_jar
p=argparse.ArgumentParser();p.add_argument('--plan',required=True);p.add_argument('--cache',required=True);p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--java',default='java');p.add_argument('--accept-eula',action='store_true');p.add_argument('--bots',action='store_true');args=p.parse_args()
if not args.accept_eula:raise SystemExit('Explicit --accept-eula required')
cases=json.loads(Path(args.plan).read_text())['cases'];out=Path(args.output);out.mkdir(parents=True,exist_ok=True);rows=[]
for case in cases:
    family,version=case['family'],case['version'];ident=family+'-'+version;directory=Path(args.runs)/ident
    row={'id':ident,'family':family,'version':version,'passed':False,'agent_sha256':inspect_jar(ROOT/'dist/EnsWright-Agent.jar')['sha256']}
    lab=Lab(directory/'lab',args.java)
    try:
        mode=case.get('mode','agent');plugins=[str(ROOT/'dist/EnsWright-Fixture.jar')] if mode=='bridge' else []
        preparation=prepare(family,version,args.cache,directory/'server',accept_eula=True,plugins=plugins,**case.get('options',{}))
        artifact=preparation['runtime']['artifact'];row['artifact']={k:artifact.get(k) for k in ('family','version','build','sha256','integrity','java_recommended','loader','installer')}
        launch=start(lab,preparation['manifest'],agent=str(ROOT/'dist/EnsWright-Agent.jar'),bridge=str(ROOT/'dist/EnsWright-PaperBridge.jar'),mode=mode,ready_timeout=180,analysis_java=args.java)
        row['launch']={k:launch.get(k) for k in ('mode','ready','session','capture')};assert launch['ready']
        if mode=='bridge':
            server=lab.sessions[launch['session']];row['metrics']=server.call('metrics')
            if args.bots:
                bots=lab.bots(ROOT/'bot-runtime/index.mjs');bots.call('bot.create',name='EnsVersionBot',port=preparation['runtime']['port'],version=version)
                bots.call('player.command',player='EnsVersionBot',command='labmenu');menu=bots.wait_for('inventory.snapshot',lambda value:value['title']=='EnsWright Market',player='EnsVersionBot')
                bots.call('inventory.click',player='EnsVersionBot',slot=13);bots.call('inventory.close',player='EnsVersionBot');messages=[]
                def complete(value):messages.extend(value);return 'Purchase accepted' in messages and 'Market closed' in messages
                bots.wait_for('player.messages',complete,player='EnsVersionBot');row['menu']={'title':menu['title'],'messages':messages};bots.close()
            server.close();receipt=lab.profiler.call('hooks.import',path=str(server.directory/'hooks.jfr'),status=str(server.directory/'hooks-status.json'))
        else:
            capture=launch['capture']
            if args.bots and family not in ('velocity','waterfall'):
                bots=lab.bots(ROOT/'bot-runtime/index.mjs');bots.call('bot.create',name='EnsVersionBot',port=preparation['runtime']['port'],version=version);bots.call('player.command',player='EnsVersionBot',command='help');row['bot_connected']=True;bots.close()
            if family=='velocity':lab.profiler.call('process.send',capture=capture,text='velocity info')
            elif family not in ('waterfall',):lab.profiler.call('process.send',capture=capture,text='list')
            lab.profiler.call('process.stop',capture=capture);receipt=lab.profiler.call('process.collect',capture=capture)
        profile=lab.profiler.get(receipt['profile']);row['coverage']=receipt['coverage'];row['profile_sources']=profile['sources'];row['samples']=len(profile['samples']);row['spans']=len(profile['spans']);assert row['samples'] or row['spans']
        if row['coverage'] and row['coverage']['failures']:raise AssertionError('Agent instrumentation failures: '+str(row['coverage']['errors']))
        if mode=='bridge':
            measured={r['category'] for r in row['coverage']['categories'] if r['observed']>0}
            assert {'listener','task','world'}<=measured,measured
            if args.bots:assert 'packet' in measured,measured
        if family=='folia' and row['coverage']:assert any(c['category']=='region' and c['observed']>0 for c in row['coverage']['categories'])
        row['pre_shutdown_checkpoint']=profile.get('pre_shutdown_checkpoint',False);row['passed']=True
    except Exception as error:
        row['error']={'type':type(error).__name__,'message':str(error),'details':getattr(error,'details',None)}
    finally:
        try:lab.close()
        except Exception as error:row['cleanup_error']=str(error);row['passed']=False
    (out/(ident+'.json')).write_text(json.dumps(row,indent=2));rows.append(row)
    print(json.dumps({'id':ident,'passed':row['passed'],'error':row.get('error')},default=str),flush=True)
summary={'schema':'enswright.runtime-acceptance/v1','passed':all(row['passed'] for row in rows),'cases':[{'id':r['id'],'passed':r['passed']} for r in rows],
         'limits':['Exact supplied family/version/build and fixture flow only','Proxy process ready does not prove forwarding/login/backend routing','No modpack or graphical client compatibility is implied','Unmatched category remains unmeasured']}
(out/'result.json').write_text(json.dumps(summary,indent=2));raise SystemExit(not summary['passed'])
