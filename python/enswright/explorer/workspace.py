"""Work on a copy of an existing server folder; the original is only ever read."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tomllib
import zipfile
from ..errors import LabError

CONFIG_SUFFIXES = {".yml", ".yaml", ".json", ".json5", ".toml", ".properties", ".conf", ".cfg", ".hocon", ".ini", ".env"}
CONFIG_LIMIT = 2 * 1024 * 1024
SKIP_DIRS = {"logs", "crash-reports", "backups", "backup", ".git", "debug"}
SKIP_FILES = {"session.lock"}
WORLD_MARK = "level.dat"

REMOTE_KINDS = ("mysql", "mariadb", "postgresql", "postgres", "mongodb", "mongo", "redis", "sqlserver", "mssql",
                "rabbitmq", "nats", "cockroachdb")
LOCAL_KINDS = ("sqlite", "h2", "yaml", "yml", "json", "file", "flatfile", "flat", "toml", "hocon", "none", "local", "derby", "hsqldb", "nbt")
REMOTE_URL = re.compile(r"(?i)\b(?:jdbc:)?(mysql|mariadb|postgresql|postgres|mongodb(?:\+srv)?|rediss?|sqlserver|amqps?|nats)://")
SELECTOR = re.compile(r"(?i)^(?:type|driver|backend|provider|engine|dialect|method|storage|database|data-?source|messaging-service|"
                      r"(?:storage|database|db|data|save|sql|split-storage|connection)[-_. ]?(?:type|method|mode|driver|engine|backend))$")
HOST_KEY = re.compile(r"(?i)^(?:host|hostname|address|addresses|server|url|uri|ip|connection-?(?:string|uri|url)|jdbc-?url)$")
ENABLE_KEY = re.compile(r"(?i)^(?:enabled?|use|active|(?:use|enable)[-_]?(?:mysql|sql|mariadb|postgres(?:ql)?|mongo(?:db)?|redis|database)|"
                        r"(?:mysql|sql|redis|mongo(?:db)?)[-_]?enabled?)$")
DISCORD_WEBHOOK = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+")
TOKEN_KEY = re.compile(r"(?i)^(?:bot-?token|discord-?token|token)$")


# ------------------------------------------------------------------ config reading

def _clean(value: str) -> str:
    value = value.strip()
    if value[:1] in "\"'":
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value[1:]
    return re.split(r"\s+[#;]", value, maxsplit=1)[0].strip().rstrip(",")


def _walk(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, (*path, str(key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, (*path, str(index)))
    else:
        yield path, "" if value is None else str(value).lower() if isinstance(value, bool) else str(value)


def _indented(text: str):
    """Tolerant key reader for YAML/HOCON/INI: enough for settings, no optional dependency."""
    stack: list[tuple[int, str]] = []
    braces: list[str] = []
    section: tuple[str, ...] = ()
    counters: dict[tuple, int] = {}
    for raw in text.splitlines():
        line = raw.rstrip()
        body = line.strip()
        if not body or body[0] in "#;" or body.startswith("//"):
            continue
        if re.fullmatch(r"\[[^\[\]]+\]", body):
            section, stack = tuple(body[1:-1].split(".")), []
            continue
        if body in ("}", "},", "]", "],"):
            if braces:
                braces.pop()
            continue
        indent = len(line) - len(line.lstrip())
        item = False
        while body.startswith("- "):
            body, item = body[2:].strip(), True
        while stack and (stack[-1][0] >= indent + (1 if item else 0)):
            stack.pop()
        parent = (*section, *braces, *(name for _, name in stack))
        match = re.match(r"^(\"[^\"]+\"|'[^']+'|[\w.\- /]+?)\s*(?:(:|=)(?:\s+|(?=[\"'\d\-{\[])|$)|(?=\{\s*$))(.*)$", body)
        if match is None:
            match = re.match(r"^([\w.\-]+)\s*(=)\s*(.*)$", body)
        if match is None:
            if item:
                counters[parent] = counters.get(parent, -1) + 1
                yield (*parent, str(counters[parent])), _clean(body)
            continue
        key, value = match.group(1).strip().strip("\"'"), (match.group(3) or "").strip()
        if value == "{":
            braces.append(key)
        elif value.startswith("{") and value.endswith("}"):
            for part in value[1:-1].split(","):
                name, sep, rest = part.partition(":")
                if sep:
                    yield (*parent, key, name.strip().strip("\"'")), _clean(rest)
        elif value and not value.startswith(("#", "&", "|", ">")):
            yield (*parent, key), _clean(value)
            if item:
                stack.append((indent, key + "[]"))
        else:
            stack.append((indent, key))


def read_settings(path: str | Path) -> list[tuple[tuple[str, ...], str]]:
    """Flatten one config file into (key path, value) pairs. Unreadable files give an empty list."""
    path = Path(path)
    try:
        if path.stat().st_size > CONFIG_LIMIT:
            return []
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            return list(_walk(json.loads(text)))
        if suffix == ".toml":
            return list(_walk(tomllib.loads(text)))
    except (ValueError, RecursionError):
        pass
    if suffix in (".properties", ".env"):
        pairs = []
        for line in text.splitlines():
            match = re.match(r"^\s*([^#!=:\s][^=:]*?)\s*[=:]\s*(.*)$", line)
            if match:
                pairs.append(((match.group(1),), match.group(2).strip().strip("\"'").replace("\\:", ":")))
        return pairs
    return list(_indented(text))


# ------------------------------------------------------------------ outside services

def external_services(settings, source: str) -> list[dict]:
    """Active settings that would let the copy touch something real. Local addresses count as well."""
    found: list[dict] = []
    groups: dict[tuple, dict[str, str]] = {}
    for path, value in settings:
        if path:
            groups.setdefault(path[:-1], {})[path[-1]] = value

    def kind_of(value: str, choices) -> str | None:
        word = value.strip().lower()
        return next((k for k in choices if re.fullmatch(re.escape(k) + r"(?:[-_ ]?\w*)?", word)), None)

    def disabled(parent: tuple) -> bool:
        for depth in range(len(parent), -1, -1):
            for key, value in groups.get(parent[:depth], {}).items():
                if not ENABLE_KEY.match(key) or value.strip().lower() not in ("false", "no", "off", "0"):
                    continue
                # A bare "enabled: false" only speaks for its own section, not for the whole file.
                if depth == len(parent) and depth or re.search(r"(?i)sql|mongo|redis|database|postgres|mariadb", key):
                    return True
        return False

    def selector(parent: tuple) -> str | None:
        """'remote', 'local' or None, from the nearest storage-type key."""
        for depth in range(len(parent), -1, -1):
            for key, value in groups.get(parent[:depth], {}).items():
                if SELECTOR.match(key):
                    if kind_of(value, REMOTE_KINDS):
                        return "remote"
                    if kind_of(value, LOCAL_KINDS):
                        return "local"
        return None

    def add(path, kind, category):
        entry = {"file": source, "key": ".".join(path), "kind": kind, "category": category}
        if entry not in found:
            found.append(entry)

    for path, value in settings:
        if not path or not value:
            continue
        parent, key = path[:-1], path[-1]
        if DISCORD_WEBHOOK.search(value) or (TOKEN_KEY.match(key) and re.fullmatch(r"[\w-]{20,}\.[\w-]{5,}\.[\w-]{20,}", value)):
            if not disabled(parent):
                add(path, "discord", "service")
            continue
        url = REMOTE_URL.search(value)
        if url and not disabled(parent) and selector(parent) != "local":
            add(path, url.group(1).lower(), "database")
            continue
        if SELECTOR.match(key) and kind_of(value, REMOTE_KINDS) and not disabled(parent):
            add(path, kind_of(value, REMOTE_KINDS), "database")
            continue
        if ENABLE_KEY.match(key) and value.strip().lower() in ("true", "yes", "on", "1"):
            named = next((k for k in ("mysql", "mariadb", "postgres", "mongo", "redis") if k in ".".join(path).lower()), None)
            if named:
                add(path, named, "database")
            continue
        if HOST_KEY.match(key):
            named = next((k for part in parent for k in REMOTE_KINDS if k in part.lower()), None)
            section = groups.get(parent, {})
            looks_like_db = named or ({"username", "user", "password"} & {k.lower() for k in section}
                                      and {"database", "db", "dbname", "database-name", "schema"} & {k.lower() for k in section})
            if looks_like_db and not disabled(parent) and selector(parent) != "local":
                add(path, named or "unknown", "database")
    return found


# ------------------------------------------------------------------ inspection

def _descriptor(jar: Path) -> dict | None:
    """Name, version and kind of one plugin or mod archive."""
    try:
        with zipfile.ZipFile(jar) as z:
            names = set(z.namelist())

            def text(name):
                return z.read(name).decode("utf-8", errors="replace") if z.getinfo(name).file_size <= CONFIG_LIMIT else ""
            for name, kind in (("paper-plugin.yml", "plugin"), ("plugin.yml", "plugin"), ("bungee.yml", "proxy-plugin")):
                if name in names:
                    fields = {p[0]: v for p, v in _indented(text(name)) if len(p) == 1}
                    return {"kind": kind, "name": fields.get("name", jar.stem), "version": fields.get("version")}
            if "velocity-plugin.json" in names:
                data = json.loads(text("velocity-plugin.json"))
                return {"kind": "proxy-plugin", "name": data.get("id", jar.stem), "version": data.get("version")}
            for name in ("fabric.mod.json", "quilt.mod.json"):
                if name in names:
                    data = json.loads(text(name), strict=False)
                    data = data.get("quilt_loader", data)
                    return {"kind": "mod", "name": data.get("id", jar.stem), "version": data.get("version")}
            for name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if name in names:
                    mods = tomllib.loads(text(name)).get("mods") or [{}]
                    return {"kind": "mod", "name": mods[0].get("modId", jar.stem), "version": mods[0].get("version")}
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, AttributeError):
        return {"kind": "unreadable", "name": jar.stem, "version": None}
    return None


FAMILY_NAMES = ("folia", "purpur", "pufferfish", "leaf", "paper", "spigot", "craftbukkit", "mohist", "arclight", "neoforge", "forge",
                "quilt", "fabric", "velocity", "waterfall", "bungeecord", "spongevanilla")
VERSION = re.compile(r"(?<![\d.])(1\.\d{1,2}(?:\.\d{1,2})?|2\d\.\d{1,2}(?:\.\d{1,2})?)(?![\d])")


def _detect(root: Path) -> dict:
    family = version = None
    evidence, jars = [], sorted(root.glob("*.jar"), key=lambda p: (-p.stat().st_size, p.name))
    launcher = None

    def learn(f, v, why):
        nonlocal family, version
        if f and not family:
            family = f
            evidence.append(f"family: {why}")
        if v and not version:
            version = v
            evidence.append(f"version: {why}")

    for folder, name in (("neoforged/neoforge", "neoforge"), ("minecraftforge/forge", "forge")):
        for entry in sorted((root / "libraries/net" / folder).glob("*"), reverse=True):
            found = VERSION.match(entry.name) if name == "forge" else None
            if name == "neoforge" and (part := re.match(r"(\d+)\.(\d+)", entry.name)):
                guess = f"1.{part[1]}" + (f".{part[2]}" if part[2] != "0" else "") if int(part[1]) < 26 else f"{part[1]}.{part[2]}"
                learn(name, guess, entry.name)
            learn(name, found.group(1) if found else None, entry.name)
    if (root / ".fabric").is_dir() or any("fabric-server" in j.name for j in jars):
        learn("fabric", None, "fabric launcher")
    if (root / "quilt-server-launch.jar").is_file():
        learn("quilt", None, "quilt launcher")
    for jar in jars:
        low = jar.name.lower()
        named = next((f for f in FAMILY_NAMES if f in low), None)
        found = VERSION.search(jar.name)
        try:
            with zipfile.ZipFile(jar) as z:
                names = set(z.namelist())
                if "version.json" in names:
                    data = json.loads(z.read("version.json"))
                    learn(None, str(data.get("id") or "").split("-")[0] or None, f"{jar.name}!version.json")
                    launcher = launcher or jar.name
                if "META-INF/MANIFEST.MF" in names and not named:
                    manifest = z.read("META-INF/MANIFEST.MF").decode("utf-8", errors="replace").lower()
                    named = next((f for f in FAMILY_NAMES if f in manifest), None)
                    if named is None and "net.minecraft.bundler.main" in manifest:
                        named = "vanilla"
        except (OSError, ValueError, zipfile.BadZipFile):
            continue
        if named:
            launcher = launcher or jar.name
        learn(named, found.group(1) if found and named else None, jar.name)
    for name in ("version_history.json",):
        try:
            text = json.loads((root / name).read_text(encoding="utf-8")).get("currentVersion", "")
            found = re.search(r"MC: ([\d.]+)", text) or VERSION.search(text)
            learn(next((f for f in FAMILY_NAMES if f in text.lower()), None), found.group(1) if found else None, name)
        except (OSError, ValueError, AttributeError):
            pass
    for entry in sorted((root / "versions").glob("*")) if (root / "versions").is_dir() else ():
        if entry.is_dir() and VERSION.fullmatch(entry.name):
            learn(None, entry.name, f"versions/{entry.name}")
    config = root / "config"
    if family in (None, "paper") and (config / "paper-global.yml").is_file():
        learn("purpur" if (root / "purpur.yml").is_file() else "paper", None, "config/paper-global.yml")
    if family is None:
        for name, value in (("purpur.yml", "purpur"), ("paper.yml", "paper"), ("spigot.yml", "spigot"), ("bukkit.yml", "craftbukkit"), ("velocity.toml", "velocity")):
            if (root / name).is_file():
                learn(value, None, name)
                break
    return {"family": family, "version": version, "launcher": launcher, "evidence": evidence}


def _properties(root: Path) -> dict[str, str]:
    return {p[0]: v for p, v in read_settings(root / "server.properties")}


def _worlds(root: Path) -> list[Path]:
    return sorted(p.parent for p in root.glob("*/" + WORLD_MARK))


def _config_files(root: Path):
    worlds = {w.name for w in _worlds(root)}
    for base, dirs, files in os.walk(root):
        relative = Path(base).relative_to(root)
        if relative.parts and relative.parts[0] in worlds:
            dirs[:] = [d for d in dirs if d == "serverconfig"] if len(relative.parts) == 1 else dirs
            if len(relative.parts) == 1:
                continue
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d not in ("libraries", "versions", "cache", "node_modules"))
        for name in sorted(files):
            if Path(name).suffix.lower() in CONFIG_SUFFIXES or name == ".env":
                yield Path(base) / name


def inspect_server(folder: str | Path) -> dict:
    """Describe an existing server folder without starting or changing anything."""
    root = Path(folder).resolve()
    if not root.is_dir():
        raise LabError("SERVER_FOLDER_MISSING", f"Not a folder: {root}")
    detected = _detect(root)
    content = {"plugins": [], "mods": [], "datapacks": [], "scripts": []}
    for folder_name, key in (("plugins", "plugins"), ("mods", "mods")):
        for jar in sorted((root / folder_name).glob("*.jar")):
            content[key].append({"file": f"{folder_name}/{jar.name}", **(_descriptor(jar) or {"kind": "library", "name": jar.stem, "version": None})})
    for world in _worlds(root):
        for pack in sorted((world / "datapacks").glob("*")):
            if pack.is_dir() and (pack / "pack.mcmeta").is_file() or pack.suffix == ".zip":
                content["datapacks"].append({"file": pack.relative_to(root).as_posix(), "name": pack.name})
    for script in sorted((root / "plugins/Skript/scripts").rglob("*.sk")):
        if not script.name.startswith("-"):
            content["scripts"].append({"file": script.relative_to(root).as_posix(), "name": script.name})
    services, escapes = [], []
    properties = _properties(root)
    for path in _config_files(root):
        services.extend(external_services(read_settings(path), path.relative_to(root).as_posix()))
    for key, value in [("level-name", properties.get("level-name", "world"))] + \
            [(".".join(p), v) for p, v in read_settings(root / "bukkit.yml") if p[-1] == "world-container"]:
        if value and (Path(value).is_absolute() or re.match(r"^[A-Za-z]:[\\/]", value) or ".." in re.split(r"[\\/]", value)):
            escapes.append({"key": key, "value": value})
    if not detected["family"] and not any(content.values()):
        raise LabError("NOT_A_SERVER", f"No server software or content recognised in {root}")
    return {"schema": "enswright.server-folder/v1", "path": str(root), **detected, **content,
            "worlds": [w.name for w in _worlds(root)], "external_services": services, "outside_paths": escapes,
            "limits": ["Settings are read from known text formats; a plugin may keep a connection somewhere this cannot see"]}


# ------------------------------------------------------------------ copy

def fingerprint(folder: str | Path) -> dict:
    """Cheap identity of a tree: relative path, size and mtime of each file, without following links."""
    root, digest, count, size = Path(folder), hashlib.sha256(), 0, 0
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = Path(base) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            count, size = count + 1, size + info.st_size
            digest.update(f"{path.relative_to(root).as_posix()}\0{info.st_size}\0{info.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
    return {"digest": digest.hexdigest(), "files": count, "bytes": size}


def _set_properties(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    left = dict(values)
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in left and not line.lstrip().startswith("#"):
            lines[index] = f"{key}={left.pop(key)}"
    path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in left.items())]) + "\n", encoding="utf-8")


def _set_flag(path: Path, dotted: tuple[str, ...], value: str) -> bool:
    """Change one nested YAML scalar in place, keeping comments and layout."""
    if not path.is_file():
        return False
    lines, stack = path.read_text(encoding="utf-8", errors="replace").splitlines(), []
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)([\w.\-]+):(\s*)(.*)$", line)
        if not match:
            continue
        indent = len(match.group(1))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, match.group(2)))
        if tuple(name for _, name in stack) == dotted:
            if match.group(4).strip().lower() == value:
                return False
            lines[index] = f"{match.group(1)}{match.group(2)}: {value}"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def prepare_workspace(source: str | Path, destination: str | Path, *, allow_external: bool = False, exclude_plugins=(),
                      max_bytes: int = 20 * 1024 ** 3, game_port: int | None = None) -> dict:
    """Copy a server folder so it can be broken safely. Refuses when the copy could still reach real data."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    info = inspect_server(source)
    if destination == source or source in destination.parents or destination in source.parents:
        raise LabError("WORKSPACE_OVERLAP", "The workspace must be outside the original server folder")
    if destination.exists() and any(destination.iterdir()):
        raise LabError("WORKSPACE_NOT_EMPTY", f"Choose an empty workspace folder: {destination}")
    if info["outside_paths"]:
        raise LabError("WORLD_OUTSIDE_FOLDER", "The server keeps its world outside its own folder, so a copy would still write to the "
                       "original world", info["outside_paths"])
    wanted = {name.lower() for name in exclude_plugins}
    removed = [p for p in info["plugins"] if p["name"].lower() in wanted]
    missing = wanted - {p["name"].lower() for p in removed}
    if missing:
        raise LabError("UNKNOWN_PLUGIN", "exclude_plugins names no installed plugin: " + ", ".join(sorted(missing)))
    prefixes = tuple(f"plugins/{p['name'].lower()}/" for p in removed)
    services = [s for s in info["external_services"] if not (prefixes and s["file"].lower().startswith(prefixes))]
    if services and not allow_external:
        raise LabError("EXTERNAL_SERVICES", "The copy would still talk to a database or service outside the folder. Point these settings "
                       "at a test copy, leave the plugin out, or allow it explicitly.", services)

    before = fingerprint(source)
    if before["bytes"] > max_bytes:
        raise LabError("SERVER_TOO_LARGE", f"The folder holds {before['bytes']} bytes; the limit is {max_bytes}")
    destination.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(destination).free < before["bytes"] * 1.1:
        raise LabError("DISK_FULL", "Not enough free space for a copy of the server")
    dropped = {(source / p["file"]) for p in removed}

    def ignore(folder, names):
        here = Path(folder)
        skip = set(names) & SKIP_FILES
        if here == source:
            skip |= set(names) & SKIP_DIRS
        return skip | {n for n in names if here / n in dropped or (here / n).is_socket() or (here / n).is_fifo()}
    # Links are followed, so the copy never holds a path back into the original.
    shutil.copytree(source, destination, dirs_exist_ok=True, ignore=ignore, symlinks=False)

    from ..lab import unused_port
    port = game_port or unused_port()
    changes = {"server-ip": "127.0.0.1", "server-port": str(port), "query.port": str(port), "online-mode": "false", "enable-rcon": "false",
               "enable-query": "false", "white-list": "false", "enforce-whitelist": "false", "enforce-secure-profile": "false",
               "spawn-protection": "0", "resource-pack": "", "require-resource-pack": "false", "max-tick-time": "-1"}
    _set_properties(destination / "server.properties", changes)
    edited = ["server.properties"]
    for file, key, value in (("config/paper-global.yml", ("proxies", "velocity", "enabled"), "false"),
                             ("paper.yml", ("settings", "velocity-support", "enabled"), "false"),
                             ("spigot.yml", ("settings", "bungeecord"), "false")):
        if _set_flag(destination / file, key, value):
            edited.append(f"{file}: {'.'.join(key)}={value}")
    after = fingerprint(source)
    report = {"schema": "enswright.workspace/v1", "source": str(source), "workspace": str(destination), "game_port": port,
              "server": info, "excluded_plugins": [p["name"] for p in removed], "external_allowed": services,
              "changed_in_copy": edited, "source_unchanged": before == after, "source_fingerprint": after}
    if before != after:
        report["warning"] = "The original changed while it was copied, probably because the server is running; stop it for a consistent copy"
    return report
