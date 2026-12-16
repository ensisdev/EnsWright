"""Explicit OCI container execution. Never silently falls back to a host process."""
from pathlib import Path
import shutil
from .errors import CapabilityError
from .experiments import command


def container_command(image,argv,workspace,*,engine='docker',memory='1g',cpus=2,network='none',read_only=True):
    import re
    if engine not in ('docker','podman'):raise ValueError('Supported engines: docker, podman')
    if not image or image.startswith('-') or not isinstance(argv,list) or not argv or not all(isinstance(v,str) for v in argv):raise ValueError('Image and argument array required')
    workspace=Path(workspace).resolve()
    if not workspace.is_dir() or ',' in str(workspace):raise ValueError('Workspace must exist and must not contain a comma')
    if not re.fullmatch(r'[1-9][0-9]*[kKmMgG]',memory) or not 0<cpus<=64:raise ValueError('Invalid resource limits')
    if network not in ('none','bridge'):raise ValueError('Use none or explicit isolated bridge networking')
    result=[engine,'run','--rm','--init','--cap-drop=ALL','--security-opt=no-new-privileges','--pids-limit=256',
            '--memory',memory,'--cpus',str(cpus),'--network',network,'--mount',f'type=bind,src={workspace},dst=/work',
            '--workdir','/work','--tmpfs','/tmp:rw,nosuid,nodev,size=128m']
    if read_only:result+=['--read-only']
    result+=[image,*argv];return result


def run_isolated(image,argv,workspace,log,*,timeout=180,**options):
    engine=options.get('engine','docker')
    if shutil.which(engine) is None:raise CapabilityError('ISOLATION_UNAVAILABLE',f'{engine} is not installed; host fallback is disabled')
    cmd=container_command(image,argv,workspace,**options)
    import subprocess
    import uuid
    name='enswright-'+uuid.uuid4().hex
    cmd[2:2]=['--name',name]
    try:return command(cmd,workspace,log,timeout)
    finally:
        cleanup=subprocess.run([engine,'rm','-f',name],capture_output=True,text=True,timeout=20)
        if cleanup.returncode and 'No such container' not in cleanup.stderr and 'no container' not in cleanup.stderr.lower():
            from .errors import LabError
            raise LabError('CONTAINER_CLEANUP_FAILED','Could not confirm removal of '+name,{'stderr':cleanup.stderr[-2000:]})
