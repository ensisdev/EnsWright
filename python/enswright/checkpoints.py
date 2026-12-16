"""Offline filesystem checkpoints, SQLite online backups and owned Paper crash/restart."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import uuid
from .errors import LabError


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def checkpoint(source,output,*,offline=False,session=None,sqlite_files=(),max_bytes=512*1024*1024):
    source,output=Path(source).resolve(),Path(output).resolve()
    if not source.is_dir() or output.is_relative_to(source) or source.is_relative_to(output):raise ValueError('Independent source/output directories required')
    if session is not None:
        if session.owned is not None and session.owned.process.poll() is None:raise LabError('PROCESS_RUNNING','Stop the owned process before filesystem checkpoint')
        offline=True
    if not offline:raise LabError('OFFLINE_REQUIRED','Filesystem snapshots require a stopped fixture; use sqlite_backup for online databases')
    if output.exists():raise ValueError('Checkpoint destination must be new')
    staging=output.parent/(output.name+'.staging-'+uuid.uuid4().hex);staging.mkdir(parents=True)
    records={};total=0;database_paths=set(sqlite_files)
    try:
        for base,dirs,files in os.walk(source):
            for name in dirs:
                if (Path(base)/name).is_symlink():raise ValueError('Checkpoint refuses symlinks')
            for name in sorted(files):
                path=Path(base)/name
                if path.is_symlink() or not path.is_file():raise ValueError('Checkpoint requires regular files')
                relative=path.relative_to(source).as_posix()
                if relative in ('checkpoint.json',):raise ValueError('Reserved checkpoint manifest filename')
                if any(relative==db+suffix for db in database_paths for suffix in ('-wal','-shm')):continue
                total+=path.stat().st_size
                if total>max_bytes:raise ValueError('Checkpoint byte budget exceeded')
                target=staging/relative;target.parent.mkdir(parents=True,exist_ok=True)
                if relative in database_paths:sqlite_backup(path,target)
                else:shutil.copy2(path,target)
                records[relative]={'sha256':sha(target),'bytes':target.stat().st_size}
        if database_paths-records.keys():raise ValueError('Missing declared SQLite database')
        manifest={'schema':'enswright.checkpoint/v1','files':records,'source':str(source),'offline':True}
        (staging/'checkpoint.json').write_text(json.dumps(manifest,indent=2));staging.rename(output)
    finally:
        if staging.exists():shutil.rmtree(staging)
    return {'path':str(output),'files':len(records),'bytes':sum(r['bytes'] for r in records.values())}


def restore(checkpoint_path,destination):
    source=Path(checkpoint_path).resolve();destination=Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(source) or source.is_relative_to(destination):raise ValueError('Restore into a new independent directory')
    manifest=json.loads((source/'checkpoint.json').read_text())
    if manifest.get('schema')!='enswright.checkpoint/v1':raise ValueError('Invalid checkpoint schema')
    for relative,record in manifest['files'].items():
        if Path(relative).is_absolute() or '..' in Path(relative).parts or '\\' in relative:raise ValueError('Unsafe checkpoint manifest path')
        path=(source/relative).resolve()
        if not path.is_relative_to(source) or path.is_symlink() or sha(path)!=record['sha256']:raise ValueError('Checkpoint integrity failure')
    staging=destination.parent/(destination.name+'.restore-'+uuid.uuid4().hex);staging.mkdir(parents=True)
    try:
        for relative in manifest['files']:
            target=staging/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/relative,target)
        staging.rename(destination)
    finally:
        if staging.exists():shutil.rmtree(staging)
    return {'path':str(destination),'files':len(manifest['files'])}


def sqlite_backup(source,destination):
    from contextlib import closing
    source,destination=Path(source).resolve(),Path(destination).resolve()
    if not source.is_file() or destination.exists():raise ValueError('Existing source and new database target required')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as original,closing(sqlite3.connect(destination)) as backup:
        original.backup(backup)
    return {'path':str(destination),'sha256':sha(destination)}


def crash_owned(session):
    if session.owned is None:raise LabError('NOT_OWNED','Crash injection requires an owned process')
    import signal
    process=session.owned.process
    if process.poll() is not None:raise LabError('PROCESS_EXITED','Owned process already exited')
    if os.name=='nt':process.kill()
    else:os.killpg(process.pid,signal.SIGKILL)
    process.wait(timeout=10);session.owned.stop();session.closed=True
    if hasattr(session,'timeline'):session.timeline.emit('fault.process-crash',{'pid':process.pid,'exit_code':process.returncode})
    return {'crashed':True,'exit_code':process.returncode,'directory':str(session.directory)}


def restart_paper(lab,previous,timeout=120):
    if previous.backend!='paper' or previous.owned is None or previous.owned.process.poll() is None:raise LabError('INVALID_RESTART','A stopped owned Paper session is required')
    import secrets
    from .lab import OwnedProcess,Session,unused_port
    from .transport import HttpTransport
    port,token=unused_port(),secrets.token_urlsafe(32)
    argv=previous.owned.process.args
    env={**os.environ,'ENSWRIGHT_PORT':str(port),'ENSWRIGHT_TOKEN':token}
    owner=OwnedProcess(argv,previous.directory,env,log_path=previous.directory/'restart-process.log')
    try:HttpTransport(port,token).wait_ready(owner.process,timeout)
    except BaseException:owner.stop();raise
    session=Session(previous.directory,'paper',HttpTransport(port,token),owner,previous.experiment_id)
    session.id=previous.id+'-restart-'+uuid.uuid4().hex[:8];lab.sessions[session.id]=session
    return session


def crash_consistency(factory,plan,*,restart,oracle):
    session=factory();restarted=None
    try:
        from .scenario import execute
        result=execute(session,plan['before_crash'])
        if not result['passed']:raise LabError('ACTION_FAILED','Pre-crash workload failed',result)
        fault=crash_owned(session);restarted=restart(session)
        observations={name:restarted.call(p['method'],**p.get('params',{})) for name,p in plan['probes'].items()}
        passed=oracle(observations)
        if type(passed)is not bool:raise ValueError('Consistency oracle must return bool')
        return {'schema':'enswright.crash-consistency/v1','passed':passed,'fault':fault,'observations':observations,
                'limits':['Crash occurs at the explicit checkpoint; mid-transaction injection requires a separate timing barrier']}
    finally:
        if restarted:restarted.close()
        session.close()
