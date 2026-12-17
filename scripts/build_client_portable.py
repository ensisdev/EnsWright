#!/usr/bin/env python3
"""Build the pinned Fabric bridge without Loom/Unix-domain sockets.

Downloads official Minecraft libraries to a local cache, compiles against Yarn,
then remaps the small mod back to Fabric intermediary names. Minecraft binaries
are dependencies only and are never included in EnsWright releases.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "python") not in sys.path:
    sys.path.insert(0, str(ROOT / "python"))
from enswright.client_versions import DEFAULT_CLIENT_VERSION, get_client_version  # noqa: E402
from enswright.errors import LabError  # noqa: E402

FABRIC = "https://maven.fabricmc.net/"


def build(cache, java_home, version=DEFAULT_CLIENT_VERSION):
    # Validate the version pin first: unknown versions fail before any
    # cache creation or network access.
    client_version = get_client_version(version)
    mc_version = client_version.minecraft_version
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    java = str(java_home / "bin" / ("java.exe" if os.name == "nt" else "java"))
    javac = str(java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac"))

    def fetch(url, path, sha1=None):
        path = Path(path)
        if path.exists() and (sha1 is None or hashlib.sha1(path.read_bytes()).hexdigest() == sha1):
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".download")
        request = urllib.request.Request(url, headers={"User-Agent": "EnsWright/0.1.0 (local build)"})
        with urllib.request.urlopen(request, timeout=90) as source, temporary.open("wb") as output:
            shutil.copyfileobj(source, output)
        if sha1 and hashlib.sha1(temporary.read_bytes()).hexdigest() != sha1:
            temporary.unlink()
            raise RuntimeError("Checksum mismatch: " + path.name)
        temporary.replace(path)
        return path

    def fabric(coordinate, file):
        return fetch(FABRIC + coordinate, cache / file)

    manifest = json.loads(fetch("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", cache / "manifest.json").read_text())
    manifest_version = next(v for v in manifest["versions"] if v["id"] == mc_version)
    meta = json.loads(fetch(manifest_version["url"], cache / f"version-{mc_version}.json", manifest_version.get("sha1")).read_text())
    game = fetch(meta["downloads"]["client"]["url"], cache / f"minecraft-{mc_version}-official.jar", meta["downloads"]["client"]["sha1"])
    remapper = fabric(f"net/fabricmc/tiny-remapper/{client_version.tiny_remapper}/tiny-remapper-{client_version.tiny_remapper}-fat.jar", f"remapper-{client_version.tiny_remapper}.jar")
    intermediary = fabric(f"net/fabricmc/intermediary/{mc_version}/intermediary-{mc_version}-v2.jar", f"intermediary-{mc_version}.jar")
    yarn = fabric(f"net/fabricmc/yarn/{client_version.yarn}/yarn-{client_version.yarn}-v2.jar", f"yarn-{client_version.yarn}.jar")
    loader = fabric(f"net/fabricmc/fabric-loader/{client_version.loader}/fabric-loader-{client_version.loader}.jar", f"loader-{client_version.loader}.jar")
    api = fabric(f"net/fabricmc/fabric-api/fabric-api/{client_version.fabric_api}/fabric-api-{client_version.fabric_api}.jar", f"fabric-api-{client_version.fabric_api}.jar")
    for source, target in ((intermediary, f"official-intermediary-{mc_version}.tiny"), (yarn, f"intermediary-named-{mc_version}.tiny")):
        with zipfile.ZipFile(source) as archive:
            (cache / target).write_bytes(archive.read("mappings/mappings.tiny"))

    artifacts = [lib["downloads"]["artifact"] for lib in meta["libraries"]
        if "artifact" in lib.get("downloads", {}) and "natives-" not in lib["downloads"]["artifact"]["path"]]
    def download_library(artifact):
        return fetch(artifact["url"], cache / "libraries" / artifact["path"], artifact["sha1"])
    with ThreadPoolExecutor(max_workers=6) as pool:
        libraries = list(pool.map(download_library, artifacts))
    request = urllib.request.Request(f"https://meta.fabricmc.net/v2/versions/loader/{mc_version}/{client_version.loader}/profile/json", headers={"User-Agent": "EnsWright/0.2"})
    with urllib.request.urlopen(request, timeout=45) as response: profile = json.load(response)
    for library in profile["libraries"]:
        group, artifact, number = library["name"].split(":")
        relative = f"{group.replace('.', '/')}/{artifact}/{number}/{artifact}-{number}.jar"
        libraries.append(fetch(library.get("url", FABRIC) + relative, cache / "libraries" / relative, library.get("sha1")))

    def remap(source, output, mapping, source_ns, target_ns, classpath=()):
        if output.exists() and output.stat().st_mtime >= source.stat().st_mtime:
            return output
        subprocess.run([java, "-Xmx1500m", "-jar", str(remapper), str(source), str(output), str(cache / mapping), source_ns, target_ns,
            *[str(p) for p in classpath], "--ignoreConflicts"], check=True)
        return output

    official_mapping = f"official-intermediary-{mc_version}.tiny"
    named_mapping = f"intermediary-named-{mc_version}.tiny"
    intermediate_game = remap(game, cache / f"minecraft-{mc_version}-intermediary.jar", official_mapping, "official", "intermediary", libraries)
    named_game = remap(intermediate_game, cache / f"minecraft-{mc_version}-named.jar", named_mapping, "intermediary", "named", libraries)
    combined_api = cache / f"fabric-api-{client_version.fabric_api}-combined.jar"
    if not combined_api.exists():
        import io
        seen = set()
        with zipfile.ZipFile(api) as outer, zipfile.ZipFile(combined_api, "w", zipfile.ZIP_DEFLATED) as output:
            for name in outer.namelist():
                if name.startswith("META-INF/jars/") and name.endswith(".jar"):
                    with zipfile.ZipFile(io.BytesIO(outer.read(name))) as inner:
                        for entry in inner.namelist():
                            if entry.endswith(".class") and entry not in seen:
                                output.writestr(entry, inner.read(entry)); seen.add(entry)
    named_api = remap(combined_api, cache / f"fabric-api-{client_version.fabric_api}-named.jar", named_mapping, "intermediary", "named", [intermediate_game, loader, *libraries])
    classes = cache / f"classes-{mc_version}"
    if classes.exists(): shutil.rmtree(classes)
    classes.mkdir()
    sources = list((ROOT / "client-bridge/src/main/java").rglob("*.java"))
    classpath = [named_game, named_api, loader, *libraries]
    subprocess.run([javac, "--release", "21", "-proc:none", "-encoding", "UTF-8", "-cp", os.pathsep.join(map(str, classpath)),
        "-d", str(classes), *map(str, sources)], check=True)
    compiled = cache / f"client-{mc_version}-named.jar"
    with zipfile.ZipFile(compiled, "w", zipfile.ZIP_DEFLATED) as output:
        for file in classes.rglob("*.class"): output.write(file, file.relative_to(classes).as_posix())
        for file in (ROOT / "client-bridge/src/main/resources").rglob("*"):
            if file.is_file(): output.write(file, file.relative_to(ROOT / "client-bridge/src/main/resources").as_posix())
    target = ROOT / "dist" / client_version.bridge_jar_name()
    target.parent.mkdir(exist_ok=True)
    target.unlink(missing_ok=True)
    remap(compiled, target, named_mapping, "named", "intermediary", classpath)
    print("Client bridge:", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=ROOT / ".client-build-cache")
    parser.add_argument("--java-home", type=Path, default=Path(os.environ.get("JAVA_HOME", "/missing-jdk")))
    parser.add_argument("--version", default=DEFAULT_CLIENT_VERSION,
                        help=f"Minecraft client version (default: {DEFAULT_CLIENT_VERSION})")
    args = parser.parse_args()
    try:
        get_client_version(args.version)
    except LabError as error:  # CLIENT_VERSION_UNSUPPORTED
        parser.error(str(error))
    build(args.cache, args.java_home, version=args.version)
