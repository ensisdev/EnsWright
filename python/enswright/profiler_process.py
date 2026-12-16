"""Owned bridge-free JVM capture for supplied server/client/application launches."""
import json,os,time,uuid
from pathlib import Path
from .lab import OwnedProcess
from .jvm import command
from .hooks import launch_plan,read_status,coverage,attach_status,snapshot_agent,select_recording
from .errors import LabError

class ProcessCapture:
    before_sessions=True
    def __init__(self,profiler,*,agent,argv,cwd,categories,max_events=200000,trace_prefix=None,java='java',stop_command=None,environment=None):
        if not isinstance(argv,list) or not argv or not all(isinstance(x,str) and '\x00' not in x for x in argv):raise ValueError('argv must be a nonempty JVM/program argument list')
        if any(x.startswith(('-Denswright.','-javaagent:')) for x in argv):raise ValueError('Agent-owned JVM flags must come from the hook plan')
        if stop_command is not None and (not isinstance(stop_command,str) or '\n' in stop_command or '\r' in stop_command or len(stop_command)>4096):raise ValueError('Invalid stop command')
        cwd=Path(cwd).resolve()
        if not cwd.is_dir():raise ValueError('Working directory must exist')
        if environment is not None and (not isinstance(environment,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in environment.items())):raise ValueError('Environment must be a string mapping')
        self.profiler=profiler;self.id=uuid.uuid4().hex;self.directory=profiler.root/'processes'/self.id
        self.directory.mkdir(parents=True);self.plan=launch_plan(agent,self.directory,categories=categories,max_events=max_events,trace_prefix=trace_prefix)
        self.java=java;self.stop_command=stop_command;self.closed=False;self.profile_id=None
        jfr_tmp=self.directory/'tmp';jfr_tmp.mkdir(exist_ok=True)
        env=dict(os.environ,**(environment or {}))
        env.setdefault('TEMP',str(jfr_tmp));env.setdefault('TMP',str(jfr_tmp))
        env['TEMP']=str(jfr_tmp);env['TMP']=str(jfr_tmp)
        self.owner=OwnedProcess(command(java,*argv,extra=self.plan['jvm_options']),cwd,env,log_path=self.directory/'process.log')
        # No argv/environment dump: launch args may contain credentials.
        (self.directory/'launch.json').write_text(json.dumps({'id':self.id,'categories':list(categories),'agent':str(Path(agent).resolve()),'cwd':str(cwd),'pid':self.owner.process.pid,'started_ms':time.time()*1000,'limits':['No bridge/RPC or Minecraft version certification; supplied launch owns EULA/account prerequisites']},indent=2))
    def status(self):
        path=self.directory/'hooks-status.json'
        return {'capture':self.id,'pid':self.owner.process.pid,'running':self.owner.process.poll() is None,'exit_code':self.owner.process.poll(),
                'directory':str(self.directory),'profile':self.profile_id,'coverage':coverage(read_status(path)) if path.exists() else None,
                'snapshot':getattr(self,'snapshot',None),'logs':list(self.owner.log)[-100:]}
    def send(self,text):
        if not isinstance(text,str) or not text or len(text)>4096 or any(x in text for x in ('\r','\n','\x00')):raise ValueError('Send one bounded console line')
        if self.owner.process.poll() is not None:raise LabError('PROCESS_EXITED','Capture process already exited')
        self.owner.process.stdin.write(text+'\n');self.owner.process.stdin.flush();return {'sent':True}
    def close(self):
        if not self.closed:
            if self.owner.process.poll() is None:
                try:self.snapshot=snapshot_agent(self.directory)
                except Exception as error:self.snapshot={'snapshot':False,'error':str(error)}
            self.owner.stop(graceful=self.stop_command,timeout=20);self.closed=True
        return self.status()
    def collect(self):
        if self.profile_id:return {'capture':self.id,'profile':self.profile_id,'coverage':self.profiler.get(self.profile_id)['hook_coverage']}
        if self.owner.process.poll() is None:raise LabError('PROCESS_RUNNING','Stop or await JVM completion before importing its final recording')
        jfr,checkpoint=select_recording(self.directory/'hooks.jfr');status=self.directory/'hooks-status.json'
        if not jfr.is_file() or not status.is_file():raise LabError('CAPTURE_INCOMPLETE','Process did not produce both JFR and hook status; inspect exit code/logs')
        from .profile import from_jfr
        p=attach_status(from_jfr(jfr,java=self.java),status);p['name']='Automatic hooks · '+self.id[:8];p['pre_shutdown_checkpoint']=checkpoint
        if checkpoint:p['warnings'].append('Exit recording unavailable; using explicit pre-shutdown checkpoint, excluding later events')
        if self.owner.process.returncode!=0:p['complete']=False;p['warnings'].append('Captured JVM exited with code '+str(self.owner.process.returncode))
        self.profile_id=self.profiler.store.put(p);return {'capture':self.id,'profile':self.profile_id,'coverage':p['hook_coverage']}


class NativeCapture:
    """JDK-owned sampling capture without Byte Buddy or Minecraft-specific hooks."""
    before_sessions=True
    def __init__(self,profiler,*,argv,cwd,java='java',stop_command=None,environment=None,analysis_java='java'):
        if not isinstance(argv,list) or not argv or not all(isinstance(x,str) and '\x00' not in x for x in argv):raise ValueError('Invalid native JVM argv')
        if any(x.startswith('-XX:StartFlightRecording') for x in argv):raise ValueError('Native capture owns its recording arguments')
        cwd=Path(cwd).resolve()
        if not cwd.is_dir():raise ValueError('Working directory must exist')
        if stop_command is not None and (not isinstance(stop_command,str) or any(x in stop_command for x in ('\n','\r','\x00')) or len(stop_command)>4096):raise ValueError('Invalid native stop command')
        self.profiler=profiler;self.id=uuid.uuid4().hex;self.directory=profiler.root/'processes'/self.id;self.directory.mkdir(parents=True)
        if ',' in str(self.directory):raise ValueError('Native JFR output path cannot contain commas')
        self.java=java;self.analysis_java=analysis_java;self.stop_command=stop_command;self.closed=False;self.profile_id=None
        jfr_tmp=self.directory/'tmp';jfr_tmp.mkdir(exist_ok=True)
        env=dict(os.environ,**(environment or {}));env['TEMP']=str(jfr_tmp);env['TMP']=str(jfr_tmp)
        flag=f'-XX:StartFlightRecording=name=EnsWright,settings=profile,dumponexit=true,maxsize=64M,maxage=5m,filename={self.directory}/native.jfr'
        self.owner=OwnedProcess(command(java,*argv,extra=[flag]),cwd,env,log_path=self.directory/'process.log')
    def status(self):
        return {'capture':self.id,'pid':self.owner.process.pid,'running':self.owner.process.poll() is None,'exit_code':self.owner.process.poll(),'directory':str(self.directory),'profile':self.profile_id,'coverage':None,'mode':'native-jfr','snapshot':getattr(self,'snapshot',None),'logs':list(self.owner.log)[-100:]}
    def send(self,text):
        return ProcessCapture.send(self,text)
    def close(self):
        if not self.closed:
            if self.owner.process.poll() is None:
                # JDK attach may be unavailable on a restricted host; retain the exit dump path.
                import subprocess
                try:
                    target=self.directory/'native-checkpoint.jfr'
                    result=subprocess.run([str(self.java),'-m','jdk.jcmd/sun.tools.jcmd.JCmd',str(self.owner.process.pid),'JFR.dump','name=EnsWright','filename='+str(target)],capture_output=True,text=True,encoding='utf-8',timeout=10)
                    self.snapshot={'snapshot':result.returncode==0 and target.exists(),'exit_code':result.returncode}
                except (OSError,subprocess.TimeoutExpired) as error:self.snapshot={'snapshot':False,'error':str(error)}
            self.owner.stop(graceful=self.stop_command,timeout=20);self.closed=True
        return self.status()
    def collect(self):
        if self.profile_id:return {'capture':self.id,'profile':self.profile_id,'coverage':None,'mode':'native-jfr'}
        if self.owner.process.poll() is None:raise LabError('PROCESS_RUNNING','Wait for native JVM termination before collection')
        from .profile import from_jfr
        path=self.directory/'native.jfr';checkpoint=False
        if not path.exists() or path.stat().st_size<4:path=self.directory/'native-checkpoint.jfr';checkpoint=True
        p=from_jfr(path,java=self.analysis_java);p['name']='Native JFR · '+self.id[:8];p['pre_shutdown_checkpoint']=checkpoint;p['native_capture']={'custom_hooks':False,'rolling_retention':'64MiB/5min','pre_shutdown_checkpoint':checkpoint}
        p['warnings'].append('Native JDK sampling only; no plugin/packet/region hook coverage is inferred')
        if checkpoint:p['warnings'].append('Using pre-shutdown native checkpoint; later events are excluded')
        if self.owner.process.returncode!=0:p['complete']=False;p['warnings'].append('JVM exit code '+str(self.owner.process.returncode))
        self.profile_id=self.profiler.store.put(p);return {'capture':self.id,'profile':self.profile_id,'coverage':None,'mode':'native-jfr'}


class ConsoleCapture:
    """Java 8 compatible process control. No measurements or synthetic profile are invented."""
    before_sessions=True
    def __init__(self,profiler,*,argv,cwd,java='java',stop_command=None,environment=None):
        if not isinstance(argv,list) or not argv or not all(isinstance(x,str) and '\x00' not in x for x in argv):raise ValueError('Invalid console JVM argv')
        if stop_command is not None and (not isinstance(stop_command,str) or any(x in stop_command for x in ('\n','\r','\x00'))):raise ValueError('Invalid stop command')
        cwd=Path(cwd).resolve()
        if not cwd.is_dir():raise ValueError('Working directory does not exist')
        self.id=uuid.uuid4().hex;self.directory=profiler.root/'processes'/self.id;self.directory.mkdir(parents=True);self.closed=False;self.stop_command=stop_command
        self.owner=OwnedProcess(command(java,*argv),cwd,dict(os.environ,**(environment or {})),log_path=self.directory/'process.log')
    def status(self):
        return {'capture':self.id,'running':self.owner.process.poll() is None,'exit_code':self.owner.process.poll(),'directory':str(self.directory),'profile':None,'coverage':None,'mode':'console-only','measurements_available':False,'logs':list(self.owner.log)[-100:]}
    def send(self,text):return ProcessCapture.send(self,text)
    def close(self):
        if not self.closed:self.owner.stop(graceful=self.stop_command,timeout=20);self.closed=True
        return self.status()
    def collect(self):
        if self.owner.process.poll() is None:raise LabError('PROCESS_RUNNING','Wait for process termination')
        return {**self.status(),'limits':['Console control only; no JFR/agent measurements were collected']}
