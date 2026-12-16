"""Shared experiment records for execution now and profiling collectors later."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

_PARENT = ContextVar('enswright_parent', default=None)
_SENSITIVE = {'token','password','authorization','secret','accesstoken','apikey','api_key','client_secret'}


def scrub(value):
    if isinstance(value,dict):return {k:'[redacted]' if str(k).casefold() in _SENSITIVE else scrub(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [scrub(v) for v in value]
    return value


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


class Timeline:
    def __init__(self,path,experiment=None,max_events=100000):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.experiment=experiment or uuid.uuid4().hex
        self.limit=max_events;self.lock=threading.RLock()
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, id TEXT UNIQUE, experiment TEXT, kind TEXT, wall_ns INTEGER, mono_ns INTEGER, parent TEXT, payload TEXT, digest TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS event_kind ON events(kind,seq)')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()
    def emit(self,kind,payload,*,parent=None,evidence='observed'):
        if evidence not in ('observed','inferred','asserted'):raise ValueError('Invalid evidence category')
        body=canonical({'evidence':evidence,'data':scrub(payload)})
        if len(body.encode())>1024*1024:raise ValueError('Timeline event exceeds 1MiB')
        event={'id':uuid.uuid4().hex,'experiment':self.experiment,'kind':kind,'wall_ns':time.time_ns(),
               'mono_ns':time.monotonic_ns(),'parent':parent or _PARENT.get(),'payload':json.loads(body)}
        with self.lock,self.connect() as db:
            if db.execute('SELECT count(*) FROM events').fetchone()[0]>=self.limit:raise ValueError('Timeline event budget reached')
            cursor=db.execute('INSERT INTO events(id,experiment,kind,wall_ns,mono_ns,parent,payload,digest) VALUES(?,?,?,?,?,?,?,?)',
                (event['id'],event['experiment'],kind,event['wall_ns'],event['mono_ns'],event['parent'],body,hashlib.sha256(body.encode()).hexdigest()))
            event['seq']=cursor.lastrowid
        return event
    def query(self,*,kind=None,after=0,limit=1000):
        if not 1<=limit<=10000:raise ValueError('Query limit must be 1..10000')
        with self.connect() as db:
            db.row_factory=sqlite3.Row
            rows=db.execute('SELECT * FROM events WHERE seq>?'+(' AND kind=?' if kind else '')+' ORDER BY seq LIMIT ?',
                            (after,kind,limit) if kind else (after,limit)).fetchall()
        result=[]
        for row in rows:
            item=dict(row)
            if hashlib.sha256(item['payload'].encode()).hexdigest()!=item.pop('digest'):raise ValueError('Timeline payload checksum mismatch')
            item['payload']=json.loads(item['payload']);result.append(item)
        return result
    @contextmanager
    def span(self,name,**metadata):
        event=self.emit('span.begin',{'name':name,**metadata});token=_PARENT.set(event['id']);start=time.monotonic_ns()
        try:yield event['id']
        except BaseException as exc:
            self.emit('span.end',{'name':name,'ok':False,'error':type(exc).__name__,'elapsed_ns':time.monotonic_ns()-start});raise
        else:self.emit('span.end',{'name':name,'ok':True,'elapsed_ns':time.monotonic_ns()-start})
        finally:_PARENT.reset(token)
    def export(self,path):
        with Path(path).open('w') as stream:
            after=0
            while rows:=self.query(after=after,limit=10000):
                for row in rows:stream.write(canonical(row)+'\n')
                after=rows[-1]['seq']
        return str(Path(path).resolve())


class CollectorRegistry:
    """Units, provenance and timing are mandatory. No synthetic MSPT conversion."""
    def __init__(self,timeline):self.timeline=timeline;self.collectors={}
    def register(self,name,collect,*,unit,scope):
        if name in self.collectors or not unit or not scope:raise ValueError('Collector needs unique name, unit and scope')
        self.collectors[name]=(collect,unit,scope)
    def sample(self,names=None):
        rows=[]
        for name in names or self.collectors:
            collect,unit,scope=self.collectors[name]
            start=time.monotonic_ns();value=collect()
            rows.append(self.timeline.emit('metric.sample',{'name':name,'value':value,'unit':unit,'scope':scope,
                                                        'collector_elapsed_ns':time.monotonic_ns()-start}))
        return rows


def experiment_manifest(experiment,*,artifacts=(),seed=None,metadata=None):
    import os
    import platform
    from . import __version__
    hashes=[]
    for value in artifacts:
        path=Path(value).resolve()
        if not path.is_file() or path.is_symlink():raise ValueError('Manifest artifacts must be regular files')
        with path.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        hashes.append({'name':path.name,'sha256':digest,'bytes':path.stat().st_size})
    return {'schema':'enswright.experiment-manifest/v1','experiment':experiment,'enswright':__version__,'seed':seed,
        'environment':{'os':platform.system(),'release':platform.release(),'architecture':platform.machine(),'python':platform.python_version(),'logical_cpus':os.cpu_count()},
        'artifacts':hashes,'metadata':scrub(metadata or {}),
        'clock':{'wall':'unix nanoseconds','duration':'controller monotonic nanoseconds','runtime_clocks':'require explicit synchronization; not assumed identical'},
        'measurement_contract':{'controller_elapsed_ns':'includes transport and instrumentation; not pure method time','metric_samples':'explicit unit, scope and collector cost'},
        'limits':['No full environment-variable dump or implicit credentials capture','Profiler UI and advanced performance analysis are deferred']}
