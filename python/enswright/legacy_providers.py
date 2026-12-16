"""Official Leaf/Jenkins/Spigot BuildTools providers. No third-party server mirrors."""
import json,os,re,shutil,subprocess,time,urllib.request,zipfile
from pathlib import Path
from .provision import get_json,fetch,USER_AGENT

LEAF='https://api.leafmc.one/v2/projects/leaf'
LEAF_GH='https://api.github.com/repos/Winds-Studio/Leaf/releases?per_page=100'
BUNGEE='https://ci.md-5.net/job/BungeeCord'
BUILDTOOLS='https://hub.spigotmc.org/jenkins/job/BuildTools'

def leaf_versions():
    try:
        return get_json(LEAF)['versions']
    except OSError:
        rels=get_json(LEAF_GH)
        return [r['tag_name'].removeprefix('ver-') for r in rels if r.get('tag_name','').startswith('ver-')]

def revision_versions():
    request=urllib.request.Request('https://hub.spigotmc.org/versions/',headers={'User-Agent':USER_AGENT})
    with urllib.request.urlopen(request,timeout=30) as source:body=source.read(4*1024*1024+1)
    if len(body)>4*1024*1024:raise ValueError('BuildTools revision index exceeds budget')
    values=set(re.findall(r'href=[\"\']([0-9][0-9.]+)\.json',body.decode('utf-8')))
    return sorted(values,key=lambda v:tuple(int(n) for n in v.split('.')))


def leaf_resolve(version,build,cache,allow_experimental):
    try:
        try:
            if build=='latest':
                ids=get_json(f'{LEAF}/versions/{version}')['builds']
                if not ids:raise ValueError('No Leaf builds for requested version')
                build=max(ids)
            meta=get_json(f'{LEAF}/versions/{version}/builds/{build}')
            if meta['version']!=version:raise ValueError('Leaf returned a different game version')
            if meta.get('channel','').lower() not in ('stable','default') and not allow_experimental:raise ValueError('Leaf experimental build requires allow_experimental=True')
            dl=meta['downloads'].get('primary') or meta['downloads'].get('application')
            if not dl:raise ValueError('Leaf did not return a server artifact')
            name=Path(dl['name']).name
            if not re.fullmatch(r'[A-Za-z0-9_.+-]+\.jar',name):raise ValueError('Unsafe Leaf artifact name')
            digest=dl['sha256'];number=meta['build']
            path=fetch(f'{LEAF}/versions/{version}/builds/{number}/downloads/{name}',Path(cache)/'leaf'/name,digest)
            return path,str(number),[{'algorithm':'sha256','expected':digest,'basis':'Leaf provider checksum'}],{'channel':meta.get('channel')}
        except OSError:
            rels=get_json(LEAF_GH)
            rel=next((r for r in rels if r.get('tag_name')==f'ver-{version}' and (allow_experimental or not r.get('prerelease'))),None)
            if rel is None:raise ValueError('No Leaf release for '+version)
            asset=next((a for a in rel.get('assets',[]) if re.fullmatch(rf'leaf-{re.escape(version)}(?:[-.].+)?\.jar',a['name'])),None)
            if not asset:raise ValueError('No Leaf JAR asset for '+version)
            name=Path(asset['name']).name
            digest=(asset.get('digest') or '').removeprefix('sha256:') or None
            number=Path(name).stem.removeprefix(f'leaf-{version}').lstrip('-') or 'release'
            path=fetch(asset['browser_download_url'],Path(cache)/'leaf'/name,digest)
            return path,str(number),[{'algorithm':'sha256','expected':digest,'basis':'Leaf GitHub release digest'}],{'channel':'STABLE'}
    except OSError:
        cached=sorted((Path(cache)/'leaf').glob(f'leaf-{version}*.jar'))
        if not cached:raise
        path=cached[-1];number=path.stem.rsplit('-',1)[-1]
        return path,str(number),[{'algorithm':'sha256','basis':'cached-offline-artifact'}],{'channel':'CACHED'}


def bungee_resolve(build,cache):
    try:
        selector='lastSuccessfulBuild' if build=='latest' else str(build)
        meta=get_json(f'{BUNGEE}/{selector}/api/json?tree=number,artifacts[fileName,relativePath]')
        artifact=next((a for a in meta['artifacts'] if a['fileName']=='BungeeCord.jar'),None)
        if not artifact:raise ValueError('BungeeCord build has no bootstrap JAR')
        relative=artifact['relativePath']
        if not re.fullmatch(r'[A-Za-z0-9_./-]+',relative) or '..' in relative.split('/'):raise ValueError('Unsafe Jenkins artifact path')
        number=meta['number'];path=fetch(f'{BUNGEE}/{number}/artifact/{relative}',Path(cache)/'bungeecord'/f'BungeeCord-{number}.jar')
        return path,str(number),[{'algorithm':'sha256','basis':'locally observed HTTPS Jenkins artifact; upstream digest not provided'}],{'proxy_build_number':number,'version_semantics':'proxy build; not a Minecraft release number'}
    except OSError:
        cached=sorted((Path(cache)/'bungeecord').glob('BungeeCord-*.jar'))
        if not cached:raise
        path=cached[-1];number=path.stem.rsplit('-',1)[-1]
        return path,str(number),[{'algorithm':'sha256','basis':'cached-offline-artifact'}],{'proxy_build_number':number,'version_semantics':'proxy build; not a Minecraft release number'}


def buildtools_plan(family,version,cache,*,java='java',output=None):
    from .runtimes import version_key
    version_key(version)
    if family not in ('spigot','craftbukkit'):raise ValueError('BuildTools target must be spigot or craftbukkit')
    revision=get_json(f'https://hub.spigotmc.org/versions/{version}.json')
    tool_meta=get_json(f'{BUILDTOOLS}/lastSuccessfulBuild/api/json?tree=number')
    number=tool_meta['number'];tool=fetch(f'{BUILDTOOLS}/{number}/artifact/target/BuildTools.jar',Path(cache)/'buildtools'/f'BuildTools-{number}.jar')
    import tempfile
    base_bt=Path(tempfile.gettempdir())/'ew-bt' if output is None and os.name=='nt' else Path(cache)/'buildtools-runs'
    directory=Path(output).resolve() if output else (base_bt/(family[:2]+'-'+version+'-'+str(time.time_ns()%100000))).resolve()
    from .jvm import command
    argv=command(java,'-jar',str(tool.resolve()),'--rev',version,'--compile',family,'--output-dir',str(directory/'output'))
    return {'schema':'enswright.buildtools-plan/v1','family':family,'version':version,'revision':revision,'buildtools_build':number,'tool':str(tool.resolve()),'cwd':str(directory),'argv':argv,
            'limits':['This is a build plan, not a downloaded server','Use the JDK required by this revision; Git and network access are required','No --disable-java-check or --disable-certificate-check is added']}


def buildtools_run(plan,*,timeout=1800,jvm_args=()):
    if plan.get('schema')!='enswright.buildtools-plan/v1':raise ValueError('Unknown BuildTools plan')
    if not 1<=timeout<=3600:raise ValueError('Build timeout must be 1..3600')
    from .jvm import options
    jvm_args=options(jvm_args)
    directory=Path(plan['cwd']);directory.mkdir(parents=True,exist_ok=False);(directory/'output').mkdir()
    if not shutil.which('git'):raise ValueError('BuildTools requires Git on PATH')
    # Checkout the pinned revisions with native Git before BuildTools sees them.
    # This avoids stale current-branch files left by JGit checkouts on virtual filesystems.
    refs=plan.get('revision',{}).get('refs',{})
    with (directory/'git-prepare.log').open('w',encoding='utf-8') as log:
        for repository in ('Bukkit','CraftBukkit','Spigot','BuildData'):
            ref=refs.get(repository)
            if not isinstance(ref,str) or not re.fullmatch('[a-fA-F0-9]{40}',ref):raise ValueError('BuildTools revision has no pinned commit for '+repository)
            target=directory/repository
            subprocess.run(['git','clone','-c','core.longpaths=true','-c','core.autocrlf=false','--no-checkout','https://hub.spigotmc.org/stash/scm/spigot/'+repository.lower()+'.git',str(target)],stdout=log,stderr=subprocess.STDOUT,check=True,timeout=300)
            subprocess.run(['git','-C',str(target),'checkout','--detach',ref],stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
    env=dict(os.environ);gitconfig=directory/'enswright.gitconfig';gitconfig.write_text('[core]\n\tlongpaths = true\n\tautocrlf = false\n\tsafecrlf = false\n',encoding='utf-8');env['GIT_CONFIG_GLOBAL']=str(gitconfig);env['GIT_CONFIG_NOSYSTEM']='1';java=plan['argv'][0]
    if '/' in java or '\\' in java:env['JAVA_HOME']=str(Path(java).resolve().parent.parent)
    # Maven is a child JVM: isolate its repository and explicitly forward proxy settings.
    import xml.etree.ElementTree as ET
    props={x[2:].split('=',1)[0]:x.split('=',1)[1] for x in jvm_args if x.startswith('-D') and '=' in x}
    settings=ET.Element('settings');proxies=ET.SubElement(settings,'proxies')
    host=props.get('https.proxyHost') or props.get('http.proxyHost');port=props.get('https.proxyPort') or props.get('http.proxyPort')
    if host and port:
        proxy=ET.SubElement(proxies,'proxy')
        for key,value in [('id','enswright-build'),('active','true'),('protocol','http'),('host',host),('port',port),('nonProxyHosts','localhost|127.0.0.1')]:ET.SubElement(proxy,key).text=value
    settings_file=directory/'maven-settings.xml';ET.ElementTree(settings).write(settings_file,encoding='utf-8',xml_declaration=True)
    env['MAVEN_ARGS']='-s '+str(settings_file)+' -Dmaven.repo.local='+str(directory/'maven-repository')
    safe_properties=[x for x in jvm_args if x.startswith(('-Dhttps.proxy','-Dhttp.proxy','-Djavax.net.ssl.trustStore=')) and re.fullmatch(r'[A-Za-z0-9_./:=+\\-]+',x)]
    if safe_properties:env['MAVEN_OPTS']=' '.join(safe_properties)
    with (directory/'build.log').open('w',encoding='utf-8') as stream:
        result=subprocess.run([plan['argv'][0],*jvm_args,*plan['argv'][1:]],cwd=directory,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:raise ValueError('BuildTools failed; inspect '+str(directory/'build.log'))
    path=directory/'output'/(plan['family']+'-'+plan['version']+'.jar')
    if not path.is_file():
        matches=list((directory/'output').glob(plan['family']+'-*.jar'))
        if len(matches)!=1:raise ValueError('BuildTools did not produce one unambiguous server JAR')
        path=matches[0]
    if not zipfile.is_zipfile(path):
        # Some old BuildTools revisions copy an intermediate *-remapped.jar over
        # the runnable CraftBukkit artifact. Recover only the exact Maven output.
        candidate=directory/'CraftBukkit'/'target'/('craftbukkit-'+plan['version']+'-R0.1-SNAPSHOT.jar')
        if plan['family']!='craftbukkit' or not zipfile.is_zipfile(candidate):raise ValueError('BuildTools output is not a complete JAR')
        with zipfile.ZipFile(candidate) as jar:
            if b'Main-Class: org.bukkit.craftbukkit.Main' not in jar.read('META-INF/MANIFEST.MF'):raise ValueError('CraftBukkit build has no runnable main class')
        path=path.with_name('craftbukkit-'+plan['version']+'-validated.jar')
        shutil.copy2(candidate,path)
    return path
