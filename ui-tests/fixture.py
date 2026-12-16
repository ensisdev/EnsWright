import json,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.profiler import Profiler
from enswright.profile import new_profile,frame
with tempfile.TemporaryDirectory() as tmp:
    p=Profiler(tmp);profile=new_profile('Browser acceptance fixture');a=frame(profile,'dev.ens.Menu','open','()V',12);b=frame(profile,'dev.ens.DB','find','()V',20)
    profile['samples']=[{'ts_ms':1000,'thread':'server','metric':'execution-samples','unit':'samples','weight':4,'stack':[a]},{'ts_ms':1010,'thread':'server','metric':'execution-samples','unit':'samples','weight':6,'stack':[a,b]}]
    profile['spans']=[{'start_ms':1000,'duration_ms':5,'kind':'enswright.database.query','thread':'server','stack':[a,b],'attrs':{'operation':'find'}}]
    p.store.put(profile);p.call('export',profile=profile['id'],path=str(Path(tmp)/'offline.html'))
    server=p.call('server.start');print(json.dumps({'url':server['url'],'offline':str(Path(tmp)/'offline.html')}),flush=True)
    try:sys.stdin.readline()
    finally:p.close()
