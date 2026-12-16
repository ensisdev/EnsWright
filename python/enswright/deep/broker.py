"""Loopback authenticated pull broker. Remote machines connect through an SSH tunnel."""
import base64,hashlib,hmac,json,os,secrets,subprocess,sys,threading,time,urllib.request,uuid
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from .store import identifier
from .io import save

def start(engine,port=0,token=None):
    if not isinstance(port,int) or not 0<=port<=65535:raise ValueError('Invalid port')
    token=token or secrets.token_urlsafe(32)
    if not isinstance(token,str) or len(token)<24:raise ValueError('Broker token must have at least 24 characters')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,status,data):
            body=json.dumps(data,allow_nan=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def auth(self):return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+token)
        def do_GET(self):
            if not self.auth():return self.reply(401,{'error':'Unauthorized'})
            if self.path=='/status':return self.reply(200,{'jobs':engine.queue.snapshot()})
            if self.path=='/report':return self.reply(200,engine.report())
            self.reply(404,{'error':'Not found'})
        def do_POST(self):
            if not self.auth():return self.reply(401,{'error':'Unauthorized'})
            try:
                self.connection.settimeout(10)
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=8*1024*1024:return self.reply(413,{'error':'Body limit'})
                data=json.loads(self.rfile.read(length));self.connection.settimeout(10)
                if self.path=='/claim':value=engine.queue.claim(**data)
                elif self.path=='/heartbeat':value=engine.queue.heartbeat(**data)
                elif self.path=='/complete':value=engine.queue.complete(**data)
                elif self.path=='/artifact':
                    identifier(data['job']);identifier(data['name'])
                    if not engine.queue.heartbeat(data['job'],data['token'])['accepted']:return self.reply(409,{'error':'Stale lease'})
                    content=base64.b64decode(data['content'],validate=True)
                    if len(content)>2*1024*1024:raise ValueError('Artifact limit is 2 MiB')
                    path=engine.root/'remote-artifacts'/data['job']/hashlib.sha256(data['token'].encode()).hexdigest()[:12]/data['name'];path.parent.mkdir(parents=True,exist_ok=True)
                    if sum(p.stat().st_size for p in path.parent.glob('*') if p.is_file())+len(content)>16*1024*1024:raise ValueError('Attempt artifact budget is 16 MiB')
                    path.write_bytes(content);value={'path':str(path.relative_to(engine.root)),'sha256':hashlib.sha256(content).hexdigest()}
                else:return self.reply(404,{'error':'Not found'})
                self.reply(200,value)
            except (ValueError,KeyError,TypeError) as e:self.reply(400,{'error':str(e)})
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.daemon_threads=True
    threading.Thread(target=server.serve_forever,daemon=True).start()
    path=engine.root/'broker-token';path.write_text(token);path.chmod(0o600)
    return server,{'url':'http://127.0.0.1:'+str(server.server_port),'token_file':str(path),'limits':['Loopback only; use authenticated SSH tunnel for remote workers','Workers require matching runtime/plugin files or explicit path_map','No public unauthenticated command endpoint']}

def request(url,token,route,data=None):
    from urllib.parse import urlparse
    parsed=urlparse(url)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.password or parsed.path not in ('','/') or parsed.query or parsed.fragment or parsed.port is None:raise ValueError('Use loopback broker or SSH tunnel')
    url=url.rstrip('/')
    body=json.dumps(data).encode() if data is not None else None
    req=urllib.request.Request(url+route,data=body,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=15) as response:return json.loads(response.read(8*1024*1024))

def translate(value,path_map):
    if isinstance(value,str):
        for source,target in sorted(path_map.items(),key=lambda x:-len(x[0])):
            if value==source or value.startswith(source+'/'):return target+value[len(source):]
        return value
    if isinstance(value,list):return [translate(v,path_map) for v in value]
    if isinstance(value,dict):return {k:translate(v,path_map) for k,v in value.items()}
    return value

def work(url,token,root,*,capacity=None,host='remote',labels=(),path_map=None,max_jobs=100):
    from .engine import LOCAL_KINDS,terminate
    if not isinstance(max_jobs,int) or not 1<=max_jobs<=10000:raise ValueError('Invalid worker budget')
    root=Path(root).resolve();root.mkdir(parents=True,exist_ok=True);done=[]
    for _ in range(max_jobs):
        claim=request(url,token,'/claim',{'worker':'remote-'+uuid.uuid4().hex[:12],'capacity':capacity or {'cpu':1,'memory_mb':1024,'clients':1},'host':host,'labels':list(labels),'kinds':LOCAL_KINDS})
        if not claim:break
        directory=root/claim['id']/str(claim['attempt']);directory.mkdir(parents=True,exist_ok=False);save(directory/'spec.json',translate(claim['spec'],path_map or {}))
        with (directory/'worker.log').open('w') as stream:
            env=dict(os.environ);env['PYTHONPATH']=str(Path(__file__).resolve().parents[2])+os.pathsep+env.get('PYTHONPATH','')
            process=subprocess.Popen([sys.executable,'-m','enswright.deep.worker',str(directory/'spec.json'),str(directory)],stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=os.name!='nt');started=time.monotonic();last=0
            try:
                while process.poll() is None:
                    if time.monotonic()-started>claim['spec']['timeout']:raise TimeoutError('Remote worker deadline')
                    if time.monotonic()-last>2:
                        if not request(url,token,'/heartbeat',{'job':claim['id'],'token':claim['token']})['accepted']:raise InterruptedError('Lease revoked')
                        last=time.monotonic()
                    time.sleep(.1)
                result=json.loads((directory/'result.json').read_text())
            except BaseException as e:
                terminate(process);result={'status':'error','error':{'code':type(e).__name__,'message':str(e)}}
        artifacts=[]
        for path in (directory/'result.json',directory/'worker.log'):
            if path.exists() and path.stat().st_size<=2*1024*1024:
                artifacts.append(request(url,token,'/artifact',{'job':claim['id'],'token':claim['token'],'name':path.name,'content':base64.b64encode(path.read_bytes()).decode()}))
        result.update(remote_artifacts=artifacts,worker_host=host)
        done.append(request(url,token,'/complete',{'job':claim['id'],'token':claim['token'],'result':result}))
    return {'completed':len(done),'receipts':done}
