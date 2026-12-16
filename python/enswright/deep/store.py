"""Transactional leased work queue. One connection per transaction, fenced completions."""
import contextlib,hashlib,json,math,re,secrets,sqlite3,time
from pathlib import Path

TERMINAL={'passed','failed','error','unsupported','cancelled','blocked'}
def encoded(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False)
def identity(value):return hashlib.sha256(encoded(value).encode()).hexdigest()
def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,100}',value):raise ValueError('Invalid job identifier')
    return value

def resources(value):
    r={'cpu':1,'memory_mb':512,'clients':0,**(value or {})}
    if set(r)-{'cpu','memory_mb','clients'}:raise ValueError('Unknown resource dimension')
    if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or x<0 for x in r.values()) or r['cpu']<=0 or r['memory_mb']<=0:raise ValueError('Resources must be finite and nonnegative, CPU/memory positive')
    return r

class Queue:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True);self.path=self.root/'deep.sqlite'
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, spec TEXT NOT NULL, state TEXT NOT NULL, attempt INTEGER DEFAULT 0, token TEXT, worker TEXT, host TEXT, until REAL, result TEXT, created REAL, updated REAL);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT, kind TEXT, data TEXT, at REAL);
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);''')
    @contextlib.contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=30);db.row_factory=sqlite3.Row;db.execute('PRAGMA journal_mode=WAL');db.execute('BEGIN IMMEDIATE')
        try:yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
    def event(self,db,job,kind,data=None):db.execute('INSERT INTO events(job,kind,data,at) VALUES(?,?,?,?)',(job,kind,encoded(data),time.time()))
    def submit(self,specs):
        if not isinstance(specs,list) or not 1<=len(specs)<=10000:raise ValueError('Need 1..10000 jobs')
        cleaned=[]
        for raw in specs:
            s=dict(raw);identifier(s['id']);s['resources']=resources(s.get('resources'))
            if s.get('kind') not in ('inspect','scenario','workbench','profiler','command','research','minimize','performance','compare','repair'):raise ValueError('Unknown worker kind')
            for key,default,maximum in [('timeout',300,86400),('max_attempts',2,10)]:
                value=s.setdefault(key,default)
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 1<=value<=maximum:raise ValueError('Invalid '+key)
            if not isinstance(s['max_attempts'],int):raise ValueError('max_attempts must be integer')
            deps=s.setdefault('depends',[])
            if not isinstance(deps,list) or len(deps)>1000:raise ValueError('Invalid dependencies')
            for dep in deps:identifier(dep)
            if s['id'] in deps:raise ValueError('Self dependency')
            encoded(s);cleaned.append(s)
        if len({s['id'] for s in cleaned})!=len(cleaned):raise ValueError('Duplicate job ID')
        with self.db() as db:
            existing={r['id']:json.loads(r['spec']) for r in db.execute('SELECT id,spec FROM jobs')};all_specs={**existing,**{s['id']:s for s in cleaned}}
            indegree={key:0 for key in all_specs};children={key:[] for key in all_specs}
            for key,spec in all_specs.items():
                for dep in spec.get('depends',[]):
                    if dep not in all_specs:raise ValueError('Missing dependency '+dep)
                    indegree[key]+=1;children[dep].append(key)
            ready=[key for key,count in indegree.items() if count==0];visited=0
            while ready:
                key=ready.pop();visited+=1
                for child in children[key]:
                    indegree[child]-=1
                    if indegree[child]==0:ready.append(child)
            if visited!=len(all_specs):raise ValueError('Dependency cycle')
            for s in cleaned:
                if s['id'] in existing:
                    if encoded(existing[s['id']])!=encoded(s):raise ValueError('Job ID already has a different specification')
                    continue
                now=time.time();db.execute('INSERT INTO jobs(id,spec,state,created,updated) VALUES(?,?,?,?,?)',(s['id'],encoded(s),'queued',now,now));self.event(db,s['id'],'queued')
        return {'submitted':[s['id'] for s in cleaned]}
    def _recover(self,db,now):
        for row in db.execute("SELECT * FROM jobs WHERE state='running' AND until<?",(now,)).fetchall():
            spec=json.loads(row['spec']);state='queued' if row['attempt']<spec['max_attempts'] else 'error'
            result=encoded({'status':'error','error':{'code':'LEASE_EXPIRED','message':'Worker lease expired'}}) if state=='error' else None
            db.execute('UPDATE jobs SET state=?,token=NULL,result=?,updated=? WHERE id=?',(state,result,now,row['id']));self.event(db,row['id'],'lease-expired',{'next':state})
    def claim(self,worker,*,capacity=None,host='local',labels=(),kinds=None,lease_seconds=30):
        identifier(worker);identifier(host);cap=resources(capacity)
        if not 5<=lease_seconds<=300:raise ValueError('Lease must be 5..300 seconds')
        now=time.time()
        with self.db() as db:
            self._recover(db,now)
            rows=db.execute('SELECT * FROM jobs ORDER BY created,id').fetchall();states={r['id']:r['state'] for r in rows}
            active=[json.loads(r['spec']) for r in rows if r['state']=='running' and r['host']==host]
            used={k:sum(s['resources'][k] for s in active) for k in cap}
            for row in rows:
                if row['state']!='queued':continue
                s=json.loads(row['spec']);deps=[states[d] for d in s['depends']]
                if any(d not in TERMINAL for d in deps):continue
                if not s.get('after_any') and any(d!='passed' for d in deps):
                    db.execute("UPDATE jobs SET state='blocked',updated=? WHERE id=?",(now,row['id']));states[row['id']]='blocked';self.event(db,row['id'],'blocked');continue
                if kinds is not None and s['kind'] not in kinds:continue
                if set(s.get('labels',[]))-set(labels):continue
                if s.get('exclusive') and active or any(x.get('exclusive') for x in active):continue
                if any(used[k]+s['resources'][k]>cap[k] for k in cap):continue
                token=secrets.token_urlsafe(24);attempt=row['attempt']+1
                db.execute("UPDATE jobs SET state='running',attempt=?,token=?,worker=?,host=?,until=?,updated=? WHERE id=?",(attempt,token,worker,host,now+lease_seconds,now,row['id']))
                self.event(db,row['id'],'claimed',{'worker':worker,'host':host,'attempt':attempt})
                return {'id':row['id'],'spec':s,'token':token,'attempt':attempt,'lease_until':now+lease_seconds}
        return None
    def heartbeat(self,job,token,lease_seconds=30):
        if not 5<=lease_seconds<=300:raise ValueError('Invalid lease')
        with self.db() as db:
            changed=db.execute("UPDATE jobs SET until=?,updated=? WHERE id=? AND token=? AND state='running' AND until>=?",(time.time()+lease_seconds,time.time(),job,token,time.time())).rowcount
            return {'accepted':bool(changed)}
    def complete(self,job,token,result):
        state=result.get('status')
        if state not in TERMINAL-{'blocked'}:raise ValueError('Invalid outcome')
        data=encoded(result)
        if len(data.encode())>8*1024*1024:raise ValueError('Result exceeds 8 MiB; save artifacts separately')
        with self.db() as db:
            changed=db.execute("UPDATE jobs SET state=?,result=?,token=NULL,updated=? WHERE id=? AND token=? AND state='running' AND until>=?",(state,data,time.time(),job,token,time.time())).rowcount
            if changed:self.event(db,job,'completed',{'status':state})
            return {'accepted':bool(changed)}
    def cancel(self,job=None):
        with self.db() as db:
            rows=db.execute("SELECT id FROM jobs WHERE state IN ('queued','running')"+(' AND id=?' if job else ''),([job] if job else [])).fetchall()
            for r in rows:db.execute("UPDATE jobs SET state='cancelled',token=NULL,updated=? WHERE id=?",(time.time(),r['id']));self.event(db,r['id'],'cancelled')
            return {'cancelled':[r['id'] for r in rows]}
    def retry(self,job,*,include_failure=False):
        with self.db() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
            allowed={'error','cancelled','unsupported'}|({'failed'} if include_failure else set())
            if row is None or row['state'] not in allowed:raise ValueError('Only explicitly selected terminal failures can be retried')
            spec=json.loads(row['spec'])
            if row['attempt']>=spec['max_attempts']:raise ValueError('Attempt budget exhausted; submit a new explicit job')
            db.execute("UPDATE jobs SET state='queued',token=NULL,result=NULL,updated=? WHERE id=?",(time.time(),job));self.event(db,job,'manual-retry',{'previous':row['state']})
        return {'queued':job}
    def snapshot(self):
        with self.db() as db:
            self._recover(db,time.time());rows=db.execute('SELECT * FROM jobs ORDER BY created,id').fetchall()
        return [{'id':r['id'],'spec':json.loads(r['spec']),'state':r['state'],'attempt':r['attempt'],'worker':r['worker'],'host':r['host'],'result':json.loads(r['result']) if r['result'] else None} for r in rows]
    def events(self,after=0,limit=1000):
        if not isinstance(after,int) or not 1<=limit<=10000:raise ValueError('Invalid event window')
        with self.db() as db:rows=db.execute('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?',(after,limit)).fetchall()
        return [{**dict(r),'data':json.loads(r['data'])} for r in rows]
