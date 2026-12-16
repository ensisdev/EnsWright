"""Checksum-verified Paper/Fabric preparation. Game binaries stay in user cache."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import urllib.request
import urllib.error
import time
import uuid
from .errors import LabError

USER_AGENT = "EnsWright/0.11.0 (local Minecraft development laboratory)"


def fetch(url, path, digest=None, algorithm="sha256"):
    path = Path(path)
    if not url.startswith("https://"): raise ValueError("Downloads must use HTTPS")
    def valid(file):
        if not file.is_file(): return False
        if digest is None: return True
        with file.open("rb") as stream: return hashlib.file_digest(stream, algorithm).hexdigest() == digest
    if valid(path): return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + "." + uuid.uuid4().hex + ".download")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=90) as source, temporary.open("wb") as out:
                    shutil.copyfileobj(source, out)
                break
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                if attempt == 3 or isinstance(error, urllib.error.HTTPError) and error.code not in (429, 500, 502, 503, 504): raise
                time.sleep(min(2, .25 * 2 ** attempt))
        if not valid(temporary): raise LabError("CHECKSUM_FAILED", path.name)
        temporary.replace(path)
    finally: temporary.unlink(missing_ok=True)
    return path


def get_json(url):
    if not isinstance(url,str) or not url.startswith('https://'):raise ValueError('Metadata URL must use HTTPS')
    for attempt in range(4):
        try:
            request=urllib.request.Request(url,headers={"User-Agent":USER_AGENT})
            with urllib.request.urlopen(request,timeout=45) as source:body=source.read(16*1024*1024+1)
            if len(body)>16*1024*1024:raise ValueError('Metadata exceeds 16MiB')
            return json.loads(body)
        except (urllib.error.URLError,TimeoutError,OSError) as error:
            if attempt==3 or isinstance(error,urllib.error.HTTPError) and error.code not in (429,500,502,503,504):raise
            time.sleep(min(2,.25*2**attempt))


def paper(cache,version="1.21.4",build="latest"):
    from .runtimes import resolve
    return resolve('paper',version,cache,build=build)


def server(family,cache,version,**options):
    from .runtimes import resolve
    return resolve(family,version,cache,**options)


def allowed_library(library):
    system = {"Linux": "linux", "Windows": "windows", "Darwin": "osx"}.get(platform.system())
    rules = library.get("rules", [])
    if not rules: return True
    allowed = False
    for rule in rules:
        os_rule = rule.get("os", {})
        if os_rule.get("name", system) != system: continue
        if "arch" in os_rule and not re.search(os_rule["arch"], platform.machine()): continue
        if "version" in os_rule and not re.search(os_rule["version"], platform.version()): continue
        if rule.get("features"): continue
        allowed = rule["action"] == "allow"
    return allowed


def fabric_client(cache, java="java", version="1.21.4", loader="0.16.10", username="EnsWrightTest", assets=True):
    if version != "1.21.4": raise ValueError("The supplied client bridge supports 1.21.4")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", username): raise ValueError("Invalid local test username")
    cache = Path(cache).resolve()
    game_dir = cache / "client-game"
    (game_dir / "mods").mkdir(parents=True, exist_ok=True)
    manifest = get_json("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json")
    selected = next(row for row in manifest["versions"] if row["id"] == version)
    metadata_path = fetch(selected["url"], cache / "metadata" / f"{version}.json", selected["sha1"], "sha1")
    metadata = json.loads(metadata_path.read_text())
    download = metadata["downloads"]["client"]
    game_jar = fetch(download["url"], cache / f"minecraft-{version}.jar", download["sha1"], "sha1")
    profile = get_json(f"https://meta.fabricmc.net/v2/versions/loader/{version}/{loader}/profile/json")
    jobs_by_module = {}
    for library in metadata["libraries"]:
        if not allowed_library(library): continue
        artifact = library.get("downloads", {}).get("artifact")
        if artifact:
            parts = library["name"].split(":")
            key = tuple(parts[:2] + parts[3:])
            jobs_by_module[key] = (artifact["url"], cache / "libraries" / artifact["path"], artifact["sha1"], "sha1")
    for library in profile["libraries"]:
        group, artifact, number = library["name"].split(":")
        relative = f"{group.replace('.', '/')}/{artifact}/{number}/{artifact}-{number}.jar"
        jobs_by_module[(group, artifact)] = (library.get("url", "https://libraries.minecraft.net/") + relative,
            cache / "libraries" / relative, library.get("sha256") or library.get("sha1"), "sha256" if library.get("sha256") else "sha1")
    with ThreadPoolExecutor(max_workers=8) as pool:
        libraries = list(pool.map(lambda job: fetch(*job), jobs_by_module.values()))
    index = metadata["assetIndex"]
    index_path = fetch(index["url"], cache / "assets/indexes" / f"{index['id']}.json", index["sha1"], "sha1")
    if assets:
        objects = json.loads(index_path.read_text())["objects"]
        if assets == "visual": objects = {name: value for name, value in objects.items() if not name.startswith("minecraft/sounds/")}
        def asset(record):
            sha = record["hash"]
            return fetch(f"https://resources.download.minecraft.net/{sha[:2]}/{sha}", cache / "assets/objects" / sha[:2] / sha, sha, "sha1")
        unique = {record["hash"]: record for record in objects.values()}
        with ThreadPoolExecutor(max_workers=16) as pool: list(pool.map(asset, unique.values()))
    # Modern Minecraft distributes platform natives as regular classpath artifacts.
    from .jvm import DEFAULT_JVM_OPTIONS
    argv = [str(java), *DEFAULT_JVM_OPTIONS, "-Xmx1G", "-Dfabric.log.disableAnsi=true", "-cp",
        os.pathsep.join(str(p) for p in dict.fromkeys([*libraries, game_jar])), profile["mainClass"],
        "--username", username, "--version", profile["id"], "--gameDir", str(game_dir),
        "--assetsDir", str(cache / "assets"), "--assetIndex", index["id"], "--accessToken", "0",
        "--userType", "legacy", "--versionType", "release", "--width", "1280", "--height", "720"]
    configuration = {"argv": argv, "cwd": str(game_dir), "minecraft": version,
        "loader": loader, "assets_downloaded": assets, "authentication": "local offline development only"}
    (cache / "client-launch.json").write_text(json.dumps(configuration, indent=2))
    return configuration


def paperclip_bootstrap(server_jar,directory,cache):
    """Prefetch the exact Paperclip Mojang input via Python's configured HTTPS transport.
    It is opt-in; hashes and a single safe filename come from the supplied server JAR.
    No EULA acceptance or server execution occurs here.
    """
    import zipfile
    with zipfile.ZipFile(server_jar) as jar:
        try:entry=jar.getinfo('META-INF/download-context')
        except KeyError:
            try:legacy=jar.getinfo('patch.properties')
            except KeyError:return {'prepared':False,'reason':'No Paperclip bootstrap metadata'}
            if legacy.file_size>16384:raise ValueError('Legacy Paperclip metadata exceeds budget')
            properties={}
            for line in jar.read(legacy).decode('utf-8').splitlines():
                if line and not line.startswith(('#','!')) and '=' in line:
                    key,value=line.split('=',1);properties[key.strip()]=value.strip().replace('\\:',':').replace('\\=','=')
            version=properties.get('version','');digest=properties.get('originalHash','').lower();url=properties.get('sourceUrl','')
            if not re.fullmatch(r'[0-9.]+',version) or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid legacy Paperclip metadata')
            name='mojang_'+version+'.jar';source=fetch(url,Path(cache)/name,digest)
            target=Path(directory)/'cache'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
            return {'prepared':True,'path':str(target.resolve()),'sha256':digest,'kind':'legacy-patch-properties'}
        if entry.file_size>4096:raise ValueError('Paperclip download-context exceeds budget')
        digest,url,name=jar.read(entry).decode('utf-8').strip().split('\t')
    if not re.fullmatch('[a-fA-F0-9]{64}',digest) or Path(name).name!=name or '/' in name or '\\' in name or not name.endswith('.jar'):raise ValueError('Invalid Paperclip checksum/filename')
    source=fetch(url,Path(cache)/name,digest)
    target=Path(directory)/'cache'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    return {'prepared':True,'path':str(target.resolve()),'sha256':digest}
