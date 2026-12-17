"""Evidence-based failure hints; wrappers and version declarations are not root causes."""
import platform
import re
import subprocess
from .jvm import command,DEFAULT_JVM_OPTIONS


def failure_context(error,logs,*,jar=None,backend=None):
    from .discovery import inspect_jar
    tail=list(logs)[-100:]
    context={'original_error':error.as_dict(),'backend':backend,'log_tail':tail,'classification':'unresolved','evidence':[]}
    text='\n'.join([error.code,str(error),str(error.details),*tail])
    for marker,classification in (
        ('UnsupportedClassVersionError','java-bytecode-mismatch'),
        ('NoSuchMethodError','api-or-dependency-linkage'),('NoSuchFieldError','api-or-dependency-linkage'),
        ('AbstractMethodError','api-or-dependency-linkage'),('NoClassDefFoundError','missing-or-incompatible-class'),
        ('ClassNotFoundException','missing-or-incompatible-class'),('UnknownDependencyException','missing-plugin-dependency'),
        ('ACACİA_BOAT','turkish-locale-enum')):
        if marker in text:
            if context['classification']=='unresolved':context['classification']=classification
            context['evidence'].append(marker)
    if jar:
        try:
            info=inspect_jar(jar)
            context['plugin']={k:info.get(k) for k in ('path','sha256','name_hint','api_version_hint','base_class_major_hint')}
        except Exception as exc:context['inspection_error']=str(exc)
    context['runtime_profile']='MockBukkit/Paper API 1.21.4' if backend=='mock' else 'caller-supplied server; inspect profiles for exact family/version/build acceptance'
    context['limits']=['PluginLoadException alone is a wrapper, not proof of an API-version mismatch',
        'api-version and bytecode level do not prove binary API compatibility',
        'Full nested Java cause chain may require runtime stderr or rebuilding the Java bridge']
    return context


def _doctor_assets(cache,version):
    """Remote-asset + client-bridge report for doctor(); never raises."""
    from pathlib import Path
    from .assets_remote import asset_status
    from .fastboot import default_cache,default_dist_jar
    from .provision import BRIDGE_PATTERN,sha256_file
    resolved=default_cache(cache)
    summary={'cache':str(resolved),'version':str(version),'status':'unknown',
             'assets_dir':str(resolved/'assets-remote'/str(version)),
             'bridge':None,'fabric_api':None,
             'fabric_client_ready':False,
             'client_launch_json':str(resolved/'client-launch.json')}
    bridge_info={'version':str(version),'dist_jar':None,'dist_exists':False,
                 'dist_sha256':None,'remote':None,'fabric_client_ready':False}
    try:
        status=asset_status(resolved,version)
        summary.update(status=status['status'],assets_dir=status['assets_dir'],
                       bridge=status['bridge'],fabric_api=status['fabric_api'])
        bridge_info['remote']=status['bridge']
    except Exception as exc:
        summary['error']=str(exc)
    try:
        dist_jar=default_dist_jar(BRIDGE_PATTERN.format(version=version))
        bridge_info['dist_jar']=str(dist_jar)
        bridge_info['dist_exists']=dist_jar.is_file()
        if bridge_info['dist_exists']:bridge_info['dist_sha256']=sha256_file(dist_jar)
    except Exception as exc:
        bridge_info['error']=str(exc)
    try:
        ready=(resolved/'client-launch.json').is_file()
        summary['fabric_client_ready']=ready
        bridge_info['fabric_client_ready']=ready
    except Exception as exc:
        summary['client_launch_error']=str(exc);bridge_info['error']=str(exc)
    return summary,bridge_info


def doctor(java='java',plugins=(),*,cache=None,version='1.21.4'):
    from .discovery import inspect_jar
    argv=command(java,'-version')
    try:
        result=subprocess.run(argv,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=15)
        text=result.stderr+'\n'+result.stdout
        match=re.search(r'\bversion\s+"(\d+)(?:\.(\d+))?',text)
        major=int(match[2]) if match and match[1]=='1' else int(match[1]) if match else None
        java_info={'argv':argv,'major':major,'exit_code':result.returncode,'output':text[-4000:]}
    except (OSError,subprocess.TimeoutExpired) as exc:
        major=None;java_info={'argv':argv,'error':str(exc)}
    inspected=[inspect_jar(p) for p in plugins]
    hints=[{k:i.get(k) for k in ('path','sha256','name_hint','api_version_hint','base_class_major_hint','folia_supported_hint')} for i in inspected]
    assets_info,client_bridge_info=_doctor_assets(cache,version)
    return {'schema':'enswright.doctor/v1','passed':major is not None and major>=21,'platform':platform.system(),
        'java':java_info,'jvm_defaults':list(DEFAULT_JVM_OPTIONS),'process_encoding':'UTF-8; strict RPC stdout, replacement decoding for diagnostic logs',
        'plugins':hints,'assets':assets_info,'client_bridge':client_bridge_info,'verified_profile':'See profiles and verification/v0.7/servers for exact builds; graphical Fabric remains historical 1.21.4','mock_profile':'MockBukkit 4.39.0 / Paper API 1.21.4',
        'limits':['passed grades the Java >=21 requirement only; this is not plugin compatibility acceptance',
                  'Runtime family/version/build acceptance is explicit in profiles; doctor does not certify plugin compatibility',
                  'Folia/Canvas region scheduling compatibility is not supplied by the Paper bridge']}
