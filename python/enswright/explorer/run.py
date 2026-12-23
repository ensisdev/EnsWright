"""One entry for every kind of content: pick a backend, prepare it, explore or replay, write the report."""
from __future__ import annotations
from pathlib import Path
import time
import zipfile
from ..errors import LabError
from .actions import load_sequence
from .detectors import KnownEvents
from .engine import Monitor, Settings, explore
from .hints import collect_hints
from .workspace import inspect_server, prepare_workspace

BACKENDS = ("auto", "mock", "datapack", "server")


def classify(paths) -> dict:
    """Sort inputs into a server folder, plugins, mods, data packs and scripts by what they contain."""
    found = {"folder": None, "plugins": [], "mods": [], "datapacks": [], "scripts": []}
    for path in map(Path, paths):
        if not path.exists():
            raise LabError("CONTENT_MISSING", f"Not found: {path}")
        if path.is_dir():
            if (path / "pack.mcmeta").is_file():
                found["datapacks"].append(path)
            elif found["folder"]:
                raise LabError("TWO_SERVERS", "Explore one server folder at a time")
            else:
                found["folder"] = path
        elif path.suffix == ".sk":
            found["scripts"].append(path)
        elif path.suffix in (".jar", ".zip"):
            try:
                with zipfile.ZipFile(path) as archive:
                    names = set(archive.namelist())
            except zipfile.BadZipFile as error:
                raise LabError("BAD_ARCHIVE", f"Not a readable archive: {path}") from error
            if "pack.mcmeta" in names and any(n.startswith("data/") for n in names) and path.suffix == ".zip":
                found["datapacks"].append(path)
            elif names & {"plugin.yml", "paper-plugin.yml"}:
                found["plugins"].append(path)
            elif names & {"fabric.mod.json", "quilt.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml"}:
                found["mods"].append(path)
            else:
                raise LabError("UNKNOWN_CONTENT", f"Neither a plugin, a mod nor a data pack: {path}")
        else:
            raise LabError("UNKNOWN_CONTENT", f"Cannot tell what this is: {path}")
    return found


def choose_backend(content: dict, wanted: str, accept_eula: bool) -> str:
    if wanted not in BACKENDS:
        raise ValueError("backend must be one of " + ", ".join(BACKENDS))
    if wanted != "auto":
        return wanted
    if content["folder"] or content["mods"] or content["scripts"]:
        return "server"
    if content["plugins"] and content["datapacks"]:
        return "server"
    if not accept_eula:
        return "mock" if content["plugins"] else "datapack"
    return "server"


def _java(version, family, cache, java):
    if java:
        return str(java)
    from ..fastboot import default_cache, default_java
    from ..jdks import cached_runtimes
    from ..runtimes import java_policy
    try:
        needed = java_policy(family or "paper", version)
        cache = default_cache(cache)
        return (cached_runtimes(cache) if cache.exists() else {}).get(str(needed)) or default_java(cache, needed)
    except (LabError, ValueError):
        return default_java(cache)


def _built_server(content, output, family, version, cache, java, memory) -> Path:
    """A new server holding the given content, for when no server folder was given."""
    from ..content_runtime import _place, skript_jar
    from ..fastboot import default_cache
    from ..runtimes import prepare
    cache, plugins = str(default_cache(cache)), list(content["plugins"])
    if content["scripts"]:
        plugins.append(skript_jar(version, cache)[0])
    folder = output / "built-server"
    prepare(family, version, cache, folder, accept_eula=True, plugins=plugins, mods=content["mods"], memory=memory,
            **({"installer_java": java} if family in ("forge", "neoforge", "quilt") else {}))
    for pack in content["datapacks"]:
        _place(pack, folder / "world" / "datapacks" / pack.name)
    for script in content["scripts"]:
        _place(script, folder / "plugins" / "Skript" / "scripts" / script.name)
    return folder


def open_target(paths, output, *, backend="auto", accept_eula=False, family="paper", version=None, cache=None, java=None, memory="2G", start=None,
                allow_external=False, exclude_plugins=(), bridge="auto", bots=None, players=("Alex", "Blair"), balance_command=None, boot_timeout=300):
    """Returns (target, hints, notes). Closing the target stops everything it started."""
    content, output = classify(paths), Path(output).resolve()
    chosen, notes = choose_backend(content, backend, accept_eula), []
    if chosen in ("mock", "datapack"):
        folder = content["folder"]
        if folder:
            info = inspect_server(folder)
            key = "plugins" if chosen == "mock" else "datapacks"
            content[key] += [folder / p["file"] for p in info[key] if p.get("kind") != "library"]
        used, wanted = ("plugins", content["plugins"]) if chosen == "mock" else ("datapacks", content["datapacks"])
        left = [p.name for k in ("plugins", "mods", "datapacks", "scripts") if k != used for p in content[k]]
        if left:
            notes.append(f"The {chosen} backend cannot run: {', '.join(left)}")
        if not wanted:
            raise LabError("NOTHING_TO_EXPLORE", f"The {chosen} backend found no {used} here")
        hints = collect_hints(folder, **{used: () if folder else wanted})
        if chosen == "mock":
            from .targets import MockTarget
            return MockTarget(wanted, root=output / "lab", java=java, players=players), hints, notes
        from .datapack import DatapackTarget
        return DatapackTarget(wanted, players=players), hints, notes

    from ..fastboot import PROJECT_ROOT, default_dist_jar
    from ..lab import Lab
    from .launch import ServerLauncher
    from .targets import ServerTarget
    if not accept_eula and start is None:
        raise LabError("EULA_REQUIRED", "This needs a real Minecraft server. Add --accept-eula if you accept Minecraft's EULA, or use "
                       "--backend mock (plugins) or --backend datapack to try without a server")
    if content["folder"]:
        if any(content[k] for k in ("plugins", "mods", "datapacks", "scripts")):
            raise LabError("MIXED_INPUT", "Give either a server folder or loose content, not both")
        source, workspace = content["folder"], output / "workspace"
        copy = prepare_workspace(source, workspace, allow_external=allow_external, exclude_plugins=exclude_plugins)
        if copy.get("warning"):
            notes.append(copy["warning"])
        if not copy["server"]["version"] and not version:
            raise LabError("VERSION_UNKNOWN", "Could not tell the Minecraft version of this server; pass --server-version")
        if copy["external_allowed"]:
            notes.append("Allowed to reach services outside the copy: " + ", ".join(f"{s['file']} {s.get('key', '')}".strip() for s in copy["external_allowed"]))
    else:
        version = version or "1.21.4"
        workspace = _built_server(content, output, family, version, cache, _java(version, family, cache, java), memory)
    info = inspect_server(workspace)
    version = version or info["version"]
    launcher = ServerLauncher(workspace, accept_eula=accept_eula, java=_java(version, info["family"], cache, java), memory=memory, argv=start, ready_timeout=boot_timeout,
                              bridge_jar=None if bridge in (None, "none") else default_dist_jar("EnsWright-PaperBridge.jar") if bridge == "auto" else bridge)
    driver = Path(bots) if bots else PROJECT_ROOT / "bot-runtime" / "index.mjs"
    if not (driver.parent / "node_modules").is_dir():
        raise LabError("BOTS_MISSING", f"The bot runtime is not installed; run `npm ci` in {driver.parent}")
    lab = Lab(output / "lab")
    target = ServerTarget(launcher, lambda: lab.bots(driver), version=version, players=players, balance_command=balance_command)
    target.notes += launcher.notes
    return target, collect_hints(workspace), notes


def run(paths, output=None, *, known=None, replay=None, on_event=None, settings=None, **where) -> dict:
    """Explore `paths`, or repeat one saved finding when `replay` names its file."""
    paths = [paths] if isinstance(paths, (str, Path)) else list(paths)
    output = Path(output or Path(".enswright") / "explore" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    if output.exists() and any(output.iterdir()):
        raise LabError("OUTPUT_NOT_EMPTY", f"Choose an empty output folder: {output}")
    output.mkdir(parents=True, exist_ok=True)
    events = known if isinstance(known, KnownEvents) or known is None else KnownEvents.load(known)
    options, steps = dict(settings or {}), load_sequence(replay) if replay else None
    target, hints, notes = open_target(paths, output, **where)
    if target.realtime:
        # Each clean start boots a server, so play longer between them and spend fewer on shortening.
        options = {"episode_steps": 150, "replay_budget": 15, "settle_ticks": 1200, **options}
    if steps is None:
        report = explore(target, hints, known=events, players=where.get("players", ("Alex", "Blair")), on_event=on_event, **options)
        report["notes"] = notes + report["notes"]
        from .report import write
        report["files"] = write(report, output)
        return report
    try:
        monitor = Monitor(target, Settings(**options))
        monitor.calibrate()
        found = monitor.replay(steps)
        for finding in found:
            finding.known = events.match(finding) if events else None
        return {"schema": "enswright.explore-replay/v1", "target": target.name, "steps": [s.describe() for s in steps],
                "happened_again": any(f.tier != "info" and not f.known for f in found), "findings": [f.as_dict() for f in found],
                "notes": notes + list(target.notes)}
    finally:
        target.close()


def summary(report: dict) -> str:
    """A few plain lines for the terminal."""
    if "happened_again" in report:
        return "\n".join([("Happened again" if report["happened_again"] else "Did not happen this time") + f" ({len(report['steps'])} steps, {report['target']})",
                          *(f"  [{f['score']}] {f['title']}" for f in report["findings"])])
    count, cover = report["summary"], report["coverage"]
    lines = [f"{count['bugs']} confirmed problems, {count['review']} to review, {count['known']} known events, {count['observations']} observations",
             f"{cover['steps']} actions in {cover['episodes']} runs on the {report['target']} backend; "
             f"{len(cover['commands_tried'])} of {cover['commands_known']} commands and {cover['places_visited']} of {cover['places_known']} places tried"]
    for finding in report["findings"]:
        lines += [f"\n[{finding['score']}] {finding['title']}  ({finding['tier']}, {finding['status']})", *(f"    {i}. {s}" for i, s in enumerate(finding["steps_text"][:12], 1))]
    lines += ["", *(f"Note: {n}" for n in report["notes"]), report["limits"][0]]
    return "\n".join(lines + [f"Report: {report['files']['html']}"] if report.get("files") else lines)
