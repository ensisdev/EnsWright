"""Static validation for everything a Minecraft server loads besides its own JAR.

Plugins (Bukkit/Paper/Bungee/Velocity descriptors), mods (Fabric/Quilt/Forge/NeoForge metadata), data packs,
resource packs, Skript scripts, .mcfunction files and arbitrary YAML/JSON configuration.
Findings are static evidence; the runtime smoke test (content_runtime.smoke) is what proves a server loads them.
"""
import difflib, io, json, re, tomllib, zipfile
from pathlib import Path

try:
    import yaml
except ImportError:  # Core SDK stays dependency-free; YAML checks degrade to syntax heuristics.
    yaml = None

MAX_FILE = 4 * 1024 * 1024
MAX_ENTRIES = 50000


class Report:
    def __init__(self, target):
        self.target, self.findings, self.kinds = str(target), [], []

    def add(self, severity, code, message, file=None, line=None):
        self.findings.append({"severity": severity, "code": code, "message": message, "file": file, "line": line})

    def result(self, facts=None):
        counts = {s: sum(1 for f in self.findings if f["severity"] == s) for s in ("error", "warning", "info")}
        return {"schema": "enswright.content-lint/v1", "target": self.target, "kinds": self.kinds, "passed": counts["error"] == 0,
                "counts": counts, "findings": self.findings, "facts": facts or {},
                "limits": ["Static checks only; a runtime smoke test proves the server actually loads the content",
                           "Skript and .mcfunction checks are structural heuristics, not the real parsers",
                           *([] if yaml else ["PyYAML not installed: YAML is checked heuristically (pip install enswright[content])"])]}


# ---------------------------------------------------------------- versions and facts

def parse_version(text):
    match = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text).strip())
    return tuple(int(x or 0) for x in match.groups()) if match else None


LEGACY_PACKS = [((1, 8), (1, 8, 9), 1, None), ((1, 9), (1, 10, 2), 2, None), ((1, 11), (1, 12, 2), 3, None), ((1, 13), (1, 13, 2), 4, 4)]


def version_facts(version, cache):
    """Protocol, pack formats and Java from Mojang's own server JAR (1.14+), or the fixed pre-1.14 table."""
    parsed = parse_version(version)
    if parsed and parsed < (1, 14):
        for low, high, resource, data in LEGACY_PACKS:
            if low <= parsed <= high:
                return {"version": version, "resource_pack": resource, "data_pack": data, "basis": "fixed table for versions without version.json"}
        raise ValueError("Unsupported legacy version " + version)
    from .runtimes import resolve
    artifact = resolve("vanilla", version, cache)
    with zipfile.ZipFile(artifact["server_jar"]) as jar:
        info = json.loads(jar.read("version.json"))
    pack = info.get("pack_version", {})
    pick = lambda key: pack.get(key, pack.get(key + "_major")) if isinstance(pack, dict) else pack
    return {"version": version, "protocol": info.get("protocol_version"), "resource_pack": pick("resource"), "data_pack": pick("data"),
            "java": info.get("java_version"), "world_version": info.get("world_version"), "basis": "Mojang server JAR version.json"}


def _fabric_predicate(predicate, version):
    predicate = predicate.strip()
    if predicate in ("", "*"):
        return True
    match = re.fullmatch(r"(>=|<=|>|<|=|~|\^)?\s*([0-9][0-9.xX*]*)([-+].*)?", predicate)
    if not match:
        return None
    op, raw, suffix = match.group(1) or "=", match.group(2), match.group(3) or ""
    if suffix.startswith("-"):
        # "1.21.4-" is a pre-release of 1.21.4: below the release, above 1.21.3. Releases never equal it.
        target = parse_version(raw)
        if target is None:
            return None
        return {">": version >= target, ">=": version >= target, "<": version < target, "<=": version < target}.get(op, False if op == "=" else None)
    if any(c in raw for c in "xX*"):
        prefix = [p for p in raw.split(".") if p not in ("x", "X", "*")]
        return list(version[:len(prefix)]) == [int(p) for p in prefix]
    target = parse_version(raw)
    if target is None:
        return None
    if op == "=":
        return version == target
    if op == ">=":
        return version >= target
    if op == "<=":
        return version <= target
    if op == ">":
        return version > target
    if op == "<":
        return version < target
    if op == "~":
        return target <= version < (target[0], target[1] + 1, 0)
    return target <= version < (target[0] + 1, 0, 0)


def fabric_matches(spec, version):
    """Fabric dependency predicate (string = AND of space-separated parts, list = OR). None when undecidable."""
    if isinstance(spec, list):
        results = [fabric_matches(s, version) for s in spec]
        return True if True in results else None if None in results else False
    results = [_fabric_predicate(p, version) for p in str(spec).split()]
    return None if None in results else all(results)


def maven_matches(spec, version):
    """Maven version range used by Forge/NeoForge mods.toml. Bare versions are soft requirements (None)."""
    spec = str(spec).strip()
    if not spec or spec == "*":
        return True
    ranges = re.findall(r"([\[(])\s*([^,\])]*)\s*(?:,\s*([^\])]*))?\s*([\])])", spec)
    if not ranges:
        return None
    for lo_b, low, high, hi_b in ranges:
        single = high is None or (high == "" and "," not in spec[spec.find(lo_b):])
        low_v, high_v = parse_version(low) if low else None, parse_version(high) if high else None
        if lo_b == "[" and hi_b == "]" and low and not re.search(r",", spec):
            if version == low_v:
                return True
            continue
        ok = (low_v is None or (version >= low_v if lo_b == "[" else version > low_v)) and \
             (high_v is None or (version <= high_v if hi_b == "]" else version < high_v))
        if ok:
            return True
    return False


# ---------------------------------------------------------------- text loading

def _decode(data, report, name):
    if data is None:
        report.add("info", "FILE_TOO_LARGE_TO_CHECK", f"Larger than {MAX_FILE // 1048576} MiB; content not checked", name)
        return ""
    if data.startswith(b"\xef\xbb\xbf"):
        report.add("warning", "UTF8_BOM", "File starts with a UTF-8 byte order mark; some loaders read it as part of the first key", name, 1)
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        report.add("error", "NOT_UTF8", f"Not valid UTF-8 (byte {error.start}); save the file as UTF-8", name)
        return data.decode("utf-8", errors="replace")
    if "\ufffd" in text:
        line = text[:text.index("\ufffd")].count("\n") + 1
        report.add("error", "REPLACEMENT_CHARACTER", "Contains U+FFFD: text was already corrupted by a wrong encoding conversion", name, line)
    return text


if yaml:
    class _UniqueLoader(yaml.SafeLoader):
        pass

    def _construct_mapping(loader, node, deep=False):
        seen = {}
        for key_node, _ in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r} (first on line {seen[key]})", key_node.start_mark)
            seen[key] = key_node.start_mark.line + 1
        return yaml.SafeLoader.construct_mapping(loader, node, deep)

    _UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_yaml(text, report, name):
    for number, line in enumerate(text.splitlines(), 1):
        if "\t" in line[:len(line) - len(line.lstrip())]:
            report.add("error", "YAML_TAB_INDENT", "YAML forbids tab characters in indentation", name, number)
            return None
    if yaml is None:
        return None
    try:
        return yaml.load(text, Loader=_UniqueLoader)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
        code = "YAML_DUPLICATE_KEY" if "duplicate key" in str(error) else "YAML_SYNTAX"
        report.add("error", code, str(getattr(error, "problem", None) or error).strip(), name, mark.line + 1 if mark else None)
        return None


def lenient_json(text):
    """Normalises what Minecraft's lenient Gson reader accepts in packs: comments, unquoted names and
    literals, single-quoted strings and trailing commas. Returns parsed data or raises ValueError."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            quote, j, buf = c, i + 1, []
            while j < n and text[j] != quote:
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j:j + 2]); j += 2; continue
                buf.append('\\"' if text[j] == '"' else text[j]); j += 1
            if j >= n:
                raise ValueError("unterminated string")
            out.append('"' + "".join(buf) + '"'); i = j + 1
        elif text.startswith("//", i) or c == "#":
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise ValueError("unterminated comment")
            i = end + 2
        elif re.match(r"[A-Za-z0-9_.+\-]", c):
            match = re.match(r"[A-Za-z0-9_.+\-]+", text[i:])
            word = match.group(0)
            is_literal = word in ("true", "false", "null") or re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?", word)
            out.append(word if is_literal else json.dumps(word)); i += len(word)
        else:
            out.append(c); i += 1
    normalised = re.sub(r",\s*([}\]])", r"\1", "".join(out))
    return json.loads(normalised, strict=False)


def load_json(text, report, name, lenient=False):
    if text == "" and any(f["code"] == "FILE_TOO_LARGE_TO_CHECK" and f["file"] == name for f in report.findings):
        return None
    if not text.strip():
        report.add("warning" if lenient else "error", "JSON_EMPTY", "File is empty; the game skips it with a load warning", name, 1)
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        if lenient:
            try:
                try:
                    data = json.loads(text, strict=False)  # Gson accepts raw control characters inside strings.
                except json.JSONDecodeError:
                    data = lenient_json(text)
                report.add("warning", "JSON_NONSTANDARD", f"Not strict JSON ({error.msg}, line {error.lineno}); Minecraft's lenient reader accepts it, other tools may not", name, error.lineno)
                return data
            except (ValueError, json.JSONDecodeError):
                pass
        report.add("error", "JSON_SYNTAX", error.msg, name, error.lineno)
        return None


def _unknown_keys(data, known, report, name, code):
    for key in data:
        if key not in known:
            close = difflib.get_close_matches(str(key), known, n=1, cutoff=0.75)
            report.add("warning", code, f"Unknown key {key!r}" + (f"; did you mean {close[0]!r}?" if close else ""), name)


# ---------------------------------------------------------------- plugin descriptors

BUKKIT_KEYS = ["name", "version", "main", "description", "api-version", "load", "author", "authors", "contributors", "website",
               "depend", "softdepend", "loadbefore", "prefix", "commands", "permissions", "default-permission", "libraries",
               "folia-supported", "provides", "paper-plugin-loader", "paper-skip-libraries"]
PAPER_KEYS = ["name", "version", "main", "description", "api-version", "bootstrapper", "loader", "author", "authors", "contributors",
              "website", "prefix", "load", "dependencies", "permissions", "default-permission", "folia-supported", "provides", "has-open-classloader"]
CLASS = re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)+")


def _string_list(value, report, name, key):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        report.add("error", "DESCRIPTOR_TYPE", f"{key} must be a list of plugin names", name)
        return []
    return value


def _class_exists(cls, classes, report, name, key):
    if not isinstance(cls, str) or not CLASS.fullmatch(cls):
        report.add("error", "DESCRIPTOR_CLASS", f"{key} must be a fully qualified class name, got {cls!r}", name)
    elif classes is not None and cls not in classes:
        report.add("error", "MAIN_CLASS_MISSING", f"{key} class {cls} is not in the JAR", name)


def lint_bukkit(data, report, name, classes, version):
    if not isinstance(data, dict):
        report.add("error", "DESCRIPTOR_TYPE", "plugin.yml must be a mapping", name)
        return {}
    _unknown_keys(data, BUKKIT_KEYS, report, name, "UNKNOWN_KEY")
    for key in ("name", "version", "main"):
        if key not in data:
            report.add("error", "DESCRIPTOR_REQUIRED", f"Missing required key {key!r}", name)
    if "name" in data and not re.fullmatch(r"[A-Za-z0-9 _.-]+", str(data["name"])):
        report.add("error", "PLUGIN_NAME", "Plugin name may only contain letters, digits, space, _ . -", name)
    if " " in str(data.get("name", "")):
        report.add("warning", "PLUGIN_NAME_SPACE", "Spaces in plugin names are replaced by underscores in the data folder", name)
    if "main" in data:
        _class_exists(data["main"], classes, report, name, "main")
        if str(data["main"]).startswith(("org.bukkit.", "net.minecraft.", "io.papermc.")):
            report.add("error", "MAIN_RESERVED_PACKAGE", "main may not live in a server package", name)
    api = data.get("api-version")
    if api is not None:
        api_v = parse_version(str(api))
        if api_v is None:
            report.add("error", "API_VERSION", f"api-version {api!r} is not a version", name)
        elif api_v < (1, 13):
            report.add("error", "API_VERSION", "api-version below 1.13 is rejected by the server", name)
        elif version and parse_version(version) and parse_version(version) < (1, 13):
            report.add("info", "API_VERSION_IGNORED", "Pre-1.13 servers ignore api-version", name)
        elif version and parse_version(version) and parse_version(version) < api_v:
            report.add("error", "API_VERSION_TOO_NEW", f"api-version {api} is newer than the target server {version}; the plugin will not load", name)
    elif version and parse_version(version) and parse_version(version) >= (1, 13):
        report.add("warning", "API_VERSION_MISSING", "No api-version: the server loads the plugin in legacy material mode", name)
    if data.get("load") not in (None, "STARTUP", "POSTWORLD"):
        report.add("error", "LOAD_ORDER", "load must be STARTUP or POSTWORLD", name)
    own = str(data.get("name", ""))
    for key in ("depend", "softdepend", "loadbefore"):
        if own and own in _string_list(data.get(key), report, name, key):
            report.add("error", "SELF_DEPENDENCY", f"{key} lists the plugin itself", name)
    commands = data.get("commands") or {}
    if not isinstance(commands, dict):
        report.add("error", "COMMANDS_TYPE", "commands must be a mapping", name)
    else:
        for command, spec in commands.items():
            if not re.fullmatch(r"[^\s:/]+", str(command)):
                report.add("error", "COMMAND_NAME", f"Command {command!r} contains spaces, ':' or '/'", name)
            if spec is not None and not isinstance(spec, dict):
                report.add("error", "COMMAND_TYPE", f"Command {command!r} must map to a section", name)
            elif spec:
                _unknown_keys(spec, ["description", "usage", "aliases", "permission", "permission-message"], report, name, "UNKNOWN_COMMAND_KEY")
    permissions = data.get("permissions") or {}
    if isinstance(permissions, dict):
        for node, spec in permissions.items():
            if isinstance(spec, dict) and spec.get("default") not in (None, True, False, "true", "false", "op", "not op", "notop", "!op", "isop", "admin", "notadmin"):
                report.add("error", "PERMISSION_DEFAULT", f"Permission {node} has invalid default {spec.get('default')!r}", name)
    return {"name": data.get("name"), "main": data.get("main"), "api_version": api}


def lint_paper(data, report, name, classes, version):
    if not isinstance(data, dict):
        report.add("error", "DESCRIPTOR_TYPE", "paper-plugin.yml must be a mapping", name)
        return {}
    _unknown_keys(data, PAPER_KEYS, report, name, "UNKNOWN_KEY")
    for key in ("name", "version", "main", "api-version"):
        if key not in data:
            report.add("error", "DESCRIPTOR_REQUIRED", f"Missing required key {key!r} (Paper plugins require api-version)", name)
    for key in ("main", "bootstrapper", "loader"):
        if key in data:
            _class_exists(data[key], classes, report, name, key)
    if "commands" in data:
        report.add("error", "PAPER_COMMANDS", "Paper plugins cannot declare commands in the descriptor; register them in code", name)
    dependencies = data.get("dependencies") or {}
    for phase, entries in (dependencies.items() if isinstance(dependencies, dict) else []):
        if phase not in ("bootstrap", "server"):
            report.add("error", "PAPER_DEPENDENCY_PHASE", f"Unknown dependency phase {phase!r}", name)
        for dep, spec in (entries or {}).items():
            if isinstance(spec, dict):
                if spec.get("load") not in (None, "BEFORE", "AFTER", "OMIT"):
                    report.add("error", "PAPER_DEPENDENCY_LOAD", f"{dep}: load must be BEFORE, AFTER or OMIT", name)
                _unknown_keys(spec, ["load", "required", "join-classpath"], report, name, "UNKNOWN_DEPENDENCY_KEY")
    api = parse_version(str(data.get("api-version", "")))
    if api and version and parse_version(version) and parse_version(version) < api:
        report.add("error", "API_VERSION_TOO_NEW", f"api-version {data.get('api-version')} is newer than the target server {version}", name)
    return {"name": data.get("name"), "main": data.get("main"), "api_version": data.get("api-version")}


def lint_bungee(data, report, name, classes):
    if not isinstance(data, dict):
        report.add("error", "DESCRIPTOR_TYPE", "bungee.yml must be a mapping", name)
        return {}
    _unknown_keys(data, ["name", "main", "version", "author", "description", "depends", "softDepends", "libraries"], report, name, "UNKNOWN_KEY")
    for key in ("name", "main"):
        if key not in data:
            report.add("error", "DESCRIPTOR_REQUIRED", f"Missing required key {key!r}", name)
    if "main" in data:
        _class_exists(data["main"], classes, report, name, "main")
    return {"name": data.get("name"), "main": data.get("main")}


def lint_velocity(data, report, name, classes):
    if not isinstance(data, dict):
        report.add("error", "DESCRIPTOR_TYPE", "velocity-plugin.json must be an object", name)
        return {}
    if not re.fullmatch(r"[a-z][a-z0-9-_]{0,63}", str(data.get("id", ""))):
        report.add("error", "VELOCITY_ID", "id must start with a lowercase letter and contain only a-z 0-9 - _ (max 64)", name)
    if "main" not in data:
        report.add("error", "DESCRIPTOR_REQUIRED", "Missing main", name)
    else:
        _class_exists(data["main"], classes, report, name, "main")
    for dep in data.get("dependencies", []) or []:
        if not isinstance(dep, dict) or "id" not in dep:
            report.add("error", "VELOCITY_DEPENDENCY", "Each dependency needs an id", name)
    return {"name": data.get("name"), "id": data.get("id"), "main": data.get("main")}


# ---------------------------------------------------------------- mod metadata

def lint_fabric(data, report, name, names, version):
    if not isinstance(data, dict):
        report.add("error", "DESCRIPTOR_TYPE", "fabric.mod.json must be an object", name)
        return {}
    if data.get("schemaVersion") != 1:
        report.add("warning", "FABRIC_SCHEMA", "schemaVersion should be 1", name)
    if not re.fullmatch(r"[a-z][a-z0-9-_]{1,63}", str(data.get("id", ""))):
        report.add("error", "FABRIC_ID", "id must match [a-z][a-z0-9-_]{1,63}", name)
    if "version" not in data:
        report.add("error", "DESCRIPTOR_REQUIRED", "Missing version", name)
    if data.get("environment", "*") not in ("*", "client", "server"):
        report.add("error", "FABRIC_ENVIRONMENT", "environment must be *, client or server", name)
    if data.get("environment") == "client":
        report.add("warning", "CLIENT_ONLY_MOD", "Client-only mod: a dedicated server will not load it", name)
    for entry in data.get("mixins", []) or []:
        config = entry if isinstance(entry, str) else entry.get("config") if isinstance(entry, dict) else None
        if names is not None and config and config not in names:
            report.add("error", "MIXIN_CONFIG_MISSING", f"Mixin config {config} is not in the JAR", name)
    target = parse_version(version) if version else None
    depends = data.get("depends") or {}
    if target and isinstance(depends, dict) and "minecraft" in depends:
        verdict = fabric_matches(depends["minecraft"], target)
        if verdict is False:
            report.add("error", "MOD_GAME_VERSION", f"Mod requires minecraft {depends['minecraft']!r}, not {version}", name)
        elif verdict is None:
            report.add("info", "MOD_GAME_VERSION_UNDECIDED", f"Could not evaluate minecraft requirement {depends['minecraft']!r}", name)
    return {"id": data.get("id"), "loader": "fabric", "minecraft": depends.get("minecraft") if isinstance(depends, dict) else None}


def lint_quilt(data, report, name, version):
    loader = (data or {}).get("quilt_loader") if isinstance(data, dict) else None
    if not isinstance(loader, dict):
        report.add("error", "QUILT_LOADER", "quilt.mod.json needs a quilt_loader object", name)
        return {}
    for key in ("group", "id", "version"):
        if key not in loader:
            report.add("error", "DESCRIPTOR_REQUIRED", f"quilt_loader.{key} is required", name)
    return {"id": loader.get("id"), "loader": "quilt"}


def lint_mods_toml(text, report, name, version, loader):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        report.add("error", "TOML_SYNTAX", str(error), name)
        return {}
    for key in ("modLoader", "loaderVersion", "license"):
        if key not in data:
            report.add("error", "DESCRIPTOR_REQUIRED", f"Missing {key}", name)
    mods = data.get("mods") or []
    if not mods:
        report.add("error", "DESCRIPTOR_REQUIRED", "No [[mods]] entries", name)
    ids = []
    for mod in mods:
        mod_id = str(mod.get("modId", ""))
        ids.append(mod_id)
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", mod_id):
            report.add("error", "MOD_ID", f"modId {mod_id!r} must match [a-z][a-z0-9_]{{1,63}}", name)
    target = parse_version(version) if version else None
    for owner, deps in (data.get("dependencies") or {}).items():
        for dep in deps if isinstance(deps, list) else []:
            if dep.get("modId") == "minecraft" and target:
                verdict = maven_matches(dep.get("versionRange", "*"), target)
                required = dep.get("mandatory", dep.get("type", "required") == "required")
                if verdict is False and required:
                    report.add("error", "MOD_GAME_VERSION", f"{owner} requires minecraft {dep.get('versionRange')}, not {version}", name)
            if loader == "neoforge" and "mandatory" in dep:
                report.add("warning", "NEOFORGE_MANDATORY", "NeoForge uses type=\"required\"/\"optional\", not mandatory", name)
    return {"id": ids[0] if ids else None, "ids": ids, "loader": loader}


# ---------------------------------------------------------------- packs, functions, scripts

RENAMED_121 = {"advancements": "advancement", "functions": "function", "loot_tables": "loot_table", "predicates": "predicate",
               "recipes": "recipe", "structures": "structure", "item_modifiers": "item_modifier"}
RENAMED_121_TAGS = {"blocks": "block", "items": "item", "entity_types": "entity_type", "fluids": "fluid", "game_events": "game_event", "functions": "function"}
NAMESPACE = re.compile(r"[a-z0-9_.-]+")
PATH = re.compile(r"[a-z0-9_./-]+")
COMMANDS = set("""advancement attribute ban ban-ip banlist bossbar clear clone damage data datapack debug defaultgamemode deop dialog difficulty
effect enchant execute experience xp fill fillbiome forceload function gamemode gamerule give help item jfr kick kill list locate loot
me msg tell w op pardon pardon-ip particle perf place playsound publish random recipe reload return ride rotate save-all save-off save-on
say schedule scoreboard seed setblock setidletimeout setworldspawn spawnpoint spectate spreadplayers stop stopsound summon tag team
teammsg tm teleport tp tellraw test tick time title transfer trigger version waypoint weather whitelist worldborder""".split())


def _pack_format(meta, report, name, expected, kind):
    pack = meta.get("pack") if isinstance(meta, dict) else None
    if not isinstance(pack, dict):
        report.add("error", "PACK_MCMETA", "pack.mcmeta needs a \"pack\" object", name)
        return None
    if "description" not in pack:
        report.add("error", "PACK_MCMETA", "pack.description is required", name)
    fmt = pack.get("pack_format", pack.get("min_format"))
    if isinstance(fmt, list):
        fmt = fmt[0] if fmt else None
    if not isinstance(fmt, int):
        report.add("error", "PACK_FORMAT", "pack_format (or min_format) must be an integer", name)
        return None
    if expected is not None:
        supported = pack.get("supported_formats")
        low = high = fmt
        if isinstance(supported, list) and len(supported) == 2:
            low, high = supported
        elif isinstance(supported, dict):
            low, high = supported.get("min_inclusive", fmt), supported.get("max_inclusive", fmt)
        if "max_format" in pack:
            high = pack["max_format"][0] if isinstance(pack["max_format"], list) else pack["max_format"]
        if not low <= expected <= high:
            report.add("warning", "PACK_FORMAT_MISMATCH", f"{kind} pack format {fmt} (supports {low}–{high}) does not match target {expected}; "
                       "the game marks it incompatible and may misread renamed files", name)
    return fmt


def lint_function(text, report, name):
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("/"):
            report.add("error", "FUNCTION_LEADING_SLASH", "Commands in .mcfunction files must not start with '/'", name, number)
            line = line[1:]
        if line.startswith("$"):
            continue
        root = line.split()[0]
        if root not in COMMANDS:
            report.add("info", "FUNCTION_UNKNOWN_COMMAND", f"{root!r} is not a vanilla command known to this checker", name, number)


def lint_datapack(files, report, version_tuple, expected):
    report.kinds.append("datapack")
    names = set(files)
    if version_tuple and version_tuple < (1, 13):
        report.add("error", "DATAPACK_UNSUPPORTED_VERSION", "Data packs only exist from Minecraft 1.13; this server version cannot load them", None)
        return {"functions": 0}
    if "pack.mcmeta" not in names:
        report.add("error", "PACK_MCMETA_MISSING", "pack.mcmeta is missing at the pack root", None)
    else:
        meta = load_json(_decode(files["pack.mcmeta"](), report, "pack.mcmeta"), report, "pack.mcmeta")
        _pack_format(meta, report, "pack.mcmeta", expected, "Data")
    functions = 0
    for path in sorted(n for n in names if n.startswith("data/")):
        parts = path.split("/")
        if len(parts) < 3 or path.endswith("/"):
            continue
        namespace, folder = parts[1], parts[2]
        if not NAMESPACE.fullmatch(namespace):
            report.add("error", "NAMESPACE", f"Namespace {namespace!r} must be lowercase [a-z0-9_.-]", path)
        if not PATH.fullmatch("/".join(parts[2:])):
            report.add("error", "RESOURCE_PATH", "Resource paths must be lowercase [a-z0-9_./-]", path)
        tag_folder = parts[3] if folder == "tags" and len(parts) > 4 else None
        if version_tuple:
            new = version_tuple >= (1, 21)
            if new and (folder in RENAMED_121 or tag_folder in RENAMED_121_TAGS):
                old = folder if folder in RENAMED_121 else "tags/" + tag_folder
                report.add("error", "DATAPACK_FOLDER_RENAMED", f"Minecraft 1.21 renamed {old}/ to its singular form; this file is ignored", path)
            if not new and (folder in RENAMED_121.values() or tag_folder in RENAMED_121_TAGS.values()) and folder not in ("structure",):
                report.add("error", "DATAPACK_FOLDER_TOO_NEW", f"Singular folder {folder}/ only exists from 1.21; the target uses plural names", path)
        if path.endswith(".json"):
            load_json(_decode(files[path](), report, path), report, path, lenient=True)
        elif path.endswith(".mcfunction"):
            functions += 1
            lint_function(_decode(files[path](), report, path), report, path)
    return {"functions": functions}


def lint_resourcepack(files, report, expected, version_tuple=None):
    report.kinds.append("resourcepack")
    if "pack.mcmeta" not in files:
        report.add("error", "PACK_MCMETA_MISSING", "pack.mcmeta is missing at the pack root", None)
    elif "datapack" not in report.kinds:
        meta = load_json(_decode(files["pack.mcmeta"](), report, "pack.mcmeta"), report, "pack.mcmeta")
        _pack_format(meta, report, "pack.mcmeta", expected, "Resource")
    textures = 0
    for path in sorted(n for n in files if n.startswith("assets/") and not n.endswith("/")):
        parts = path.split("/")
        if len(parts) > 2 and not NAMESPACE.fullmatch(parts[1]):
            report.add("error", "NAMESPACE", f"Namespace {parts[1]!r} must be lowercase", path)
        # Lowercase paths are enforced from 1.11; 1.8–1.10 shipped mixed-case names (e.g. lang/af_ZA.lang).
        if (version_tuple is None or version_tuple >= (1, 11)) and (not PATH.fullmatch(path.lower()) or path != path.lower()):
            report.add("warning", "RESOURCE_PATH", "Non-lowercase resource path: 1.11+ ignores this file", path)
        if path.endswith(".json"):
            load_json(_decode(files[path](), report, path), report, path, lenient=True)
        elif path.endswith(".png"):
            textures += 1
            if not files[path](8) == b"\x89PNG\r\n\x1a\n":
                report.add("error", "PNG_INVALID", "File has a .png name but is not a PNG image", path)
    return {"textures": textures}


SKRIPT_STRUCTURES = re.compile(r"(on |command /|function |options|variables|every |at |aliases|import|local function |load:|"
                               r"\[on |on\s|example:)", re.I)


def lint_skript(text, report, name):
    """Structural checks matching Skript's own indentation and string rules; not the Skript parser."""
    report.kinds.append("skript")
    indent_kind, levels, header_line, in_structure, header_optional = None, [0], None, False, False
    lines = text.splitlines()
    # Skript 2.10+: `using <experiment>` lines; `using examples` also permits free documentation text at top level.
    prose_allowed = any(re.fullmatch(r"using\s+examples\s*", l.strip()) for l in lines)
    for number, raw in enumerate(lines, 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        code = re.sub(r"(?<!#)#(?!#).*$", "", raw).rstrip() if '"' not in raw else raw.rstrip()
        prefix = raw[:len(raw) - len(raw.lstrip())]
        if prefix:
            kind = "tab" if "\t" in prefix else "space"
            if "\t" in prefix and " " in prefix:
                report.add("error", "SKRIPT_MIXED_INDENT", "Indentation mixes tabs and spaces", name, number)
            elif indent_kind and kind != indent_kind:
                report.add("error", "SKRIPT_MIXED_INDENT", f"File indents with {indent_kind}s elsewhere but {kind}s here", name, number)
            indent_kind = indent_kind or kind
        width = len(prefix.expandtabs(4))
        # Each section has one body indentation, set by its first line after a ':' header.
        if header_line is not None:
            if width <= levels[-1]:
                if not header_optional:
                    report.add("error", "SKRIPT_EMPTY_SECTION", "Section header has no indented body", name, header_line)
            else:
                levels.append(width)
        if width == 0:
            levels = [0]
            if not code.endswith(":") and not stripped.startswith(("import ", "using ")) and not prose_allowed:
                report.add("error", "SKRIPT_TOP_LEVEL", f"Top-level line is not a structure (event, command, function, options…): {stripped[:60]!r}", name, number)
            elif code.endswith(":") and not SKRIPT_STRUCTURES.match(stripped) and not prose_allowed:
                report.add("warning", "SKRIPT_UNKNOWN_STRUCTURE", f"Unrecognised structure {stripped[:60]!r}", name, number)
            in_structure = True
        elif not in_structure:
            report.add("error", "SKRIPT_INDENT", "Indented line outside of any structure", name, number)
        elif width > levels[-1]:
            report.add("error", "SKRIPT_INDENT", "Line is indented more than its section without a ':' header", name, number)
        elif width not in levels:
            report.add("error", "SKRIPT_INDENT", "Indentation does not match any enclosing section", name, number)
        else:
            while levels[-1] > width:
                levels.pop()
        header_line = number if code.endswith(":") else None
        header_optional = width == 0 and prose_allowed and not SKRIPT_STRUCTURES.match(stripped)
        body = re.sub(r'""', "", code)
        if body.count('"') % 2:
            report.add("error", "SKRIPT_UNCLOSED_STRING", "Unclosed string (escape quotes inside strings as \"\")", name, number)
        else:
            outside = re.sub(r'"[^"]*"', "", body)
            if outside.count("{") != outside.count("}"):
                report.add("error", "SKRIPT_VARIABLE_BRACES", "Unbalanced {variable} braces", name, number)
            for string in re.findall(r'"([^"]*)"', body):
                if string.replace("%%", "").count("%") % 2:
                    report.add("warning", "SKRIPT_PERCENT", "Odd number of % in a string: expressions must be wrapped as %expr% (use %% for a literal)", name, number)
        if re.match(r"command /", stripped) and not any(re.match(r"\s+trigger:", l) for l in lines[number:number + 40]):
            report.add("error", "SKRIPT_COMMAND_TRIGGER", "Command has no trigger: section", name, number)
    if header_line and not header_optional:
        report.add("error", "SKRIPT_EMPTY_SECTION", "Section header has no indented body", name, header_line)


# ---------------------------------------------------------------- entry point

# Which mod metadata each server family reads (hybrids read Forge/NeoForge metadata next to Bukkit plugins).
LOADER_READS = {"fabric": {"fabric"}, "quilt": {"quilt", "fabric"}, "forge": {"forge", "legacy-forge"}, "neoforge": {"neoforge", "forge"},
                "mohist": {"forge", "legacy-forge"}, "arclight": {"forge", "neoforge", "fabric"}, "youer": {"neoforge"},
                "spongevanilla": set(), "spongeforge": {"forge"}}

def _archive_files(path):
    z = zipfile.ZipFile(path)
    infos = z.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ValueError("Archive has too many entries")
    files = {}
    for info in infos:
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError("Unsafe archive path: " + info.filename)
        if info.is_dir():
            continue
        def read(limit=None, i=info):
            if limit:
                with z.open(i) as stream:
                    return stream.read(limit)
            return z.read(i) if i.file_size <= MAX_FILE else None
        files[name] = read
    return files, z


def _dir_files(path):
    files = {}
    for file in sorted(Path(path).rglob("*")):
        if file.is_file() and not file.is_symlink():
            if len(files) >= MAX_ENTRIES:
                raise ValueError("Directory has too many files")
            def read(limit=None, f=file):
                if limit:
                    with f.open("rb") as stream:
                        return stream.read(limit)
                return f.read_bytes() if f.stat().st_size <= MAX_FILE else None
            files[file.relative_to(path).as_posix()] = read
    return files


def lint(path, *, version=None, cache=None, facts=None, family=None):
    """Lint a JAR, pack (ZIP or folder), script, function, YAML or JSON file against an optional target version."""
    path = Path(path)
    report = Report(path)
    version_tuple = parse_version(version) if version else None
    if facts is None and version and cache:
        try:
            facts = version_facts(version, cache)
        except Exception as error:
            report.add("info", "VERSION_FACTS_UNAVAILABLE", f"Pack formats not checked: {error}")
            facts = {}
    facts = facts or {}
    if not path.exists():
        report.add("error", "NOT_FOUND", "Path does not exist")
        return report.result(facts)
    if path.is_file() and path.stat().st_size > 512 * 1024 * 1024:
        report.add("error", "TOO_LARGE", "Input exceeds 512 MiB")
        return report.result(facts)
    suffix = path.suffix.lower()
    archive = None
    try:
        if path.is_dir():
            files = _dir_files(path)
        elif suffix in (".jar", ".zip"):
            files, archive = _archive_files(path)
        else:
            text = _decode(path.read_bytes(), report, path.name)
            if suffix == ".sk":
                lint_skript(text, report, path.name)
            elif suffix == ".mcfunction":
                report.kinds.append("function")
                lint_function(text, report, path.name)
            elif suffix in (".yml", ".yaml"):
                report.kinds.append("yaml")
                data = load_yaml(text, report, path.name)
                if path.name in ("plugin.yml", "paper-plugin.yml", "bungee.yml") and data is not None:
                    {"plugin.yml": lambda: lint_bukkit(data, report, path.name, None, version),
                     "paper-plugin.yml": lambda: lint_paper(data, report, path.name, None, version),
                     "bungee.yml": lambda: lint_bungee(data, report, path.name, None)}[path.name]()
            elif suffix == ".json":
                report.kinds.append("json")
                data = load_json(text, report, path.name)
                if path.name == "fabric.mod.json" and data is not None:
                    lint_fabric(data, report, path.name, None, version)
                elif path.name == "velocity-plugin.json" and data is not None:
                    lint_velocity(data, report, path.name, None)
            elif suffix == ".toml":
                report.kinds.append("toml")
                lint_mods_toml(text, report, path.name, version, "neoforge" if "neoforge" in path.name else "forge")
            else:
                report.add("warning", "UNKNOWN_KIND", "No checker for this file type")
            return report.result(facts)
        classes = {n[:-6].replace("/", ".") for n in files if n.endswith(".class")}
        names = set(files)
        summary = {}
        text_of = lambda name: _decode(files[name](), report, name)
        if "plugin.yml" in names:
            report.kinds.append("bukkit-plugin")
            data = load_yaml(text_of("plugin.yml"), report, "plugin.yml")
            if data is not None:
                summary["bukkit"] = lint_bukkit(data, report, "plugin.yml", classes, version)
        if "paper-plugin.yml" in names:
            report.kinds.append("paper-plugin")
            data = load_yaml(text_of("paper-plugin.yml"), report, "paper-plugin.yml")
            if data is not None:
                summary["paper"] = lint_paper(data, report, "paper-plugin.yml", classes, version)
        if "bungee.yml" in names:
            report.kinds.append("bungee-plugin")
            data = load_yaml(text_of("bungee.yml"), report, "bungee.yml")
            if data is not None:
                summary["bungee"] = lint_bungee(data, report, "bungee.yml", classes)
        if "velocity-plugin.json" in names:
            report.kinds.append("velocity-plugin")
            data = load_json(text_of("velocity-plugin.json"), report, "velocity-plugin.json")
            summary["velocity"] = lint_velocity(data, report, "velocity-plugin.json", classes)
        # Multi-loader JARs ship metadata for loaders that never read it; only the target loader's file is binding.
        loaders = [l for l, f in (("fabric", "fabric.mod.json"), ("quilt", "quilt.mod.json"), ("forge", "META-INF/mods.toml"),
                                  ("neoforge", "META-INF/neoforge.mods.toml"), ("legacy-forge", "mcmod.info")) if f in names]
        reads = LOADER_READS.get(family) if family else None
        if version_tuple and version_tuple < (1, 13):
            loaders_for_version = {"fabric", "quilt", "legacy-forge"}
        elif version_tuple:
            loaders_for_version = {"fabric", "quilt", "forge", "neoforge"}
        else:
            loaders_for_version = None
        def binding(loader):
            return (reads is None or loader in reads) and (loaders_for_version is None or loader in loaders_for_version)
        mod_report = report if len(loaders) <= 1 or reads is not None else Report(path)
        for loader in loaders:
            if not binding(loader):
                report.add("info", "METADATA_NOT_READ", f"{loader} metadata is present but not read by the target"
                           f"{' ' + family if family else ''}{' ' + version if version else ''}", None)
                continue
            target = mod_report
            report.kinds.append(loader + "-mod")
            if loader == "fabric":
                summary["fabric"] = lint_fabric(load_json(text_of("fabric.mod.json"), target, "fabric.mod.json"), target, "fabric.mod.json", names, version)
            elif loader == "quilt":
                summary["quilt"] = lint_quilt(load_json(text_of("quilt.mod.json"), target, "quilt.mod.json"), target, "quilt.mod.json", version)
            elif loader == "legacy-forge":
                load_json(text_of("mcmod.info"), target, "mcmod.info")
            else:
                toml_name = "META-INF/mods.toml" if loader == "forge" else "META-INF/neoforge.mods.toml"
                summary[loader] = lint_mods_toml(text_of(toml_name), target, toml_name, version, loader)
        if mod_report is not report:
            # Without a target family, a problem in one loader's metadata is only a problem for that loader.
            for finding in mod_report.findings:
                if finding["severity"] == "error":
                    finding = {**finding, "severity": "warning", "message": finding["message"] + " (multi-loader JAR: only when loaded by this loader)"}
                report.findings.append(finding)
        if family in LOADER_READS and version_tuple and not any(binding(l) for l in loaders) and loaders:
            report.add("error", "NO_METADATA_FOR_TARGET", f"No mod metadata that {family} {version} reads ({', '.join(loaders)} present)", None)
        # Mod and plugin JARs also carry data/ and assets/; only standalone packs are checked as packs.
        standalone = not report.kinds and not loaders
        if standalone and any(n.startswith("data/") for n in names):
            summary["datapack"] = lint_datapack(files, report, version_tuple, facts.get("data_pack"))
        if standalone and any(n.startswith("assets/") for n in names):
            summary["resourcepack"] = lint_resourcepack(files, report, facts.get("resource_pack"), version_tuple)
        # .sk files inside plugin JARs are Skript's own alias definitions, not scripts.
        if not report.kinds and not loaders:
            for script in sorted(n for n in names if n.endswith(".sk")):
                lint_skript(text_of(script), report, script)
        if classes and version:
            from .runtimes import java_policy
            majors = []
            for name in list(n for n in names if n.endswith(".class") and not n.startswith("META-INF/versions/"))[:256]:
                head = files[name](8)
                if head[:4] == b"\xca\xfe\xba\xbe":
                    majors.append(int.from_bytes(head[6:8], "big"))
            needed = max(majors, default=0) - 44
            runtime = java_policy(family or "paper", version)
            if needed > runtime:
                report.add("warning", "JAVA_TOO_NEW_FOR_VERSION", f"Classes need Java {needed}; {version} servers usually run Java {runtime}", None)
            summary["class_java"] = needed if majors else None
        if not report.kinds:
            report.add("warning", "UNKNOWN_KIND", "No plugin descriptor, mod metadata or pack content found")
        facts = {**facts, "summary": summary}
    finally:
        if archive:
            archive.close()
    return report.result(facts)
