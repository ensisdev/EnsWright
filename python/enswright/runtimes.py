"""Version-aware server providers, reproducible manifests and guarded launch routing.
Provider availability, process startup and game/bridge acceptance are distinct facts.
"""
import hashlib,json,os,re,shutil,zipfile
from pathlib import Path
from .errors import LabError
from .provision import get_json,fetch,paperclip_bootstrap

FAMILIES={
 'paper':{'provider':'fill','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task','packet','world']},
 'leaf':{'provider':'leaf','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task','packet','world']},
 'bungeecord':{'provider':'jenkins','content':'plugins','bridge':False,'stop':'end','hooks':['jdbc','cache'],'proxy':True},
 'spigot':{'provider':'buildtools','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task']},
 'craftbukkit':{'provider':'buildtools','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task']},
 'purpur':{'provider':'purpur','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task','packet','world']},
 'folia':{'provider':'fill','content':'plugins','bridge':True,'stop':'stop','hooks':['region','packet']},
 'velocity':{'provider':'fill','content':'plugins','bridge':False,'stop':'shutdown','hooks':['jdbc','cache'],'proxy':True},
 'waterfall':{'provider':'fill','content':'plugins','bridge':False,'stop':'end','hooks':['jdbc'],'proxy':True,'legacy':True},
 'vanilla':{'provider':'mojang','content':None,'bridge':False,'stop':'stop','hooks':['jdbc']},
 'fabric':{'provider':'fabric','content':'mods','bridge':False,'stop':'stop','hooks':['jdbc','cache']},
 **{name:{'provider':'external','content':'plugins','bridge':False,'stop':'stop','hooks':['jdbc','cache']} for name in ('canvas',)},
 'forge':{'provider':'forge','content':'mods','bridge':False,'stop':'stop','hooks':['jdbc','cache'],'installer':True},
 'neoforge':{'provider':'neoforge','content':'mods','bridge':False,'stop':'stop','hooks':['jdbc','cache'],'installer':True},
 'quilt':{'provider':'quilt','content':'mods','bridge':False,'stop':'stop','hooks':['jdbc','cache'],'installer':True},
 'pufferfish':{'provider':'pufferfish','content':'plugins','bridge':True,'stop':'stop','hooks':['listener','task','packet','world']},
 'mohist':{'provider':'mohist','content':'hybrid','bridge':False,'stop':'stop','hooks':['jdbc','cache']},
 'arclight':{'provider':'arclight','content':'hybrid','bridge':False,'stop':'stop','hooks':['jdbc','cache']},
 'spongevanilla':{'provider':'sponge','content':'mods','bridge':False,'stop':'stop','hooks':['jdbc','cache']},
 'custom':{'provider':'external','content':None,'bridge':False,'stop':None,'hooks':['jdbc']}}
ALIASES={'bukkit':'craftbukkit','bungeecords':'bungeecord','leafmc':'leaf','sponge':'spongevanilla','neoforged':'neoforge','minecraftforge':'forge'}
MORE_PROVIDERS=('forge','neoforge','quilt','pufferfish','mohist','arclight','sponge')
SOURCES={'leaf':'https://www.leafmc.one/en/download','jenkins':'https://www.spigotmc.org/wiki/bungeecord/','buildtools':'https://www.spigotmc.org/wiki/buildtools/','fill':'https://docs.papermc.io/misc/downloads-service/','purpur':'https://purpurmc.org/docs/purpur/',
         'mojang':'https://www.minecraft.net/en-us/download/server','fabric':'https://fabricmc.net/use/server/',
         'forge':'https://files.minecraftforge.net/','neoforge':'https://neoforged.net/','quilt':'https://quiltmc.org/en/install/server/',
         'pufferfish':'https://ci.pufferfish.host/','mohist':'https://mohistmc.com/','arclight':'https://github.com/IzzelAliz/Arclight/releases',
         'sponge':'https://spongepowered.org/downloads/spongevanilla'}

def canonical_family(family):
    if not isinstance(family,str):raise ValueError('Runtime family must be text')
    name=family.strip().lower();return ALIASES.get(name,name)


def family_info(family):
    family=canonical_family(family)
    if family not in FAMILIES:raise ValueError('Unknown runtime family: '+str(family))
    return FAMILIES[family]


def version_key(version):
    if not isinstance(version,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,79}',version):raise ValueError('Invalid version identifier')
    return version


def java_policy(family,version):
    family=canonical_family(family)
    if family in ('velocity','waterfall','bungeecord'):return 25 if version.startswith('4.') else 21
    if re.match(r'^2[6-9]\.',version):return 25
    match=re.fullmatch(r'1\.(\d+)(?:\.(\d+))?',version)
    if not match:return 21
    minor,patch=int(match[1]),int(match[2] or 0)
    if minor<=16:return 8
    if minor==17:return 16
    if minor<20 or minor==20 and patch<=4:return 17
    return 21


def catalog():
    return {'schema':'enswright.runtime-catalog/v1','families':{name:{**spec,'source':SOURCES.get(spec['provider']),
       'availability':'live-provider-query' if spec['provider']!='external' else 'caller-supplied-artifacts-and-argv',
       'bukkit_bridge':'candidate-paper-api-only' if spec['bridge'] else 'unsupported',
       'limits':['Hooks are signature-specific; startup is not plugin compatibility acceptance']} for name,spec in FAMILIES.items()},
       'aliases':ALIASES,'actions':['catalog','versions','resolve','prepare','verify','start','matrix','coverage','build.plan','build.run'],
       'limits':['No server/mod/proxy binaries are bundled','External distribution labels do not imply native adapters','Fabric graphical client bridge remains 1.21.4 only','A current provider version list is not an acceptance list']}


def versions(family,*,stable_only=True):
    family=canonical_family(family);spec=family_info(family);provider=spec['provider']
    if provider=='fill':
        data=get_json(f'https://fill.papermc.io/v3/projects/{family}');raw=data['versions']
        values=[v for group in raw.values() for v in group] if isinstance(raw,dict) else raw
    elif provider=='leaf':
        from .legacy_providers import leaf_versions
        values=leaf_versions()
    elif provider=='buildtools':
        from .legacy_providers import revision_versions
        values=revision_versions()
    elif provider=='jenkins':
        data=get_json('https://ci.md-5.net/job/BungeeCord/api/json?tree=builds[number]');values=[str(b['number']) for b in data['builds']]
    elif provider=='purpur':values=get_json('https://api.purpurmc.org/v2/purpur')['versions']
    elif provider=='mojang':values=[r['id'] for r in get_json('https://piston-meta.mojang.com/mc/game/version_manifest_v2.json')['versions'] if not stable_only or r['type']=='release']
    elif provider=='fabric':values=[r['version'] for r in get_json('https://meta.fabricmc.net/v2/versions/game') if not stable_only or r['stable']]
    elif provider in MORE_PROVIDERS:
        from .providers_more import versions as more_versions
        values=more_versions(provider)
    else:return {'family':family,'versions':[],'availability':'external-only','source':None}
    return {'family':family,'versions':values,'availability':'provider-listed-unverified','source':SOURCES[provider],
            'limits':['For Fill/Purpur, stable_only does not filter build channels; resolve enforces the chosen build channel','Version availability does not mean bridge or plugin support']}


def _mojang(version,cache):
    meta=get_json('https://piston-meta.mojang.com/mc/game/version_manifest_v2.json')
    row=next((r for r in meta['versions'] if r['id']==version),None)
    if row is None:raise ValueError('Mojang has no version '+version)
    path=fetch(row['url'],Path(cache)/'metadata'/f'{version}.json',row['sha1'],'sha1')
    info=json.loads(path.read_text());return row,info


def resolve(family,version,cache,*,build='latest',allow_experimental=False,loader=None,installer=None,jar=None,sha256=None,launch_files=None,argv=None,build_java=None,build_timeout=1800,build_jvm_args=()):
    family=canonical_family(family);spec=family_info(family);version_key(version);cache=Path(cache).resolve()
    if not (build=='latest' or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+/-]{0,79}',str(build)) and '..' not in str(build)):raise ValueError('Build must be latest or a plain build identifier')
    if spec['provider'] not in MORE_PROVIDERS and not (str(build).isdigit() or build=='latest') and jar is None and spec['provider']!='external':raise ValueError('Build must be a number or latest')
    provider=spec['provider'];integrity=[];extras={};java=java_policy(family,version)
    if jar is not None and provider!='external':
        path=Path(jar).resolve()
        if sha256 and _sha(path)!=sha256:raise ValueError('Supplied server checksum mismatch')
        integrity=[{'algorithm':'sha256','expected':sha256,'basis':'caller-supplied local artifact'}];extras={'origin':'supplied-local-artifact'}
    elif provider=='leaf':
        from .legacy_providers import leaf_resolve
        path,build,integrity,extras=leaf_resolve(version,build,cache,allow_experimental)
    elif provider=='jenkins':
        from .legacy_providers import bungee_resolve
        path,build,integrity,extras=bungee_resolve(build if version=='latest' else version if build=='latest' else build,cache)
    elif provider=='buildtools':
        cached=sorted((cache/family).glob(f'{family}-{version}*.jar')) if jar is None and build=='latest' else []
        if cached and not build_java:
            path=cached[-1];build=path.stem;integrity=[{'algorithm':'sha256','basis':'cached-buildtools-artifact'}];extras={'channel':'CACHED'}
        else:
            from .legacy_providers import buildtools_plan,buildtools_run
            if not build_java:raise ValueError('Spigot/CraftBukkit require build_java for official BuildTools, or an explicit local jar')
            plan=buildtools_plan(family,version,cache,java=str(Path(build_java).resolve()) if '/' in str(build_java) or '\\' in str(build_java) else build_java)
            built=buildtools_run(plan,timeout=build_timeout,jvm_args=build_jvm_args);build=plan['revision']['name']
            dest=cache/family/f'{family}-{version}.jar';dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(built,dest)
            path=dest;integrity=[{'algorithm':'sha256','basis':'locally built with official BuildTools'}];extras={'buildtools':plan}
    elif provider=='fill':
        try:
            meta=get_json(f'https://fill.papermc.io/v3/projects/{family}/versions/{version}/builds/{build}')
            if meta.get('channel')!='STABLE' and not allow_experimental:raise ValueError('Non-stable provider build requires allow_experimental=True')
            download=meta['downloads']['server:default'];name=Path(download['name']).name
            expected=download['checksums']['sha256'];path=fetch(download['url'],cache/family/name,expected)
            integrity=[{'algorithm':'sha256','expected':expected,'basis':'provider-checksum'}];build=str(meta['id']);extras={'channel':meta.get('channel')}
        except OSError:
            cached=sorted((cache/family).glob(f'{family}-{version}-*.jar'))
            if not cached:raise
            path=cached[-1];build=path.stem.rsplit('-',1)[-1]
            integrity=[{'algorithm':'sha256','basis':'cached-offline-artifact'}];extras={'channel':'CACHED'}
    elif provider=='purpur':
        try:
            meta=get_json(f'https://api.purpurmc.org/v2/purpur/{version}/{build}')
            if meta.get('version')!=version:raise ValueError('Provider returned a different game version')
            build=str(meta['build']);expected=meta.get('md5')
            if not expected:raise ValueError('Purpur did not provide an integrity checksum')
            path=fetch(f'https://api.purpurmc.org/v2/purpur/{version}/{build}/download',cache/family/f'purpur-{version}-{build}.jar',expected,'md5')
            integrity=[{'algorithm':'md5','expected':expected,'basis':'provider-checksum; integrity only, not a cryptographic authenticity proof'}]
        except OSError:
            cached=sorted((cache/family).glob(f'purpur-{version}-*.jar'))
            if not cached:raise
            path=cached[-1];build=path.stem.rsplit('-',1)[-1]
            integrity=[{'algorithm':'sha256','basis':'cached-offline-artifact'}]
    elif provider=='mojang':
        try:
            row,meta=_mojang(version,cache)
            if row['type']!='release' and not allow_experimental:raise ValueError('Snapshot requires allow_experimental=True')
            dl=meta['downloads']['server'];path=fetch(dl['url'],cache/family/f'server-{version}.jar',dl['sha1'],'sha1');build=version
            java=meta.get('javaVersion',{}).get('majorVersion',java);integrity=[{'algorithm':'sha1','expected':dl['sha1'],'basis':'Mojang metadata; legacy integrity hash'}]
        except OSError:
            cached=cache/family/f'server-{version}.jar'
            if not cached.is_file():raise
            path=cached;build=version;integrity=[{'algorithm':'sha1','basis':'cached-offline-artifact'}]
    elif provider in MORE_PROVIDERS and not launch_files and argv is None:
        from .providers_more import resolve as more_resolve
        path,build,integrity,extras=more_resolve(provider,version,build,cache,loader=loader,allow_experimental=allow_experimental)
    elif provider=='fabric':
        try:
            _,game=_mojang(version,cache);java=game.get('javaVersion',{}).get('majorVersion',java)
            if loader is None:loader=next(r['version'] for r in get_json('https://meta.fabricmc.net/v2/versions/loader') if r['stable'])
            if installer is None:installer=next(r['version'] for r in get_json('https://meta.fabricmc.net/v2/versions/installer') if r['stable'])
            version_key(loader);version_key(installer)
            # Check the requested tuple, so an absent game/loader is not silently substituted.
            profile=get_json(f'https://meta.fabricmc.net/v2/versions/loader/{version}/{loader}/server/json')
            if profile.get('inheritsFrom')!=version:raise ValueError('Fabric returned a different game version')
            url=f'https://meta.fabricmc.net/v2/versions/loader/{version}/{loader}/{installer}/server/jar'
            path=fetch(url,cache/family/f'fabric-{version}-{loader}-{installer}.jar');build=f'{loader}+installer.{installer}'
            extras={'loader':loader,'installer':installer,'additional_downloads_on_launch':True,'launcher_source':url}
            integrity=[{'algorithm':'sha256','basis':'locally-observed HTTPS download; no upstream digest supplied by this endpoint'}]
        except OSError:
            cached=sorted((cache/family).glob(f'fabric-{version}-*.jar'))
            if not cached:raise
            path=cached[-1]
            parts=path.stem.removeprefix(f'fabric-{version}-').split('-')
            ldr,inst=parts[0],'-'.join(parts[1:]) if len(parts)>1 else 'cached'
            build=f'{ldr}+installer.{inst}';extras={'loader':ldr,'installer':inst,'additional_downloads_on_launch':True}
            integrity=[{'algorithm':'sha256','basis':'cached-offline-artifact'}]
    else:
        if jar is None and not launch_files:raise ValueError('External runtimes require an explicit local JAR or launch_files')
        if jar:
            path=Path(jar).resolve()
            if not path.is_file():raise ValueError('External JAR does not exist')
            if sha256 and _sha(path)!=sha256:raise ValueError('External JAR checksum mismatch')
        else:path=None
        if argv is not None:_argv(argv)
        extras={'launch_files':launch_files or [],'external_argv':argv,'acceptance':'unverified-external-launch'};build=str(build)
        integrity=[{'algorithm':'sha256','expected':sha256,'basis':'caller-pinned' if sha256 else 'locally-observed'}]
    if path:
        if not zipfile.is_zipfile(path):raise ValueError('Provider result is not a JAR/ZIP')
        observed=_sha(path)
    else:observed=None
    return {'schema':'enswright.runtime-artifact/v1','family':family,'version':version,'build':build,'server_jar':str(path) if path else None,
            'sha256':observed,'java_recommended':java,'integrity':integrity,'provider':provider,'source':SOURCES.get(provider),**extras,
            'limits':['Resolved/downloaded artifact only; this is not a game, bridge or plugin acceptance result']}


def _has_launcher_agent(jar):
    try:
        with zipfile.ZipFile(jar) as z:return b'Launcher-Agent-Class' in z.read('META-INF/MANIFEST.MF')
    except (OSError,KeyError,zipfile.BadZipFile):return False


def _sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def _argv(argv):
    if not isinstance(argv,list) or not argv or not all(isinstance(x,str) and '\x00' not in x for x in argv):raise ValueError('argv must be a nonempty argument list')


def _relative(value):
    value=str(value)
    if '\\' in value or ':' in value or value.startswith('/') or any(x in ('','..','.') for x in value.split('/')):raise ValueError('Unsafe runtime-relative path')
    return Path(value)


MANAGED_PROXY_KEYS={'config-version','bind','online-mode','player-info-forwarding-mode','forwarding-secret-file'}
MANAGED_SERVER_KEYS={'server-ip','server-port','online-mode','level-type','generator-settings'}
def _server_lines(server_options):
    if not server_options:return ''
    if not isinstance(server_options,dict) or len(server_options)>32:raise ValueError('server_options must be a small mapping')
    lines=[]
    for key,value in server_options.items():
        if not isinstance(key,str) or not re.fullmatch(r'[a-z][a-z0-9.-]{0,39}',key) or key in MANAGED_SERVER_KEYS:raise ValueError('Unsupported or managed server option: '+str(key))
        if isinstance(value,bool):lines.append(f'{key}={str(value).lower()}\n')
        elif not isinstance(value,bool) and isinstance(value,int) and (0<=value<=10**9 or (key=='max-tick-time' and value==-1)):lines.append(f'{key}={value}\n')
        # Text values cannot carry line breaks or control characters, so they cannot inject further properties.
        elif isinstance(value,str) and len(value)<=512 and not re.search(r'[\x00-\x1f\x7f]',value):
            lines.append(f'{key}='+value.replace('\\','\\\\').replace(':','\\:').replace('=','\\=')+'\n')
        else:raise ValueError('Server option values must be booleans, integers 0..1e9 or single-line text: '+key)
    return ''.join(lines)
PAPER_LIKE=('paper','purpur','leaf','folia')
def _proxy_lines(proxy_options):
    """Returns (top-level lines, section tables). Velocity nests many settings, e.g. 'advanced.login-ratelimit'."""
    if not proxy_options:return '',''
    if not isinstance(proxy_options,dict) or len(proxy_options)>32:raise ValueError('proxy_options must be a small mapping')
    top=[];sections={}
    for key,value in proxy_options.items():
        if not isinstance(key,str) or not re.fullmatch(r'(?:[a-z][a-z0-9-]{0,19}\.)?[a-z][a-z0-9-]{0,39}',key) or key in MANAGED_PROXY_KEYS:raise ValueError('Unsupported or managed proxy option: '+str(key))
        section,_,name=key.rpartition('.')
        if section in ('servers','forced-hosts'):raise ValueError('Server routing is managed by backends: '+key)
        if isinstance(value,bool):line=f'{name} = {str(value).lower()}\n'
        elif isinstance(value,int) and 0<=value<=10**9:line=f'{name} = {value}\n'
        else:raise ValueError('Proxy option values must be booleans or integers 0..1e9: '+key)
        (sections.setdefault(section,[]) if section else top).append(line)
    return ''.join(top),''.join(f'[{section}]\n'+''.join(lines) for section,lines in sections.items())
def _backend_forwarding(family,forwarding,secret,output,version):
    if forwarding=='none':return
    if family not in PAPER_LIKE:raise ValueError('Backend forwarding templates exist only for Paper-like servers')
    if forwarding=='legacy':(output/'spigot.yml').write_text('settings:\n  bungeecord: true\n',encoding='utf-8')
    else:
        parsed=re.fullmatch(r'(\d+)\.(\d+)(?:\.\d+)?',version)
        minor=(int(parsed[1]),int(parsed[2])) if parsed else (99,0)
        if minor<(1,13):raise ValueError('Velocity modern forwarding needs Paper 1.13+; use legacy forwarding for older backends')
        if minor<(1,19):  # Paper kept proxy settings in paper.yml until the 1.19 configuration split.
            (output/'paper.yml').write_text('settings:\n  velocity-support:\n    enabled: true\n    online-mode: false\n    secret: '+json.dumps(secret)+'\n',encoding='utf-8')
        else:
            (output/'config').mkdir(exist_ok=True)
            (output/'config'/'paper-global.yml').write_text('proxies:\n  velocity:\n    enabled: true\n    online-mode: false\n    secret: '+json.dumps(secret)+'\n',encoding='utf-8')
def prepare(family,version,cache=None,output=None,*,accept_eula=False,plugins=(),mods=(),memory='1G',game_port=None,bootstrap=True,backends=None,forwarding='none',forwarding_secret=None,proxy_options=None,server_options=None,installer_java=None,forced_hosts=None,fast=False,**options):
    from .lab import unused_port
    from .fastboot import default_cache,fast_server_options,link_or_copy,apply_world_template
    cache=default_cache(cache)
    family=canonical_family(family);spec=family_info(family)
    if not spec.get('proxy') and accept_eula is not True:raise LabError('EULA_REQUIRED','Explicit accept_eula=True is required for a prepared game server')
    if not re.fullmatch(r'[1-9][0-9]*[MG]',memory):raise ValueError('Invalid JVM memory size')
    if len(plugins)+len(mods)>128:raise ValueError('Too many plugins/mods')
    if plugins and spec['content'] not in ('plugins','hybrid') or mods and spec['content'] not in ('mods','hybrid'):raise ValueError('This runtime does not load the supplied content type')
    if backends is not None:
        if not spec.get('proxy') or not isinstance(backends,dict) or not 1<=len(backends)<=32:raise ValueError('Backends require a proxy and 1..32 local entries')
        if not all(re.fullmatch(r'[A-Za-z0-9_-]{1,40}',name) and re.fullmatch(r'(?:127\.0\.0\.1|localhost):[0-9]{1,5}',address) and 1<=int(address.rsplit(':',1)[1])<=65535 for name,address in backends.items()):raise ValueError('Backends must be named loopback endpoints')
    if forwarding not in ('none','legacy','modern'):raise ValueError('Forwarding must be none, legacy or modern')
    if forwarding=='modern' and (family not in ('velocity',*PAPER_LIKE)):raise ValueError('Modern forwarding is a Velocity → Paper-like template')
    if forwarding=='modern' and not (isinstance(forwarding_secret,str) and re.fullmatch(r'[A-Za-z0-9_-]{12,128}',forwarding_secret)):raise ValueError('Modern forwarding requires a shared forwarding_secret of 12..128 URL-safe characters')
    if proxy_options and family!='velocity':raise ValueError('proxy_options apply to Velocity only')
    if forced_hosts:
        if family!='velocity' or not isinstance(forced_hosts,dict) or len(forced_hosts)>32:raise ValueError('forced_hosts maps Velocity hostnames to backend names')
        for host,targets in forced_hosts.items():
            if not re.fullmatch(r'[a-z0-9.-]{1,64}',str(host)) or not isinstance(targets,list) or not targets or any(t not in (backends or {}) for t in targets):
                raise ValueError('forced_hosts entries need a lowercase hostname and existing backend names: '+str(host))
    extra_proxy,proxy_tables=_proxy_lines(proxy_options)
    if server_options and spec.get('proxy'):raise ValueError('server_options apply to game servers, not proxies')
    if fast and not spec.get('proxy'):
        merged=dict(fast_server_options(version))
        merged.pop('level-type',None)
        if server_options:merged.update(server_options)
        extra_server=_server_lines(merged)
    else:
        extra_server=_server_lines(server_options)
    artifact=resolve(family,version,cache,**options);output=Path(output).resolve()
    if output.exists():raise ValueError('Preparation output must be a new directory')
    output.mkdir(parents=True);files=[]
    def copy(source,relative):
        rel=_relative(relative);source=Path(source).resolve()
        if not source.is_file():raise ValueError('Missing runtime input '+str(source))
        target=output/rel
        if target.exists():raise ValueError('Duplicate runtime input '+str(rel))
        target.parent.mkdir(parents=True,exist_ok=True)
        if fast:link_or_copy(source,target)
        else:shutil.copy2(source,target)
        files.append({'path':rel.as_posix(),'sha256':_sha(target),'bytes':target.stat().st_size})
    if artifact['server_jar'] and not artifact.get('installer_run'):copy(artifact['server_jar'],'server.jar')
    for name in ('plugins','mods'):
        for i,source in enumerate(plugins if name=='plugins' else mods):copy(source,f'{name}/{i:03d}-{Path(source).name}')
    for entry in artifact.get('launch_files',[]):
        if str(entry['target']) in ('server.jar','server.properties','eula.txt','velocity.toml','config.yml','enswright-runtime.json','modules.yml'):raise ValueError('Launch file collides with managed runtime configuration')
        copy(entry['path'],entry['target'])
    if artifact.get('installer_run'):
        from .providers_more import run_installer
        java_for_installer=installer_java or os.environ.get('ENSWRIGHT_JAVA'+str(artifact['java_recommended'])) or os.environ.get('ENSWRIGHT_JAVA') or 'java'
        argv=[f'-Xmx{memory}',*run_installer(artifact,output,str(java_for_installer))]
    elif artifact.get('external_argv'):
        argv=[x.replace('{runtime}',str(output)) for x in artifact['external_argv']]
    elif artifact['server_jar']:argv=[f'-Xmx{memory}','-jar',str(output/'server.jar'),*([] if spec.get('proxy') else ['--nojline'] if family in ('paper','spigot','craftbukkit','purpur') and java_policy(family,version)<16 else ['nogui' if family=='fabric' else '--nogui'])]
    else:raise ValueError('External launch_files require explicit argv')
    _argv(argv);port=game_port if game_port is not None else unused_port()
    if not isinstance(port,int) or isinstance(port,bool) or not 1<=port<=65535:raise ValueError('Invalid game/proxy port')
    if spec.get('proxy'):
        if family=='velocity':
            entries=backends or {}
            server_lines=''.join(name+' = '+json.dumps(address)+'\n' for name,address in entries.items())
            text=f'config-version = "2.7"\nbind = "127.0.0.1:{port}"\nonline-mode = false\nplayer-info-forwarding-mode = "{forwarding}"\nforwarding-secret-file = "forwarding.secret"\n'+extra_proxy+'[servers]\n'+server_lines+'try = '+json.dumps(list(entries))+'\n[forced-hosts]\n'+''.join(json.dumps(h)+' = '+json.dumps(t)+'\n' for h,t in (forced_hosts or {}).items())+proxy_tables
            (output/'velocity.toml').write_text(text,encoding='utf-8')
            if forwarding=='modern':(output/'forwarding.secret').write_text(forwarding_secret,encoding='utf-8')
        if family in ('waterfall','bungeecord'):
            entries=backends or {'lobby':'127.0.0.1:9'}
            server_lines=''.join('  '+name+':\n    address: '+address+'\n    restricted: false\n' for name,address in entries.items())
            (output/'config.yml').write_text('online_mode: false\nip_forward: '+str(forwarding=='legacy').lower()+'\nservers:\n'+server_lines+f'listeners:\n- host: 127.0.0.1:{port}\n  query_enabled: false\n  priorities: '+json.dumps(list(entries))+'\n  max_players: 16\n',encoding='utf-8')
            (output/'modules.yml').write_text('version: 2\nmodules: []\n',encoding='utf-8')
    else:
        (output/'eula.txt').write_text('eula=true\n',encoding='utf-8')
        _backend_forwarding(family,forwarding,forwarding_secret,output,version)
        (output/'server.properties').write_text(f'server-ip=127.0.0.1\nserver-port={port}\nonline-mode=false\nspawn-protection=0\nview-distance=3\nsimulation-distance=3\nlevel-type={"minecraft:flat" if java_policy(family,version)>=17 else "FLAT"}\ngenerator-settings={{"layers":[{{"block":"minecraft:bedrock","height":1}}],"biome":"minecraft:plains","structures":{{"structures":{{}}}}}}\n'+extra_server,encoding='utf-8')
    if not spec.get('proxy') and re.fullmatch(r'1\.(?:[8-9]|1[0-2])(?:\.\d+)?',version):
        properties=output/'server.properties';text=properties.read_text();text=re.sub(r'generator-settings=.*', 'generator-settings=3;minecraft:bedrock,2*minecraft:dirt,minecraft:grass;1;',text);properties.write_text(text,encoding='utf-8')
    if fast and not spec.get('proxy'):
        apply_world_template(cache,family,version,output)
    if bootstrap and family=='fabric':
        boot=fabric_bootstrap(artifact,output,cache);artifact['additional_downloads_on_launch']=False
    else:boot=paperclip_bootstrap(output/'server.jar',output,Path(cache)/'bootstrap') if bootstrap and artifact['server_jar'] and not artifact.get('installer_run') else {'prepared':bool(artifact.get('installer_run')),'installer':artifact.get('installer_run')}
    # Include generated configuration and prefetched bootstrap bytes in verification.
    recorded={r['path'] for r in files}
    for file in sorted(output.rglob('*')):
        if any(part.startswith('.') and part!='.fabric' for part in file.relative_to(output).parts):continue
        if file.is_file() and file.relative_to(output).as_posix() not in recorded:files.append({'path':file.relative_to(output).as_posix(),'sha256':_sha(file),'bytes':file.stat().st_size})
    manifest={'schema':'enswright.runtime/v1','artifact':artifact,'cwd':str(output),'argv':argv,'port':port,'stop_command':spec['stop'],'accept_eula':bool(accept_eula),'files':files,
              'bootstrap':boot,'default_hooks':spec['hooks'],'launch_state':'prepared-not-started','limits':['Preparation/byte verification is not server readiness or plugin compatibility','A runtime directory is trusted executable input, not a sandbox','Generated localhost/offline settings are for local testing only']}
    path=output/'enswright-runtime.json';path.write_text(json.dumps(manifest,indent=2),encoding='utf-8');return {'manifest':str(path),'runtime':manifest}


def verify(manifest):
    path=Path(manifest).resolve()
    if path.stat().st_size>1024*1024:raise ValueError('Runtime manifest exceeds budget')
    m=json.loads(path.read_text(encoding='utf-8'))
    if m.get('schema')!='enswright.runtime/v1':raise ValueError('Unknown runtime manifest')
    if Path(m['cwd']).resolve()!=path.parent:raise ValueError('Manifest cwd does not match its location; prepare a new runtime after moving')
    _argv(m['argv']);family_info(m['artifact']['family'])
    if len(m['files'])>20000:raise ValueError('Runtime file count exceeds budget')
    seen=set()
    for row in m['files']:
        relative=_relative(row['path']);file=path.parent/relative
        if relative.as_posix() in seen:raise ValueError('Duplicate manifest path')
        seen.add(relative.as_posix())
        if file.is_symlink() or not file.resolve().is_relative_to(path.parent):raise ValueError('Runtime input escapes its directory')
        if not file.is_file() or _sha(file)!=row['sha256']:raise ValueError('Runtime input changed: '+str(relative))
    return {'passed':True,'manifest':str(path),'runtime':m,'limits':['Hashes verify declared inputs; added files and external argv references are not a sandbox','Use a fresh prepared directory after the server changes config/world state']}


def start(lab,manifest,*,agent=None,bridge=None,mode='auto',java=None,ready_timeout=0,allow_java_mismatch=False,java_runtimes=None,legacy_bridge=None,analysis_java=None,fast=False):
    from .diagnostics import doctor
    from .jvm import options as jvm_options
    from .fastboot import fast_jvm_args
    if ready_timeout and not 1<=ready_timeout<=300:raise ValueError('ready_timeout must be 1..300')
    m=verify(manifest)['runtime'];artifact=m['artifact'];family=artifact['family'];spec=family_info(family);java=java or (java_runtimes or {}).get(str(artifact['java_recommended'])) or (java_runtimes or {}).get(artifact['java_recommended']) or os.environ.get('ENSWRIGHT_JAVA'+str(artifact['java_recommended'])) or lab.java
    if fast:
        m['argv']=[*fast_jvm_args(),*m['argv']]
    if '/' in str(java) or '\\' in str(java):java=str(Path(java).resolve())
    major=doctor(java)['java'].get('major');needed=artifact['java_recommended']
    match=re.fullmatch(r'1\.(\d+)(?:\.(\d+))?',artifact['version'])
    maximum=8 if match and int(match[1])<=11 else 16 if match and int(match[1])<=16 else 17 if match and int(match[1])==17 else None
    if spec.get('proxy'):maximum=None
    if not allow_java_mismatch and (major is None or major<needed or maximum is not None and major>maximum):raise LabError('JAVA_VERSION_MISMATCH',f'Runtime Java policy: minimum {needed}, maximum {maximum}; detected {major}; select an explicit versioned Java runtime')
    if major and 9<=major<=16 and not str(m['cwd']).isascii() and _has_launcher_agent(Path(m['cwd'])/'server.jar'):
        # Observed with Paper 1.16.5 on Temurin 16 under a Turkish-named folder: "error loading java agent" and exit.
        raise LabError('NON_ASCII_PATH_JAVA_AGENT',f'Java {major} cannot load this JAR\'s Launcher-Agent-Class from a non-ASCII path ({m["cwd"]}); prepare the runtime under an ASCII-only directory or use Java 8/17+')
    if mode not in ('auto','agent','bridge','native','console','legacy'):raise ValueError('Unknown runtime launch mode')
    # The bundled plugin descriptor uses api-version 1.13 + folia-supported: true; 1.13+ Paper-family/Folia/Spigot/CraftBukkit can load it.
    bridge_candidate=spec['bridge'] and not bool(re.fullmatch(r'1\.(?:[0-9]|1[0-2])(?:\.\d+)?',artifact['version']))
    if mode=='auto':
        from .profiles import bridge_verified
        mode='bridge' if major and major>=17 and major<25 and bridge and bridge_candidate and bridge_verified(family,artifact['version'],artifact.get('build')) else 'legacy' if legacy_bridge and family in ('paper','spigot','craftbukkit','purpur','leaf') else 'console' if major and major<11 else 'native' if major and (major<17 or major>=25) else 'agent'
    if mode=='legacy':
        if not legacy_bridge or family not in ('paper','spigot','craftbukkit','purpur','leaf'):raise ValueError('Legacy bridge requires a single-thread Bukkit server')
        session=legacy_start(lab,m,java,legacy_bridge,ready_timeout or 120)
        return {'mode':'legacy','session':session.id,'directory':str(session.directory),'ready':True,'family':family,'version':artifact['version']}
    if mode=='bridge':
        if not bridge_candidate or not bridge:raise ValueError('Bundled Bukkit/Folia bridge requires a 1.13+ supported family')
        if java!=lab.java:raise ValueError('Bridge launch uses Lab.java; select the desired Java when creating Lab')
        plugins=[str(Path(m['cwd'])/r['path']) for r in m['files'] if r['path'].startswith('plugins/')]
        memory=next((x[4:] for x in m['argv'] if x.startswith('-Xmx')),'1G')
        session=lab.paper(Path(m['cwd'])/'server.jar',bridge,plugins,accept_eula=m['accept_eula'],game_port=m['port'],memory=memory,agent_jar=agent,hooks=spec['hooks'] if agent else (),bootstrap_cache=Path(m['cwd'])/'cache')
        return {'mode':'bridge','session':session.id,'directory':str(session.directory),'ready':True,'family':family,'version':artifact['version'],'limits':['Ready bridge, not arbitrary plugin compatibility acceptance']}
    if mode=='agent' and major and major>=25:raise LabError('AGENT_JAVA_UNVERIFIED','Bundled agent hooks are verified on Java 17/21; choose native mode for Java 25+')
    if mode=='agent' and not agent:raise ValueError('Agent mode requires the explicit EnsWright Agent JAR')
    launch={'java':java,'argv':m['argv'],'cwd':m['cwd'],'stop_command':m['stop_command']}
    launch.update({'console_only':True} if mode=='console' else {'native':True,'analysis_java':analysis_java or 'java'} if mode=='native' else {'agent':agent,'categories':m['default_hooks']})
    result=lab.profiler.call('process.start',**launch)
    result.update(mode=mode,family=family,version=artifact['version'],ready=False)
    if ready_timeout:
        import time
        if not 1<=ready_timeout<=300:raise ValueError('ready_timeout must be 1..300')
        deadline=time.monotonic()+ready_timeout
        try:
            while time.monotonic()<deadline:
                state=lab.profiler.call('process.status',capture=result['capture'])
                if any(('Done (' in line or 'Done!' in line or spec.get('proxy') and ('Listening on' in line or 'Enabled BungeeCord' in line)) for line in state['logs']):result.update(ready=True);break
                if not state['running']:raise LabError('RUNTIME_EXITED','Runtime exited before readiness',state)
                time.sleep(.1)
            else:raise LabError('RUNTIME_READY_TIMEOUT','No recognized ready log line',state)
        except BaseException:
            lab.profiler.call('process.stop',capture=result['capture']);raise
    return result


def matrix(plan,output):
    """Prepare an explicit bounded family/version matrix; never auto-accept a runtime."""
    cases=plan['cases']
    if not isinstance(cases,list) or not 1<=len(cases)<=64:raise ValueError('Matrix needs 1..64 cases')
    output=Path(output).resolve()
    if output.exists():raise ValueError('Matrix output must be new')
    output.mkdir(parents=True);rows=[]
    for i,case in enumerate(cases):
        try:result=prepare(**case,output=output/f'{i:03d}');rows.append({'index':i,'prepared':True,'manifest':result['manifest']})
        except Exception as error:rows.append({'index':i,'prepared':False,'error':{'type':type(error).__name__,'message':str(error)}})
    result={'schema':'enswright.runtime-matrix/v1','passed':all(r['prepared'] for r in rows),'scope':'preparation-only','cases':rows}
    (output/'result.json').write_text(json.dumps(result,indent=2));return result


def fabric_bootstrap(artifact,output,cache):
    """Prepare the official launcher's cache layout from its version-pinned metadata.
    The official executable launcher remains the entry point; no Fabric code is copied.
    """
    version,loader=artifact['version'],artifact['loader'];output=Path(output);cache=Path(cache)
    _,game=_mojang(version,cache);dl=game['downloads']['server']
    server=fetch(dl['url'],cache/'vanilla'/f'server-{version}.jar',dl['sha1'],'sha1')
    directory=output/'.fabric/server';directory.mkdir(parents=True,exist_ok=True);shutil.copy2(server,directory/f'{version}-server.jar')
    profile=get_json(f'https://meta.fabricmc.net/v2/versions/loader/{version}/{loader}/server/json')
    if profile.get('inheritsFrom')!=version:raise ValueError('Fabric bootstrap game mismatch')
    main=profile['mainClass']
    if not re.fullmatch(r'[A-Za-z_$][A-Za-z0-9_$.]*',main):raise ValueError('Invalid Fabric main class')
    classpath=[];libraries=[]
    if not 1<=len(profile['libraries'])<=200:raise ValueError('Fabric library budget exceeded')
    for lib in profile['libraries']:
        parts=lib['name'].split(':')
        if len(parts)!=3 or not all(re.fullmatch(r'[A-Za-z0-9_.+-]+',p) for p in parts):raise ValueError('Unsupported Fabric library coordinate')
        group,artifact_name,number=parts;relative=f'{group.replace(".","/")}/{artifact_name}/{number}/{artifact_name}-{number}.jar'
        digest=lib.get('sha256') or lib.get('sha1');algorithm='sha256' if lib.get('sha256') else 'sha1'
        path=fetch(lib.get('url','https://maven.fabricmc.net/').rstrip('/')+'/'+relative,cache/'fabric-libraries'/relative,digest,algorithm)
        destination=directory/'libraries'/relative;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,destination)
        classpath.append('libraries/'+relative);libraries.append({'coordinate':lib['name'],'sha256':_sha(path),'upstream_checksum':digest})
    # java.util.jar.Manifest continuation lines are byte-counted; generated values are ASCII.
    def header(name,value):
        raw=name+': '+value;lines=[raw[:70]];raw=raw[70:]
        while raw:lines.append(' '+raw[:69]);raw=raw[69:]
        return '\r\n'.join(lines)+'\r\n'
    body=header('Manifest-Version','1.0')+header('Main-Class',main)+header('Class-Path',' '.join(classpath))+'\r\n'
    launch=directory/f'fabric-loader-server-{loader}-minecraft-{version}.jar'
    with zipfile.ZipFile(launch,'w',zipfile.ZIP_DEFLATED) as jar:jar.writestr('META-INF/MANIFEST.MF',body)
    return {'prepared':True,'kind':'fabric-launcher-cache','loader':loader,'libraries':libraries,'limits':['Exact launcher cache contract, verified by real acceptance when available','Mods and Fabric API are separate user-supplied inputs']}


def legacy_start(lab,manifest,java,bridge,timeout):
    from .lab import Session,OwnedProcess,unused_port
    from .transport import HttpTransport
    from .jvm import command
    import secrets
    target=Path(manifest['cwd']);plugins=target/'plugins';plugins.mkdir(exist_ok=True)
    destination=plugins/'000-EnsWright-LegacyBridge.jar'
    if destination.exists():raise ValueError('Legacy bridge target already exists')
    shutil.copy2(Path(bridge).resolve(),destination)
    controller=lab._directory();port=unused_port();token=secrets.token_urlsafe(32)
    owner=OwnedProcess(command(java,*manifest['argv']),target,dict(os.environ,ENSWRIGHT_PORT=str(port),ENSWRIGHT_TOKEN=token),log_path=controller/'process.log')
    session=Session(controller,'legacy',HttpTransport(port,token),owner,lab.experiment_id)
    try:session.transport.wait_ready(owner.process,timeout)
    except BaseException:session.close();raise
    lab.sessions[session.id]=session
    (controller/'environment.json').write_text(json.dumps({'backend':'legacy','runtime':manifest['artifact'],'game_directory':str(target)},indent=2))
    return session


def coverage(min_version='1.8',max_version=None,families=None):
    """All published Mojang release targets in range, with per-family availability facts."""
    families=families or ['purpur','leaf','craftbukkit','paper','spigot','folia','velocity','bungeecord']
    if not isinstance(families,list) or not 1<=len(families)<=32:raise ValueError('Select 1..32 families')
    def key(value):
        version_key(value)
        if not re.fullmatch(r'\d+(?:\.\d+){1,2}',value):raise ValueError('Coverage boundaries must be numeric game releases')
        return tuple([int(n) for n in value.split('.')]+[0]*(3-len(value.split('.'))))
    manifest=get_json('https://piston-meta.mojang.com/mc/game/version_manifest_v2.json');maximum=max_version or manifest['latest']['release']
    lower,upper=key(min_version),key(maximum)
    if upper<lower:raise ValueError('Coverage end precedes its start')
    releases=sorted({r['id'] for r in manifest['versions'] if r['type']=='release' and re.fullmatch(r'\d+(?:\.\d+){1,2}',r['id']) and lower<=key(r['id'])<=upper},key=key)
    actor_path=Path(__file__).parent/'assets/bot_protocols.json';actor_versions=json.loads(actor_path.read_text()) if actor_path.exists() else []
    records=[]
    for requested in families:
        family=canonical_family(requested);spec=family_info(family);provider_error=None
        try:available=versions(family)['versions']
        except Exception as error:available=[];provider_error={'type':type(error).__name__,'message':str(error)}
        for game in releases:
            proxy=bool(spec.get('proxy'));state='proxy-target-unverified' if proxy else 'provider-error' if provider_error else 'buildable-revision-unverified' if spec['provider']=='buildtools' and game in available else 'provider-listed-unverified' if game in available else 'external-artifact-required' if spec['provider']=='external' else 'not-published-by-provider'
            records.append({'requested_family':requested,'family':family,'game_version':game,'availability':state,'java_policy':None if proxy else java_policy(family,game),
                            'proxy_build_versions':available if proxy else None,'provider_error':provider_error,
                            'protocol_bot':'library-listed-unverified' if game in actor_versions else 'not-listed-by-bundled-protocol-library','execution':'available-console-or-native-or-agent','bridge':'modern-candidate' if spec['bridge'] and game.startswith('1.21') else 'legacy-candidate' if family in ('paper','purpur','leaf','spigot','craftbukkit') else 'unsupported',
                            'acceptance':'not-tested-by-coverage-query'})
    return {'schema':'enswright.version-coverage/v1','min_version':min_version,'max_version':maximum,'release_count':len(releases),'families':families,'rows':records,
            'limits':['Availability/buildability is not execution, plugin compatibility or profiling acceptance','A missing fork release is not substituted by a different software/version','Proxy build versions and client/backend game protocols are different axes; target cells require protocol tests','Bukkit is mapped to the CraftBukkit executable; Bukkit API alone is not a server']}
