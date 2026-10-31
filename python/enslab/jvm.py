"""Reproducible JVM defaults; explicit per-experiment options may override locale."""
from pathlib import Path

DEFAULT_JVM_OPTIONS = (
    '-Duser.language=en', '-Duser.country=US', '-Dfile.encoding=UTF-8',
    '-Dstdout.encoding=UTF-8', '-Dstderr.encoding=UTF-8',
    '-Dsun.stdout.encoding=UTF-8', '-Dsun.stderr.encoding=UTF-8',
)


def options(values=()):
    if isinstance(values,str) or not isinstance(values,(list,tuple)) or not all(isinstance(v,str) and v.startswith('-') for v in values):
        raise ValueError('JVM options must be an argument list')
    return tuple(values)


def command(java,*arguments,extra=()):
    return [str(java),*DEFAULT_JVM_OPTIONS,*options(extra),*(str(a) for a in arguments)]


def client_command(argv):
    """Direct java invocations receive defaults; wrapper scripts own their JVM setup."""
    if not argv:raise ValueError('Empty client command')
    name=str(argv[0]).replace('\\','/').rsplit('/',1)[-1].lower()
    return command(argv[0],*argv[1:]) if name in ('java','java.exe','javaw','javaw.exe') else list(argv)
