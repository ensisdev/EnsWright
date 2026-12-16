"""Portable local viewer and authenticated loopback workspace server."""
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import tempfile
import threading
from urllib.parse import urlsplit,parse_qs,unquote
from .timeline import scrub


def render_view(profile=None,notes=()):
    template=(Path(__file__).parent/'assets/profiler.html').read_text(encoding='utf-8')
    body=json.dumps(scrub({'profile':profile,'notes':notes}),ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    return template.replace('__ENSWRIGHT_EMBEDDED__',body)


def export_view(profile,path,notes=()):
    from .profile import validate
    validate(profile);Path(path).write_text(render_view(profile,notes),encoding='utf-8');return str(Path(path).resolve())


class WorkspaceServer:
    def __init__(self,profiler,port=0):
        self.profiler=profiler;self.token=secrets.token_urlsafe(32)
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def respond(self,status,value,content_type='application/json'):
                data=value.encode('utf-8') if isinstance(value,str) else json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
                self.send_response(status);self.send_header('Content-Type',content_type+'; charset=utf-8');self.send_header('Content-Length',str(len(data)))
                self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers();self.wfile.write(data)
            def authorized(self):
                host=self.headers.get('Host','');allowed={f'127.0.0.1:{owner.port}',f'localhost:{owner.port}'}
                if host not in allowed:return False
                origin=self.headers.get('Origin')
                if origin is not None and origin not in {'http://'+h for h in allowed}:return False
                actual=self.headers.get('Authorization','')
                return secrets.compare_digest(actual,'Bearer '+owner.token)
            def do_GET(self):
                parsed=urlsplit(self.path)
                if parsed.path=='/':self.respond(200,render_view(),'text/html');return
                if not self.authorized():self.respond(401,{'error':'Unauthorized'});return
                try:
                    if parsed.path=='/api/profiles':self.respond(200,owner.profiler.store.list())
                    elif parsed.path.startswith('/api/profile/'):self.respond(200,owner.profiler.store.get(unquote(parsed.path[len('/api/profile/'):])) )
                    elif parsed.path.startswith('/api/notes/'):self.respond(200,owner.profiler.store.notes(unquote(parsed.path[len('/api/notes/'):])) )
                    else:self.respond(404,{'error':'Unknown endpoint'})
                except (ValueError,KeyError) as exc:self.respond(400,{'error':str(exc)})
            def do_POST(self):
                if not self.authorized():self.respond(401,{'error':'Unauthorized'});return
                try:
                    size=int(self.headers.get('Content-Length','-1'))
                    if not 0<=size<=32*1024*1024:self.respond(413,{'error':'Payload exceeds 32MiB'});return
                    data=self.rfile.read(size);parsed=urlsplit(self.path)
                    if parsed.path=='/api/import':
                        kind=parse_qs(parsed.query).get('kind',['auto'])[0]
                        if kind not in ('spark','jfr','auto','canonical','jmh'):raise ValueError('Unknown import kind')
                        if kind=='auto':
                            obj=json.loads(data);kind='jmh' if isinstance(obj,list) else 'canonical' if obj.get('schema')=='enswright.profile/v1' else 'spark'
                        with tempfile.TemporaryDirectory() as tmp:
                            path=Path(tmp)/('upload.'+kind);path.write_bytes(data)
                            result=owner.profiler.call('import',path=str(path),kind=kind)
                        self.respond(200,result)
                    elif parsed.path.startswith('/api/notes/'):
                        note=json.loads(data)
                        if not isinstance(note,dict):raise ValueError('Note must be an object')
                        key=owner.profiler.store.annotate(unquote(parsed.path[len('/api/notes/'):]),note);self.respond(200,{'id':key})
                    else:self.respond(404,{'error':'Unknown endpoint'})
                except Exception as exc:self.respond(400,{'error':str(exc)[:2000]})
        self.server=ThreadingHTTPServer(('127.0.0.1',port),Handler);self.server.daemon_threads=True
        self.port=self.server.server_address[1];self.url=f'http://127.0.0.1:{self.port}/#token={self.token}'
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.closed=False
    def close(self):
        if self.closed:return
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3);self.closed=True
