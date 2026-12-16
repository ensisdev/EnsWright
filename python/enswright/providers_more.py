"""Official download paths for mod loaders, hybrids and further forks.

Forge, NeoForge and Quilt ship installers that must run to produce a launchable server; prepare() runs them in the
runtime directory and records the resulting argv. Hybrids (Mohist, Arclight) load Bukkit plugins and mods together.
Nothing here substitutes another build when the requested one is not published.
"""
import json, re, subprocess
from pathlib import Path
from urllib.parse import quote
from .provision import fetch, get_json

FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/forge"
NEOFORGE_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge"
QUILT_META = "https://meta.quiltmc.org/v3/versions"
MOHIST_API = "https://api.mohistmc.com/project"
SPONGE_API = "https://dl-api.spongepowered.org/v2/groups/org.spongepowered/artifacts"
PUFFERFISH_CI = "https://ci.pufferfish.host"
ARCLIGHT_RELEASES = "https://api.github.com/repos/IzzelAliz/Arclight/releases?per_page=100"
LOCAL = [{"algorithm": "sha256", "basis": "locally-observed HTTPS download; the provider publishes no digest"}]


def _plain(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,79}", value):
        raise ValueError("Invalid " + label)
    return value


# ---------------------------------------------------------------- versions

def versions(provider):
    if provider == "forge":
        promos = get_json("https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json")["promos"]
        return sorted({k.rsplit("-", 1)[0] for k in promos}, key=_order)
    if provider == "neoforge":
        listed = get_json("https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge")["versions"]
        return sorted({neoforge_game_version(v) for v in listed if not re.search(r"beta|alpha", v)} - {None}, key=_order)
    if provider == "quilt":
        return sorted((v["version"] for v in get_json(QUILT_META + "/game") if v.get("stable")), key=_order)
    if provider == "mohist":
        raw = get_json(MOHIST_API + "/mohist/versions")
        if isinstance(raw, list):
            return [r["name"] for r in raw if isinstance(r, dict) and "name" in r]
        return [v for v in raw.get("versions", []) if get_json(f"{MOHIST_API}/mohist/{v}/builds")]
    if provider == "sponge":
        tags = get_json(SPONGE_API + "/spongevanilla")["tags"]["minecraft"]
        return sorted((t for t in tags if re.fullmatch(r"\d+\.\d+(\.\d+)?", t)), key=_order)
    if provider == "pufferfish":
        return [found for found, _job in _pufferfish_jobs()]
    if provider == "arclight":
        names = [a["name"] for r in get_json(ARCLIGHT_RELEASES) for a in r["assets"]]
        return sorted({m.group(1) for n in names for m in [re.match(r"arclight-(?:forge|neoforge|fabric)-([0-9.]+)-", n)] if m}, key=_order)
    raise ValueError("Unknown provider " + provider)


def _order(value):
    return [int(x) if x.isdigit() else -1 for x in re.split(r"[.-]", value)]


def neoforge_game_version(version):
    """NeoForge 21.4.161 → 1.21.4, 20.2.x → 1.20.2, 26.3.0.100 → 26.3 (year-based releases)."""
    parts = version.split(".")
    if len(parts) < 3 or not all(p.isdigit() for p in parts[:2]):
        return None
    major, minor = int(parts[0]), int(parts[1])
    if major >= 26:
        return f"{major}.{minor}" if parts[2] == "0" else f"{major}.{minor}.{parts[2]}"
    return f"1.{major}" if minor == 0 else f"1.{major}.{minor}"


# ---------------------------------------------------------------- resolution

def resolve(provider, version, build, cache, *, loader=None, allow_experimental=False):
    """Returns (path, build, integrity, extras) in the same shape as runtimes.resolve's built-in providers."""
    cache = Path(cache)
    if provider == "forge":
        try:
            if build == "latest":
                promos = get_json("https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json")["promos"]
                build = promos.get(version + "-recommended") or promos.get(version + "-latest")
                if not build:
                    raise ValueError(f"Forge publishes no build for {version}")
            _plain(build, "Forge build")
            coordinate = f"{version}-{build}"
            # Forge 1.7.10–1.9.4 coordinates carry the game version a second time.
            if re.fullmatch(r"1\.(7\.10|8\.9|9\.4|8|9)", version) and not build.endswith(version):
                coordinate = f"{version}-{build}-{version}"
            url = f"{FORGE_MAVEN}/{coordinate}/forge-{coordinate}-installer.jar"
            expected = _maven_digest(url)
            path = fetch(url, cache / "forge" / f"forge-{coordinate}-installer.jar", expected, "sha256" if expected else "sha256")
            return path, build, _digest(expected, "Forge Maven .sha256"), {"installer_run": {"kind": "forge", "coordinate": coordinate, "url": url}}
        except OSError:
            cached = sorted((cache / "forge").glob(f"forge-{version}-*-installer.jar"))
            if not cached:
                raise
            path = cached[-1]
            coordinate = path.name.removeprefix("forge-").removesuffix("-installer.jar")
            b = coordinate.removeprefix(f"{version}-").removesuffix(f"-{version}")
            return path, b, [{"algorithm": "sha256", "basis": "cached-offline-artifact"}], {"installer_run": {"kind": "forge", "coordinate": coordinate, "url": "cached"}}
    if provider == "neoforge":
        try:
            if build == "latest":
                listed = get_json("https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge")["versions"]
                matching = [v for v in listed if neoforge_game_version(v) == version and (allow_experimental or not re.search(r"beta|alpha", v))]
                if not matching:
                    raise ValueError(f"NeoForge publishes no {'stable ' if not allow_experimental else ''}build for {version}")
                build = matching[-1]
            _plain(build, "NeoForge build")
            if neoforge_game_version(build) != version:
                raise ValueError(f"NeoForge {build} targets {neoforge_game_version(build)}, not {version}")
            url = f"{NEOFORGE_MAVEN}/{build}/neoforge-{build}-installer.jar"
            expected = _maven_digest(url)
            path = fetch(url, cache / "neoforge" / f"neoforge-{build}-installer.jar", expected)
            return path, build, _digest(expected, "NeoForge Maven .sha256"), {"installer_run": {"kind": "neoforge", "coordinate": build, "url": url}}
        except OSError:
            cached = [p for p in sorted((cache / "neoforge").glob("neoforge-*-installer.jar"))
                      if neoforge_game_version(p.name.removeprefix("neoforge-").removesuffix("-installer.jar")) == version]
            if not cached:
                raise
            path = cached[-1]
            b = path.name.removeprefix("neoforge-").removesuffix("-installer.jar")
            return path, b, [{"algorithm": "sha256", "basis": "cached-offline-artifact"}], {"installer_run": {"kind": "neoforge", "coordinate": b, "url": "cached"}}
    if provider == "quilt":
        try:
            installer = next(v for v in get_json(QUILT_META + "/installer"))
            loaders = [l["version"] for l in get_json(QUILT_META + "/loader") if allow_experimental or not re.search(r"beta|rc|alpha|pre", l["version"])]
            loader = loader or loaders[0]
            _plain(loader, "Quilt loader")
            if not any(v["version"] == version for v in get_json(QUILT_META + "/game")):
                raise ValueError("Quilt does not list game version " + version)
            url = installer["url"]
            if not url.startswith("https://maven.quiltmc.org/"):
                raise ValueError("Unexpected Quilt installer origin")
            path = fetch(url, cache / "quilt" / Path(url).name)
            return path, f"{loader}+installer.{installer['version']}", LOCAL, {"installer_run": {"kind": "quilt", "loader": loader, "url": url}}
        except OSError:
            cached = sorted((cache / "quilt").glob("quilt-installer-*.jar"))
            if not cached:
                raise
            path = cached[-1]
            inst_ver = path.stem.removeprefix("quilt-installer-")
            ldr = loader or "0.28.1"
            return path, f"{ldr}+installer.{inst_ver}", LOCAL, {"installer_run": {"kind": "quilt", "loader": ldr, "url": "cached"}}
    if provider == "mohist":
        try:
            raw = get_json(f"{MOHIST_API}/mohist/{_plain(version, 'version')}/builds")
            builds = raw if isinstance(raw, list) else raw.get("builds") or []
            if not builds:
                raise ValueError(f"Mohist publishes no build for {version}")
            ident = lambda b: str(b.get("number") or b.get("id"))
            chosen = builds[-1] if build == "latest" else next((b for b in builds if ident(b) == str(build)), None)
            if chosen is None:
                raise ValueError(f"Mohist {version} has no build {build}")
            ident_val = ident(chosen)
            url = chosen.get("url") or chosen.get("originUrl") or f"{MOHIST_API}/mohist/{version}/builds/{ident_val}/download"
            if not url or not url.startswith(("https://mohistmc.com/", "https://api.mohistmc.com/")):
                raise ValueError("Unexpected Mohist download origin")
            sha = chosen.get("fileSha256") or chosen.get("file_sha256")
            path = fetch(url, cache / "mohist" / f"mohist-{version}-{_plain(ident_val[:40], 'build')}.jar", sha)
            return path, ident_val, _digest(sha, "Mohist API file_sha256"), {
                "forge": chosen.get("forgeVersion"), "hybrid": True, "additional_downloads_on_launch": True}
        except OSError:
            cached = sorted((cache / "mohist").glob(f"mohist-{version}-*.jar"))
            if not cached:
                raise
            path = cached[-1]
            b = path.stem.removeprefix(f"mohist-{version}-")
            return path, b, LOCAL, {"hybrid": True, "additional_downloads_on_launch": True}
    if provider == "sponge":
        try:
            query = f"{SPONGE_API}/spongevanilla/versions?tags=minecraft:{quote(_plain(version, 'version'))}&limit=1" + ("" if allow_experimental else "&recommended=true")
            listed = list(get_json(query)["artifacts"])
            if build != "latest":
                listed = [build]
            if not listed:
                raise ValueError(f"SpongeVanilla has no {'recommended ' if not allow_experimental else ''}build for {version}")
            detail = get_json(f"{SPONGE_API}/spongevanilla/versions/{quote(_plain(listed[0], 'Sponge build'))}")
            asset = next((a for a in detail["assets"] if a.get("classifier") == "universal" and a.get("extension") == "jar"), None)
            if not asset or not asset["downloadUrl"].startswith("https://repo.spongepowered.org/"):
                raise ValueError("No universal SpongeVanilla JAR for " + listed[0])
            path = fetch(asset["downloadUrl"], cache / "sponge" / Path(asset["downloadUrl"]).name, asset["sha1"], "sha1")
            return path, listed[0], [{"algorithm": "sha1", "expected": asset["sha1"], "basis": "Sponge repository; legacy integrity hash"}], {
                "additional_downloads_on_launch": True}
        except OSError:
            cached = sorted((cache / "sponge").glob(f"spongevanilla-{version}-*-universal.jar"))
            if not cached:
                raise
            path = cached[-1]
            b = path.name.removeprefix("spongevanilla-").removesuffix("-universal.jar")
            return path, b, LOCAL, {"additional_downloads_on_launch": True}
    if provider == "pufferfish":
        try:
            for found, job in _pufferfish_jobs():
                if found == version:
                    number = "lastSuccessfulBuild" if build == "latest" else _plain(str(build), "build")
                    info = get_json(f"{PUFFERFISH_CI}/job/{job}/{number}/api/json?tree=number,artifacts%5BfileName,relativePath%5D")
                    artifact = next(a for a in info["artifacts"] if a["fileName"].endswith(".jar"))
                    url = f"{PUFFERFISH_CI}/job/{job}/{info['number']}/artifact/{artifact['relativePath']}"
                    path = fetch(url, cache / "pufferfish" / f"pufferfish-{version}-{info['number']}.jar")
                    return path, str(info["number"]), LOCAL, {"jenkins_job": job}
            raise ValueError(f"Pufferfish publishes no current build for {version} (only the latest version per line is kept)")
        except OSError:
            cached = sorted((cache / "pufferfish").glob(f"pufferfish-{version}-*.jar"))
            if not cached:
                raise
            path = cached[-1]
            return path, path.stem.rsplit("-", 1)[-1], LOCAL, {"channel": "CACHED"}
    if provider == "arclight":
        loader = loader or "neoforge"
        if loader not in ("forge", "neoforge", "fabric"):
            raise ValueError("Arclight loader must be forge, neoforge or fabric")
        try:
            for release in get_json(ARCLIGHT_RELEASES):
                if release["prerelease"] and not allow_experimental:
                    continue
                if build != "latest" and release["tag_name"] != build:
                    continue
                asset = next((a for a in release["assets"] if re.fullmatch(rf"arclight-{loader}-{re.escape(version)}-.+\.jar", a["name"])), None)
                if asset:
                    digest = (asset.get("digest") or "").removeprefix("sha256:") or None
                    if not asset["browser_download_url"].startswith("https://github.com/IzzelAliz/Arclight/"):
                        raise ValueError("Unexpected Arclight download origin")
                    path = fetch(asset["browser_download_url"], cache / "arclight" / asset["name"], digest)
                    return path, release["tag_name"], _digest(digest, "GitHub release asset digest") if digest else LOCAL, {
                        "loader": loader, "hybrid": True, "additional_downloads_on_launch": True}
            raise ValueError(f"No {'stable ' if not allow_experimental else ''}Arclight {loader} release for {version}")
        except OSError:
            cached = sorted((cache / "arclight").glob(f"arclight-{loader}-{version}-*.jar"))
            if not cached:
                raise
            path = cached[-1]
            return path, path.stem.rsplit("-", 1)[-1], LOCAL, {"loader": loader, "hybrid": True, "additional_downloads_on_launch": True}
    raise ValueError("Unknown provider " + provider)


def _maven_digest(url):
    try:
        from .provision import USER_AGENT
        import urllib.request
        with urllib.request.urlopen(urllib.request.Request(url + ".sha256", headers={"User-Agent": USER_AGENT}), timeout=30) as source:
            value = source.read(200).decode("ascii").strip().split()[0]
        return value if re.fullmatch(r"[0-9a-f]{64}", value) else None
    except Exception:
        return None


def _digest(expected, basis):
    return [{"algorithm": "sha256", "expected": expected, "basis": basis}] if expected else LOCAL


def _pufferfish_jobs():
    jobs = get_json(PUFFERFISH_CI + "/api/json?tree=jobs%5Bname%5D")["jobs"]
    for job in sorted(j["name"] for j in jobs if re.fullmatch(r"Pufferfish-1\.\d+", j["name"])):
        info = get_json(f"{PUFFERFISH_CI}/job/{job}/lastSuccessfulBuild/api/json?tree=artifacts%5BfileName%5D")
        for artifact in info["artifacts"]:
            match = re.search(r"(?i)pufferfish-(?:paperclip-)?(1\.\d+(?:\.\d+)?)-R0\.1", artifact["fileName"])
            if match:
                yield match.group(1), job
                break


# ---------------------------------------------------------------- installers

def run_installer(artifact, output, java, timeout=1800):
    """Runs the loader's official installer inside the runtime directory and returns the launch argv (without -Xmx)."""
    installer = artifact["installer_run"]
    jar = Path(artifact["server_jar"])
    log = output / "installer.log"
    if installer["kind"] in ("forge", "neoforge"):
        command = [java, "-jar", str(jar), "--installServer"]
    else:
        command = [java, "-jar", str(jar), "install", "server", artifact["version"], installer["loader"], "--download-server", "--install-dir=."]  # cwd is output; the Quilt installer splits option values on spaces
    with log.open("w", encoding="utf-8") as out:
        result = subprocess.run(command, cwd=output, stdout=out, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode != 0:
        tail = log.read_text(encoding="utf-8", errors="replace")[-1500:]
        raise ValueError(f"{installer['kind']} installer failed with exit {result.returncode}: {tail}")
    for leftover in output.glob("*installer*.jar.log"):
        leftover.unlink(missing_ok=True)
    return launch_argv(installer, output, artifact["version"])


def launch_argv(installer, output, version):
    if installer["kind"] == "quilt":
        launcher = output / "quilt-server-launch.jar"
        if not launcher.is_file():
            raise ValueError("Quilt installer produced no quilt-server-launch.jar")
        return ["-jar", str(launcher), "nogui"]
    group = "net/minecraftforge/forge" if installer["kind"] == "forge" else "net/neoforged/neoforge"
    import os
    args_name = "win_args.txt" if os.name == "nt" else "unix_args.txt"
    args_file = output / "libraries" / group / installer["coordinate"] / args_name
    if args_file.is_file():
        argv = []
        if (output / "user_jvm_args.txt").is_file():
            argv.append("@" + str(output / "user_jvm_args.txt"))
        return argv + ["@" + str(args_file), "nogui"]
    # Forge before 1.17 installs a self-contained launcher JAR next to the vanilla server.
    candidates = sorted((p for p in output.glob("forge-*.jar") if "installer" not in p.name), key=lambda p: ("universal" not in p.name, len(p.name)))
    if not candidates:
        raise ValueError("Installer produced neither an args file nor a forge-*.jar launcher")
    return ["-jar", str(candidates[0]), "nogui"]
