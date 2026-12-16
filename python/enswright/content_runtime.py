"""Boot a real server with any mix of content and prove it loaded: plugins, mods, data packs, Skript scripts, configs.

smoke() prepares the requested family/version (running loader installers when needed), places the content, starts the
server on the Java it was built for, runs loader-specific load checks plus caller commands, attributes log problems to
the content that caused them, and stops the server. One call per server; the result is a JSON-ready report.
"""
import json, re, shutil, time
from pathlib import Path
from .content import lint, parse_version

BUKKIT_LIKE = {"paper", "purpur", "leaf", "folia", "spigot", "craftbukkit", "pufferfish", "mohist", "arclight", "canvas"}
SKRIPT_RANGES = [((1, 19, 4), (1, 20, 3), "2.11.2"), ((1, 20, 4), (1, 20, 99), "2.13.2"), ((1, 21, 0), (1, 21, 4), "2.14.3"), ((1, 21, 5), (26, 3, 99), "2.17.1")]
SKRIPT_RELEASE = "https://api.github.com/repos/SkriptLang/Skript/releases/tags/{tag}"
PROBLEM = re.compile(r"(?i)(\b(ERROR|SEVERE|FATAL)\b|exception|could not (load|pass|enable)|error occurred|failed to (load|parse|enable)|"
                     r"incompatible|unsupported (api|class)|can't understand|invalid|missing (dependency|required))")
NOISE = re.compile(r"(?i)(no (rcon|query)|unable to find (spawn|biome)|Ambiguity between arguments|lan server|"
                   r"you are running .* (outdated|behind)|this server is running|can't keep up|java version .* is deprecated)")


def skript_jar(game_version, cache, version=None):
    """Official Skript release for the game version (by SkriptLang's published support ranges) or an explicit one."""
    from .provision import fetch, get_json
    if version is None:
        target = parse_version(game_version)
        version = next((v for low, high, v in SKRIPT_RANGES if target and low <= target <= high), None)
        if version is None:
            raise ValueError(f"No Skript release documents support for {game_version}; pass skript_version explicitly")
    release = get_json(SKRIPT_RELEASE.format(tag=version))
    asset = next(a for a in release["assets"] if re.fullmatch(r"Skript[-.0-9a-z]*\.jar", a["name"], re.I))
    digest = (asset.get("digest") or "").removeprefix("sha256:") or None
    if not asset["browser_download_url"].startswith("https://github.com/SkriptLang/Skript/"):
        raise ValueError("Unexpected Skript download origin")
    return fetch(asset["browser_download_url"], Path(cache) / "skript" / asset["name"], digest), version


def _place(source, target):
    source = Path(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def _safe_relative(value):
    from .runtimes import _relative
    return _relative(value)


class _Console:
    def __init__(self, lab, capture):
        self.lab, self.capture = lab, capture
        status = lab.profiler.call("process.status", capture=capture)
        self.log = Path(status["directory"]) / "process.log"

    def text(self):
        return self.log.read_text(encoding="utf-8", errors="replace") if self.log.exists() else ""

    def run(self, command, expect=None, timeout=20):
        start = len(self.text())
        self.lab.profiler.call("process.send", capture=self.capture, text=command)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            output = self.text()[start:]
            if expect is None and time.monotonic() > deadline - timeout + 2:
                return True, output
            if expect and re.search(expect, output, re.M):
                return True, output
            time.sleep(0.2)
        return expect is None, self.text()[start:]


def smoke(family, version, cache=None, output=None, *, accept_eula=False, plugins=(), mods=(), datapacks=(), scripts=(), files=None,
          commands=(), skript=False, skript_version=None, java_runtimes=None, java=None, ready_timeout=300, memory="2G",
          lint_content=True, server_options=None, fast=False, studio_root=None, **prepare_options):
    """Prepare, start, verify and stop one server with the given content. Returns a report dict."""
    from .lab import Lab
    from .runtimes import prepare, start, canonical_family, java_policy
    from .fastboot import default_cache, save_world_template
    from .telemetry_bus import StudioBus
    from . import jdks
    cache = str(default_cache(cache))
    if java_runtimes is None and Path(cache).exists():
        java_runtimes = jdks.cached_runtimes(cache)
    family = canonical_family(family)
    if output is None:
        output = Path(".enswright") / "smoke" / f"{family}-{version}-{int(time.time())}"
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"schema": "enswright.content-smoke/v1", "family": family, "version": version, "fast": fast, "checks": [], "problems": [], "lint": [],
              "limits": ["A clean boot and listed load checks are evidence for these steps only, not full gameplay coverage",
                         "Log attribution matches content names; unrelated server warnings are filtered heuristically"]}

    def check(name, passed, detail=""):
        report["checks"].append({"name": name, "passed": bool(passed), "detail": detail[-800:] if isinstance(detail, str) else detail})
        return passed

    plugins, mods, datapacks, scripts = [Path(p) for p in plugins], [Path(m) for m in mods], [Path(d) for d in datapacks], [Path(s) for s in scripts]
    if skript or scripts:
        jar, chosen = skript_jar(version, cache, skript_version)
        plugins.append(jar)
        report["skript"] = chosen
    if lint_content:
        for item in [*plugins, *mods, *datapacks, *scripts]:
            result = lint(item, version=version, family=family, cache=cache)
            report["lint"].append({"path": str(item), "passed": result["passed"], "counts": result["counts"],
                                   "errors": [f for f in result["findings"] if f["severity"] == "error"][:10]})
    needed = java_policy(family, version)
    if not java and str(needed) not in (java_runtimes or {}) and Path(cache).exists():
        try:
            java_runtimes = dict(java_runtimes or {})
            java_runtimes[str(needed)] = jdks.provision(needed, cache)["java"]
        except OSError:
            pass
    java = java or (java_runtimes or {}).get(str(needed))
    options = dict(prepare_options)
    if java and family in ("forge", "neoforge", "quilt"):
        options.setdefault("installer_java", java)
    started = time.monotonic()
    prepared = prepare(family, version, cache, output / "server", accept_eula=accept_eula, plugins=plugins, mods=mods,
                       memory=memory, server_options=server_options, fast=fast, **options)
    server = output / "server"
    report["prepare_seconds"] = round(time.monotonic() - started, 1)
    report["build"] = prepared["runtime"]["artifact"].get("build")
    for pack in datapacks:
        if parse_version(version) and parse_version(version) < (1, 13):
            raise ValueError("Data packs need Minecraft 1.13+")
        _place(pack, server / "world" / "datapacks" / pack.name)
    for script in scripts:
        _place(script, server / "plugins" / "Skript" / "scripts" / script.name)
    for relative, source in (files or {}).items():
        target = server / _safe_relative(relative)
        if target.name in ("server.properties", "eula.txt", "enswright-runtime.json"):
            raise ValueError("files may not replace managed runtime files")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(source, (bytes, str)) and not Path(str(source)).is_file():
            target.write_bytes(source if isinstance(source, bytes) else source.encode("utf-8"))
        else:
            shutil.copy2(source, target)

    lab = Lab(output / "lab", java=java or "java")
    console = None
    try:
        boot = time.monotonic()
        launched = start(lab, prepared["manifest"], mode="console", java=java, ready_timeout=ready_timeout,
                         java_runtimes=java_runtimes, allow_java_mismatch=java is None, fast=fast)
        report["startup_seconds"] = round(time.monotonic() - boot, 1)
        console = _Console(lab, launched["capture"])
        check("Server reached its ready line", launched.get("ready"))
        log = console.text()
        if family in BUKKIT_LIKE:
            ok, out = console.run("plugins", r"Plugins \(\d+\)|Server Plugins|Bukkit Plugins", 20)
            names = [_plugin_name(p) for p in plugins]
            for name in filter(None, names):
                enabled = re.search(re.escape(name), out) is not None and not re.search(r"(?i)" + re.escape(name) + r".{0,40}disabled", log)
                check(f"Plugin {name} is listed by the server", enabled, out[-400:])
        if mods:
            # Modern Forge/NeoForge print the mod list to logs/debug.log, not the console.
            loaded = console.text() + "".join(f.read_text(encoding="utf-8", errors="replace") for f in (server / "logs").glob("*.log"))
            for mod in mods:
                ident = _mod_id(mod)
                if ident:
                    check(f"Mod {ident} appears in the loader log", re.search(r"(?i)\b" + re.escape(ident) + r"\b", loaded) is not None)
        for pack in datapacks:
            ok, out = console.run("datapack list", r"(?i)data ?pack", 20)
            check(f"Data pack {pack.name} is enabled", re.search(re.escape("file/" + pack.name), out) is not None, out[-400:])
        if scripts:
            ok, out = console.run("sk reload all", r"(?i)(reloaded|loaded \d+ scripts?|error)", 60)
            text = console.text()
            for script in scripts:
                errors = re.findall(r"(?im)^.*(?:line \d+.*" + re.escape(script.name) + r"|" + re.escape(script.name) + r".*line \d+).*$", text)
                check(f"Skript {script.name} loaded without parse errors", not errors and "error" not in out.lower()[:2000], "\n".join(errors[:5]) or out[-300:])
        for spec in commands:
            spec = {"command": spec} if isinstance(spec, str) else spec
            ok, out = console.run(spec["command"], spec.get("expect"), spec.get("timeout", 20))
            check(f"Command `{spec['command']}`" + (f" matches /{spec['expect']}/" if spec.get("expect") else ""), ok, out[-600:])
    except Exception as error:
        check("Server started and checks completed", False, f"{type(error).__name__}: {error}")
    finally:
        text = console.text() if console else ""
        if console:
            try:
                lab.profiler.call("process.stop", capture=console.capture)
            except Exception as error:
                report["stop_error"] = str(error)
        lab.close()
    names = [n for n in [*(_plugin_name(p) for p in plugins), *(_mod_id(m) for m in mods), *(p.name for p in datapacks), *(s.name for s in scripts)] if n]
    for line in text.splitlines():
        if PROBLEM.search(line) and not NOISE.search(line):
            owner = next((n for n in names if n.lower() in line.lower()), None)
            report["problems"].append({"line": line.strip()[:400], "attributed_to": owner})
    report["problems"] = report["problems"][:200]
    attributed = [p for p in report["problems"] if p["attributed_to"]]
    check("No log problems attributed to the supplied content", not attributed, "\n".join(p["line"] for p in attributed[:5]))
    report["passed"] = all(c["passed"] for c in report["checks"])
    report["log"] = str(console.log) if console else None
    if fast and report["passed"]:
        save_world_template(cache, family, version, server)
    (output / "smoke-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    bus_root = Path(studio_root) if studio_root else Path(".enswright")
    StudioBus(bus_root).save_run(
        f"smoke-{family}-{version}-{output.name}",
        {
            "kind": "smoke",
            "title": f"Smoke {family} {version}",
            "status": "passed" if report["passed"] else "failed",
            "duration_ms": round((report.get("prepare_seconds", 0) + report.get("startup_seconds", 0)) * 1000, 1),
            "checks": report["checks"],
            "problems": report["problems"],
            "lint": report["lint"],
            "summary": {"family": family, "version": version, "fast": fast, "build": report.get("build")},
        },
    )
    return report


def matrix_smoke(
    targets,
    *,
    plugins=(),
    mods=(),
    datapacks=(),
    scripts=(),
    commands=(),
    cache=None,
    output=".enswright/matrix",
    accept_eula=False,
    fast=True,
    parallel=1,
    studio_root=".enswright",
    **smoke_options,
):
    """Run smoke() across multiple `family:version` targets (1.8.8 -> latest), optionally in parallel."""
    from concurrent.futures import ThreadPoolExecutor
    from .fastboot import default_cache
    from .telemetry_bus import StudioBus
    cache_dir = str(default_cache(cache))
    out_dir = Path(output).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    parsed = []
    for item in targets:
        if isinstance(item, dict):
            parsed.append((item["family"], item["version"]))
        else:
            fam, _, ver = str(item).partition(":")
            if not fam or not ver:
                raise ValueError(f"Target must be 'family:version', got: {item!r}")
            parsed.append((fam.strip(), ver.strip()))

    def _run_one(idx, fam, ver):
        sub_out = out_dir / f"{idx:02d}-{fam}-{ver}"
        try:
            rep = smoke(
                fam,
                ver,
                cache_dir,
                sub_out,
                accept_eula=accept_eula,
                plugins=plugins,
                mods=mods,
                datapacks=datapacks,
                scripts=scripts,
                commands=commands,
                fast=fast,
                studio_root=studio_root,
                **smoke_options,
            )
            return {"target": f"{fam}:{ver}", "passed": rep["passed"], "build": rep.get("build"),
                    "startup_seconds": rep.get("startup_seconds"), "checks": rep["checks"], "report_path": str(sub_out / "smoke-report.json")}
        except Exception as exc:
            return {"target": f"{fam}:{ver}", "passed": False, "error": f"{type(exc).__name__}: {exc}"}

    workers = max(1, min(int(parallel), len(parsed) or 1, 8))
    if workers == 1:
        rows = [_run_one(i, f, v) for i, (f, v) in enumerate(parsed)]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(lambda args: _run_one(*args), [(i, f, v) for i, (f, v) in enumerate(parsed)]))
    summary = {
        "schema": "enswright.matrix-smoke/v1",
        "passed": all(r["passed"] for r in rows),
        "total": len(rows),
        "passed_count": sum(1 for r in rows if r["passed"]),
        "fast": fast,
        "results": rows,
    }
    (out_dir / "matrix-report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    StudioBus(studio_root).save_run(
        f"matrix-{out_dir.name}",
        {
            "kind": "matrix",
            "title": f"Matrix ({summary['passed_count']}/{summary['total']})",
            "status": "passed" if summary["passed"] else "failed",
            "results": rows,
            "summary": {"total": summary["total"], "passed": summary["passed_count"], "fast": fast},
        },
    )
    return summary


def _plugin_name(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as jar:
            for name in ("plugin.yml", "paper-plugin.yml"):
                if name in jar.namelist():
                    match = re.search(r"(?m)^name:\s*['\"]?([^'\"\n#]+)", jar.read(name).decode("utf-8", "replace"))
                    if match:
                        return match.group(1).strip()
    except Exception:
        return None
    return None


def _mod_id(path):
    import zipfile, tomllib
    try:
        with zipfile.ZipFile(path) as jar:
            names = jar.namelist()
            if "fabric.mod.json" in names:
                return json.loads(jar.read("fabric.mod.json")).get("id")
            for toml in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if toml in names:
                    return tomllib.loads(jar.read(toml).decode("utf-8", "replace"))["mods"][0]["modId"]
            if "mcmod.info" in names:
                data = json.loads(jar.read("mcmod.info"))
                data = data if isinstance(data, list) else data.get("modList", [])
                return data[0].get("modid") if data else None
    except Exception:
        return None
    return None
