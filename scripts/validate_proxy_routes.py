#!/usr/bin/env python3
"""Actual proxy->backend login and fixture menu routes. Local offline lab, forwarding=none."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.runtimes import prepare,start
p=argparse.ArgumentParser();p.add_argument('--java8',required=True);p.add_argument('--java21',required=True);p.add_argument('--java25',required=True);p.add_argument('--runs',required=True);p.add_argument('--cache',required=True);p.add_argument('--output',required=True);p.add_argument('--accept-eula',action='store_true');args=p.parse_args()
if not args.accept_eula:raise SystemExit('Explicit EULA acceptance required')
out=Path(args.output);out.mkdir(parents=True,exist_ok=True);rows=[]
for game in ['1.8.8','1.21.11']:
    lab=Lab(Path(args.runs)/game/'lab',args.java8 if game=='1.8.8' else args.java21)
    try:
        legacy=game=='1.8.8';fixture=ROOT/'dist'/('EnsWright-LegacyFixture.jar' if legacy else 'EnsWright-Fixture.jar')
        prepared=prepare('paper',game,args.cache,Path(args.runs)/game/'backend',accept_eula=True,plugins=[fixture])
        backend=start(lab,prepared['manifest'],mode='legacy' if legacy else 'bridge',bridge=ROOT/'dist/EnsWright-PaperBridge.jar',legacy_bridge=ROOT/'dist/EnsWright-LegacyBridge.jar',ready_timeout=180)
        session=lab.sessions[backend['session']]
        for family,version,java,mode in [('velocity','3.4.0-SNAPSHOT',args.java21,'agent'),('bungeecord','latest',args.java21,'agent'),('velocity','4.3.0',args.java25,'native')]:
            ident=family+'-'+version+'-to-'+game;row={'id':ident,'proxy':family,'proxy_version':version,'backend':'paper','game':game,'passed':False,'forwarding':'none'};proxy=None;bots=None
            try:
                config=prepare(family,version,args.cache,Path(args.runs)/game/ident,backends={'lobby':'127.0.0.1:'+str(prepared['runtime']['port'])},allow_experimental=True)
                proxy=start(lab,config['manifest'],mode=mode,java=java,agent=ROOT/'dist/EnsWright-Agent.jar',ready_timeout=120,analysis_java=args.java21)
                bots=lab.bots(ROOT/'bot-runtime/index.mjs');bots.call('bot.create',name='EnsProxyBot',port=config['runtime']['port'],version=game)
                bots.call('player.command',player='EnsProxyBot',command='labmenu');bots.wait_for('inventory.snapshot',lambda value:value['title']=='EnsWright Market',player='EnsProxyBot')
                bots.call('inventory.click',player='EnsProxyBot',slot=13);bots.call('inventory.close',player='EnsProxyBot');messages=[]
                def accepted(values):messages.extend(values);return 'Purchase accepted' in messages and 'Market closed' in messages
                bots.wait_for('player.messages',accepted,player='EnsProxyBot');inventory=session.call('inventory.snapshot',player='EnsProxyBot');assert any(item['material']=='DIAMOND_SWORD' for item in inventory['playerItems'])
                row.update(passed=True,artifact=config['runtime']['artifact'],messages=messages)
            except Exception as error:row['error']={'type':type(error).__name__,'message':str(error),'details':getattr(error,'details',None)}
            finally:
                if bots:bots.close()
                if proxy:lab.profiler.call('process.stop',capture=proxy['capture'])
            (out/(ident+'.json')).write_text(json.dumps(row,indent=2));rows.append(row);print(json.dumps({'id':ident,'passed':row['passed'],'error':row.get('error')}),flush=True)
            session.wait_for('player.list',lambda values:not values,timeout=15)
    finally:lab.close()
summary={'passed':len(rows)==6 and all(r['passed'] for r in rows),'routes':[{'id':r['id'],'passed':r['passed']} for r in rows],
 'limits':['Exact tested proxy builds and backend versions only; not all intermediate game protocols','Local offline forwarding=none; premium auth, UUID forwarding and modern forwarding are not certified','Latest 26.3 protocol actor is unavailable in the bundled library']}
(out/'result.json').write_text(json.dumps(summary,indent=2));raise SystemExit(not summary['passed'])
