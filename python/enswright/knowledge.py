"""Persistent regression cases, observed coverage and transportable reproduction packs."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import zipfile
from .timeline import canonical,scrub


class CaseBook:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:db.execute('CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,title TEXT,tags TEXT,body TEXT)')
    def add(self,title,scenario,*,tags=(),evidence=None):
        body=canonical(scrub({'scenario':scenario,'evidence':evidence or {}}));identity=hashlib.sha256(body.encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:db.execute('INSERT OR IGNORE INTO cases VALUES(?,?,?,?)',(identity,title,canonical(sorted(set(tags))),body))
        return identity
    def search(self,*,tags=(),text='',limit=20):
        if not 1<=limit<=1000:raise ValueError('Invalid case query limit')
        with closing(sqlite3.connect(self.path)) as db:rows=db.execute('SELECT * FROM cases ORDER BY id LIMIT 10000').fetchall()
        result=[]
        for ident,title,stored,body in rows:
            case_tags=json.loads(stored)
            if set(tags)<=set(case_tags) and text.lower() in (title+' '+body).lower():result.append({'id':ident,'title':title,'tags':case_tags,**json.loads(body)})
            if len(result)>=limit:break
        return result


def coverage(features,observations):
    """features explicitly map identifiers to methods or event kinds; no inferred line coverage."""
    observed=set()
    for row in observations:
        if row.get('method'):observed.add(row['method'])
        if row.get('type'):observed.add(row['type'])
        if row.get('class') and row.get('method'):observed.add(row['class']+'.'+row['method'])
    rows=[]
    for feature in features:
        required=set(feature.get('observations',[]))
        rows.append({'id':feature['id'],'status':'unmapped' if not required else 'observed' if required<=observed else 'unobserved',
                     'missing':sorted(required-observed)})
    eligible=[r for r in rows if r['status']!='unmapped']
    return {'schema':'enswright.coverage/v1','features':rows,'ratio':sum(r['status']=='observed' for r in eligible)/len(eligible) if eligible else None,
            'limits':['Observed operation/event/method coverage, not branch coverage or correctness proof']}


def reproduction_pack(output,*,scenario,files=(),metadata=None,max_bytes=128*1024*1024):
    output=Path(output).resolve()
    if output.exists():raise ValueError('Use a new reproduction archive')
    artifacts=[];total=0
    for source in files:
        path=Path(source)
        if path.is_symlink() or not path.is_file():raise ValueError('Reproduction files must be regular files')
        total+=path.stat().st_size
        if total>max_bytes:raise ValueError('Reproduction byte budget exceeded')
        name=f'artifacts/{len(artifacts):03d}-{path.name}'
        with path.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        artifacts.append({'source':path,'name':name,'sha256':digest,'bytes':path.stat().st_size})
    manifest={'schema':'enswright.reproduction/v1','scenario':scrub(scenario),'metadata':scrub(metadata or {}),
              'artifacts':[{k:v for k,v in a.items() if k!='source'} for a in artifacts],
              'limits':['Only explicitly supplied files are included','Game/server binaries and third-party licenses must be handled by the caller','Replay needs a compatible backend and clean initial fixture']}
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('reproduction.json',json.dumps(manifest,indent=2));archive.writestr('scenario.json',json.dumps(scrub(scenario),indent=2))
        for artifact in artifacts:archive.write(artifact['source'],artifact['name'])
    return {'path':str(output),'manifest':manifest}


def verify_reproduction(path):
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist();names=[e.filename for e in entries]
        if len(entries)>10000 or len(set(names))!=len(names) or sum(e.file_size for e in entries)>128*1024*1024:
            raise ValueError('Reproduction archive bounds or unique-name constraint failed')
        if archive.getinfo('reproduction.json').file_size>1024*1024:raise ValueError('Reproduction manifest exceeds 1MiB')
        manifest=json.loads(archive.read('reproduction.json'))
        if manifest.get('schema')!='enswright.reproduction/v1':raise ValueError('Invalid reproduction schema')
        for artifact in manifest['artifacts']:
            from pathlib import PurePosixPath
            relative=PurePosixPath(artifact['name'])
            if relative.is_absolute() or '..' in relative.parts or '\\' in artifact['name'] or not artifact['name'].startswith('artifacts/'):
                raise ValueError('Unsafe reproduction artifact path')
            entry=archive.getinfo(artifact['name'])
            if entry.file_size!=artifact['bytes'] or entry.file_size>128*1024*1024:raise ValueError('Reproduction artifact size mismatch')
            if hashlib.sha256(archive.read(entry)).hexdigest()!=artifact['sha256']:raise ValueError('Reproduction artifact hash mismatch')
    return {'passed':True,'manifest':manifest}



def materialize_reproduction(path,destination):
    manifest=verify_reproduction(path)['manifest'];destination=Path(destination).resolve()
    if destination.exists():raise ValueError('Reproduction destination must be new')
    destination.mkdir(parents=True)
    with zipfile.ZipFile(path) as archive:
        for artifact in manifest['artifacts']:
            target=destination/artifact['name'];target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('wb') as output:output.write(archive.read(artifact['name']))
    (destination/'scenario.json').write_text(json.dumps(manifest['scenario'],indent=2))
    return {'directory':str(destination),'scenario':manifest['scenario'],'metadata':manifest['metadata'],'artifacts':manifest['artifacts']}
