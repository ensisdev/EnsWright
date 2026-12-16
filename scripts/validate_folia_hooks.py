#!/usr/bin/env python3
"""Agent-only Folia acceptance: never installs the ownership-unaware Paper bridge."""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright import Lab
from enswright.lab import unused_port
from enswright.provision import paperclip_bootstrap
p=argparse.ArgumentParser();p.add_argument('--server',required=True);p.add_argument('--java',default='java');p.add_argument('--runs',required=True);p.add_argument('--output',required=True);p.add_argument('--bootstrap-cache',required=True);p.add_argument('--accept-eula',action='store_true');args=p.parse_args()
if not args.accept_eula:raise SystemExit('Explicit --accept-eula required')
cwd=Path(args.runs).resolve();cwd.mkdir(parents=True,exist_ok=False);out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
port=unused_port();(cwd/'eula.txt').write_text('eula=true\n');(cwd/'server.properties').write_text(f'server-ip=127.0.0.1\nserver-port={port}\nonline-mode=false\nview-distance=3\nsimulation-distance=3\nspawn-protection=0\nlevel-type=minecraft:flat\ngenerator-settings={{"layers":[{{"block":"minecraft:bedrock","height":1}}],"biome":"minecraft:plains"}}\n')
paperclip_bootstrap(args.server,cwd,args.bootstrap_cache)
lab=Lab(cwd/'lab',args.java);result={'passed':False,'scope':'agent-only Folia process; no Paper bridge/RPC/ownership-aware reflection acceptance'}
try:
    profiler=lab.profiler;capture=profiler.call('process.start',agent=str(ROOT/'dist/EnsWright-Agent.jar'),java=args.java,argv=['-Xmx1G','-jar',str(Path(args.server).resolve()),'--nogui'],cwd=str(cwd),categories=['region','world','packet'],stop_command='stop');ident=capture['capture']
    deadline=time.monotonic()+240
    while time.monotonic()<deadline:
        state=profiler.call('process.status',capture=ident)
        if any('Done (' in line for line in state['logs']):break
        if not state['running']:raise RuntimeError(json.dumps(state))
        time.sleep(.25)
    else:raise TimeoutError('Folia did not become ready')
    bots=lab.bots(ROOT/'bot-runtime/index.mjs');bots.call('bot.create',name='EnsFoliaBot',port=port,version='1.21.11');profiler.call('process.send',capture=ident,text='say EnsWright agent-only acceptance');bots.call('player.command',player='EnsFoliaBot',command='help');bots.close()
    profiler.call('process.stop',capture=ident);collected=profiler.call('process.collect',capture=ident)
    result['coverage']=collected['coverage'];result['capture']=ident
    states={c['category']:c for c in collected['coverage']['categories']}
    assert states['region']['observed']>0,collected
    assert states['packet']['observed']>0,collected
    assert not collected['coverage']['partial'],collected
    result['evidence']=profiler.call('evidence',profile=collected['profile']);profiler.call('export',profile=collected['profile'],path=str(out/'folia.html'))
    result['passed']=True
except Exception as error:result['error']={'type':type(error).__name__,'message':str(error)}
finally:
    try:lab.close()
    except Exception as error:result['cleanup_error']=str(error);result['passed']=False
    (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps({'passed':result['passed'],'error':result.get('error')}),flush=True)
raise SystemExit(not result['passed'])
