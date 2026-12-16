#!/usr/bin/env python3
"""Actual Java8 Bukkit bridge + protocol menu acceptance on caller-supplied runtime."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.runtimes import prepare,start
p=argparse.ArgumentParser();p.add_argument('--family',default='paper');p.add_argument('--version',default='1.8.8');p.add_argument('--jar');p.add_argument('--java',required=True);p.add_argument('--cache',required=True);p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--accept-eula',action='store_true');args=p.parse_args()
if not args.accept_eula:raise SystemExit('Explicit EULA acceptance required')
out=Path(args.output);out.mkdir(parents=True,exist_ok=True);lab=Lab(Path(args.runs)/'lab',args.java);result={'family':args.family,'version':args.version,'passed':False,'scope':'legacy bridge and real protocol-menu fixture; not universal Bukkit APIs'}
try:
    extra={'jar':args.jar} if args.jar else {}
    prepared=prepare(args.family,args.version,args.cache,Path(args.runs)/'server',accept_eula=True,plugins=[ROOT/'dist/EnsWright-LegacyFixture.jar'],**extra)
    result['artifact']=prepared['runtime']['artifact']
    launched=start(lab,prepared['manifest'],mode='legacy',legacy_bridge=ROOT/'dist/EnsWright-LegacyBridge.jar',ready_timeout=180)
    server=lab.sessions[launched['session']];result['capabilities']=server.capabilities();bots=lab.bots(ROOT/'bot-runtime/index.mjs')
    bots.call('bot.create',name='EnsLegacyBot',port=prepared['runtime']['port'],version=args.version)
    bots.call('player.command',player='EnsLegacyBot',command='labmenu');menu=bots.wait_for('inventory.snapshot',lambda r:r['title']=='EnsWright Market',player='EnsLegacyBot');server_menu=server.call('inventory.snapshot',player='EnsLegacyBot');assert server_menu['items'][0]['slot']==13,server_menu
    result['click']=bots.call('inventory.click',player='EnsLegacyBot',slot=13,allowUnconfirmed=args.version=='1.16.5');bots.call('inventory.close',player='EnsLegacyBot');messages=[]
    def complete(value):messages.extend(value);return 'Purchase accepted' in messages and 'Market closed' in messages
    bots.wait_for('player.messages',complete,player='EnsLegacyBot')
    inventory=server.call('inventory.snapshot',player='EnsLegacyBot');assert any(i['material']=='DIAMOND_SWORD' for i in inventory['playerItems'])
    result.update(passed=True,menu=server_menu,messages=messages,events=server.call('events'),metrics=server.call('metrics'));bots.close();server.close()
except Exception as error:result['error']={'type':type(error).__name__,'message':str(error),'details':getattr(error,'details',None)}
finally:
    try:lab.close()
    except Exception as error:result.update(passed=False,cleanup_error=str(error))
    (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps({'passed':result['passed'],'error':result.get('error')}),flush=True)
raise SystemExit(not result['passed'])
