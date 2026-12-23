"""Where to look first: commands, places, items and limits read from content, settings and bytecode.

Hints only steer the search. Nothing here decides whether something is a bug.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import zipfile
from ..bytecode import Reader, instructions, read_class
from ..content import _archive_files, _dir_files
from .workspace import CONFIG_SUFFIXES, _config_files, _descriptor, read_settings

EVENT_ACTIONS = {
    "BlockBreakEvent": "break", "BlockDamageEvent": "break", "BlockPlaceEvent": "place", "BlockMultiPlaceEvent": "place",
    "PlayerInteractEvent": "interact", "PlayerInteractEntityEvent": "interact", "PlayerInteractAtEntityEvent": "interact",
    "PlayerMoveEvent": "move", "PlayerTeleportEvent": "move", "PlayerToggleSneakEvent": "sneak", "PlayerDropItemEvent": "drop",
    "AsyncPlayerChatEvent": "chat", "AsyncChatEvent": "chat", "PlayerChatEvent": "chat", "PlayerJoinEvent": "relog",
    "PlayerQuitEvent": "relog", "InventoryClickEvent": "click", "InventoryDragEvent": "click", "InventoryCloseEvent": "close",
    "PlayerRespawnEvent": "die", "PlayerDeathEvent": "die", "PlayerCommandPreprocessEvent": "command",
    "PlayerItemConsumeEvent": "interact", "ProjectileLaunchEvent": "interact", "EntityDamageByEntityEvent": "attack",
    "PlayerSwapHandItemsEvent": "drop", "BlockIgniteEvent": "interact", "TNTPrimeEvent": "interact",
}
WORD = re.compile(r"^[a-z][a-z0-9_-]{1,23}$")
COORD_TEXT = re.compile(r"(?<![\d.])(-?\d{1,8}(?:\.\d+)?)\s*[,;: ]\s*(-?\d{1,4}(?:\.\d+)?)\s*[,;: ]\s*(-?\d{1,8}(?:\.\d+)?)(?![\d.])")
PLACEHOLDER = re.compile(r"[<\[(]([\w |/.-]+)[>\])]")
# Shut-down and permission commands would end or falsify the experiment, not explore it.
FORBIDDEN = {"stop", "restart", "op", "deop", "reload", "rl", "ban", "ban-ip", "kick", "whitelist", "save-off", "save-all", "pardon",
             "pardon-ip", "plugins", "pl", "version", "ver", "about", "timings", "spark", "icanhasbukkit", "transfer", "debug", "perf", "jfr"}


@dataclass
class Hints:
    commands: dict = field(default_factory=dict)       # name -> {"words": [...], "source": str, "permission": str|None}
    places: list = field(default_factory=list)         # {"world", "x", "y", "z", "source"}
    materials: list = field(default_factory=list)
    entities: list = field(default_factory=list)
    numbers: list = field(default_factory=list)
    words: list = field(default_factory=list)
    actions: dict = field(default_factory=dict)        # action kind -> weight
    ticks: list = field(default_factory=list)          # delays worth waiting for
    sources: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    def command(self, name, source, words=(), permission=None):
        name = str(name).strip().lstrip("/").lower()
        if not re.fullmatch(r"[a-z0-9_:.\-]{1,64}", name) or name.split(":")[-1] in FORBIDDEN:
            return
        entry = self.commands.setdefault(name, {"words": [], "source": source, "permission": permission, "shapes": []})
        entry["permission"] = entry["permission"] or permission
        for word in words:
            if word not in entry["words"] and len(entry["words"]) < 200:
                entry["words"].append(word)

    def usage(self, text) -> list[tuple]:
        """Learn argument shapes from help text such as '/pay <player> <amount>'. Returns the new ones."""
        learned = []
        for name, rest in re.findall(r"/([a-z0-9_-]+)((?:\s+(?:[<\[(][^<>\[\]()]{1,40}[>\])]|[a-z0-9_-]+(?=\s|$)))+)", str(text).lower()):
            if name not in self.commands:
                continue
            shape = []
            for part in re.findall(r"[<\[(][^>\])]+[>\])]|\S+", rest):
                if part[0] not in "<[(":
                    shape.append(part)
                elif "|" in part or "/" in part:
                    shape.append("=" + part[1:-1].replace("/", "|"))
                elif re.search(r"player|target|user|name|oyuncu", part):
                    shape.append("@player")
                elif re.search(r"amount|count|number|qty|price|money|size|level|time|int|miktar|adet|say|fiyat", part):
                    shape.append("@number")
                else:
                    shape.append("@any")
            shape, shapes = tuple(shape[:6]), self.commands[name]["shapes"]
            if shape not in shapes and len(shapes) < 20:
                shapes.append(shape)
                learned.append((name, shape))
        return learned

    def _add(self, name, value, limit=400):
        values = getattr(self, name)
        if value not in values and len(values) < limit:
            values.append(value)

    def place(self, x, y, z, source, world=None):
        x, y, z = float(x), float(y), float(z)
        if abs(x) <= 29_999_000 and abs(z) <= 29_999_000 and -64 <= y <= 400:
            self._add("places", {"world": world, "x": x, "y": y, "z": z, "source": source})

    def prefer(self, action, weight=1.0):
        self.actions[action] = self.actions.get(action, 0.0) + weight

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


# ------------------------------------------------------------------ bytecode

def _numbers(data: bytes) -> tuple[set, set, set]:
    """Integer constants plus Material and EntityType fields named by one class."""
    r = Reader(data)
    if r.u4() != 0xCAFEBABE:
        raise ValueError("Invalid class magic")
    r.u4()
    cp: list = [None] * r.u2()
    i = 1
    while i < len(cp):
        tag = r.u1()
        if tag == 1:
            cp[i] = (tag, r.take(r.u2()).decode("utf-8", errors="replace"))
        elif tag == 3:
            cp[i] = (tag, int.from_bytes(r.take(4), "big", signed=True))
        elif tag == 4:
            r.take(4)
        elif tag in (5, 6):
            raw = r.take(8)
            cp[i] = (tag, int.from_bytes(raw, "big", signed=True)) if tag == 5 else (tag, None)
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            cp[i] = (tag, r.u2())
        elif tag in (9, 10, 11, 12, 17, 18):
            cp[i] = (tag, r.u2(), r.u2())
        elif tag == 15:
            cp[i] = (tag, r.u1(), r.u2())
        else:
            raise ValueError("Unknown constant pool tag")
        i += 1
    numbers = {e[1] for e in cp if e and e[0] in (3, 5) and e[1] is not None}
    materials, entities = set(), set()
    for entry in cp:
        if entry and entry[0] == 9:
            owner, name = cp[cp[entry[1]][1]][1], cp[cp[entry[2]][1]][1]
            if owner == "org/bukkit/Material":
                materials.add(name)
            elif owner == "org/bukkit/entity/EntityType":
                entities.add(name)
    r.take(6)
    r.take(2 * r.u2())

    def attributes(reader):
        return [(cp[reader.u2()][1], reader.take(reader.u4())) for _ in range(reader.u2())]
    for _ in range(r.u2()):
        r.take(6)
        attributes(r)
    for _ in range(r.u2()):
        r.take(6)
        for name, body in attributes(r):
            if name == "Code":
                c = Reader(body)
                c.take(4)
                for _, op, operand in instructions(c.take(c.u4())):
                    if op in (16, 17):
                        numbers.add(int.from_bytes(operand, "big", signed=True))
    return numbers, materials, entities


def hints_from_jar(jar: Path, hints: Hints, *, max_classes: int = 3000) -> None:
    descriptor = _descriptor(jar) or {}
    owner = descriptor.get("name", jar.stem)
    words: list[str] = []
    executors: list[str] = []
    with zipfile.ZipFile(jar) as z:
        names = z.namelist()
        for name in ("plugin.yml", "paper-plugin.yml"):
            if name in names:
                for path, value in _yaml_pairs(z.read(name)):
                    if len(path) >= 2 and path[0] == "commands":
                        root = path[1]
                        hints.command(root, owner)
                        if path[2:] == ("permission",):
                            hints.command(root, owner, permission=value)
                        elif path[2:] == ("usage",):
                            hints.usage(re.sub(r"(?i)/?<command>", "/" + root, value))
                            hints.command(root, owner, [w for w in _usage_words(value) if w != root.lower()])
        classes = [n for n in names if n.endswith(".class") and "/libs/" not in n and "/shaded/" not in n and not n.startswith("META-INF/")]
        # The plugin's own package first; bundled libraries would drown its strings.
        main = next((v for n in ("plugin.yml", "paper-plugin.yml") if n in names for p, v in _yaml_pairs(z.read(n)) if p == ("main",)), "")
        prefix = "/".join(main.split(".")[:-1][:3])
        own = [n for n in classes if prefix and n.startswith(prefix)] or classes
        for name in own[:max_classes]:
            data = z.read(name)
            try:
                parsed = read_class(data)
                numbers, materials, entities = _numbers(data)
            except (ValueError, IndexError, TypeError, KeyError) as error:
                hints._add("problems", f"{owner}: {name}: {error}", 50)
                continue
            for value in sorted(numbers):
                if 2 <= abs(value) <= 10_000_000:
                    hints._add("numbers", value)
            for value in sorted(materials):
                hints._add("materials", value)
            for value in sorted(entities):
                hints._add("entities", value)
            handles = False
            for method in parsed["methods"]:
                for event in re.findall(r"L[\w/]*/(\w+Event);", method["descriptor"]):
                    if event in EVENT_ACTIONS and method["descriptor"].count(";") == 1:
                        hints.prefer(EVENT_ACTIONS[event])
                handles = handles or method["name"] in ("onCommand", "onTabComplete", "execute", "tabComplete", "suggest")
            strings = [s for s in parsed["strings"] if WORD.fullmatch(s)]
            for value in parsed["strings"]:
                match = COORD_TEXT.search(value)
                if match:
                    hints.place(*match.groups(), f"{owner}: {parsed['class']}")
                if value.startswith("/") and re.fullmatch(r"/[a-z0-9_-]+( .*)?", value):
                    root, *rest = value[1:].split()
                    hints.command(root, owner, [w for w in rest if WORD.fullmatch(w)])
            if handles:
                executors.extend(strings)
            words.extend(strings)
    mine = [name for name, entry in hints.commands.items() if entry["source"] == owner]
    for name in mine:
        hints.command(name, owner, [w for w in executors if w != name])
    for word in words:
        hints._add("words", word)


def _yaml_pairs(data: bytes):
    from .workspace import _indented
    pairs = list(_indented(data.decode("utf-8", errors="replace")))
    # Keys without a value (a command with no settings) matter here too.
    text, inside = data.decode("utf-8", errors="replace"), False
    for line in text.splitlines():
        if re.match(r"^commands\s*:", line):
            inside = True
        elif line[:1].strip():
            inside = False
        elif inside and (match := re.match(r"^( {1,4}|\t)[\"']?([\w:.\-]+)[\"']?\s*:", line)):
            pairs.append((("commands", match.group(2)), ""))
    return pairs


def _usage_words(text: str) -> list[str]:
    out = [w for w in re.split(r"[\s/|]+", PLACEHOLDER.sub(lambda m: " " + m.group(1) + " " if "|" in m.group(1) else " ", text).lower()) if WORD.fullmatch(w)]
    return [w for w in out if w not in ("command", "usage")]


# ------------------------------------------------------------------ settings, datapacks, Skript, mods

def hints_from_settings(settings, hints: Hints, source: str) -> None:
    groups: dict[tuple, dict] = {}
    for path, value in settings:
        if not path:
            continue
        groups.setdefault(path[:-1], {})[path[-1].lower()] = value
        match = COORD_TEXT.search(value)
        if match and not re.search(r"\d+\.\d+\.\d+\.\d+|\d:\d\d", value):
            hints.place(*match.groups(), source)
        if re.fullmatch(r"-?\d{1,9}", value):
            number = int(value)
            if 1 < abs(number):
                hints._add("numbers", number)
            if re.search(r"(?i)delay|cooldown|interval|period|ticks|seconds|duration|every|timer", path[-1]) and 0 < number <= 72000:
                hints._add("ticks", number * (1 if "tick" in path[-1].lower() else 20), 60)
        upper = value.upper().removeprefix("MINECRAFT:")
        if re.search(r"(?i)material|item|block|icon|type", path[-1]) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,40}", upper):
            hints._add("materials", upper)
    for path, section in groups.items():
        if {"x", "y", "z"} <= section.keys():
            try:
                hints.place(section["x"], section["y"], section["z"], source, section.get("world"))
            except ValueError:
                pass
    for path in groups:
        for part in path[1:]:
            if WORD.fullmatch(part.lower()):
                hints._add("words", part.lower())


def hints_from_datapack(path: Path, hints: Hints) -> None:
    files = _dir_files(path) if path.is_dir() else _archive_files(path)[0]
    for name, read in files.items():
        parts = name.split("/")
        if len(parts) < 4 or parts[0] != "data":
            continue
        if name.endswith(".mcfunction") and parts[2] in ("function", "functions"):
            ident = f"{parts[1]}:{'/'.join(parts[3:])[:-len('.mcfunction')]}"
            hints.command("function", path.name, [ident])
            for line in (read() or b"").decode("utf-8", errors="replace").splitlines():
                for objective in re.findall(r"scoreboard objectives add (\S+) trigger", line):
                    hints.command("trigger", path.name, [objective])
                    hints.prefer("command")
                match = re.search(r"\b(?:summon|setblock|tp|teleport|positioned|fill)\b[^~^]*?(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)", line)
                if match:
                    hints.place(*match.groups(), f"{path.name}: {name}")
                for entity in re.findall(r"\bsummon (?:minecraft:)?([a-z_]+)", line):
                    hints._add("entities", entity.upper())
                for item in re.findall(r"\b(?:give \S+|clear \S+|if items \S+ \S+) (?:minecraft:)?([a-z_]+)", line):
                    hints._add("materials", item.upper())
        elif parts[2] in ("recipe", "recipes", "advancement", "advancements") and name.endswith(".json"):
            for item in re.findall(r'"(?:item|id|items)"\s*:\s*"(?:minecraft:)?([a-z_]+)"', (read() or b"").decode("utf-8", errors="replace")):
                hints._add("materials", item.upper())


SKRIPT_EVENTS = (("break", "break"), ("mine", "break"), ("place", "place"), ("click", "interact"), ("walk", "move"), ("move", "move"),
                 ("chat", "chat"), ("join", "relog"), ("quit", "relog"), ("death", "die"), ("drop", "drop"), ("sneak", "sneak"),
                 ("inventory click", "click"), ("inventory close", "close"), ("damage", "attack"))


def hints_from_skript(path: Path, hints: Hints) -> None:
    command, text = None, path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        header = re.match(r"^command\s+/?([\w:-]+)\s*(.*?):\s*$", line)
        if header:
            command = header.group(1)
            hints.command(command, path.name, [w for w in re.split(r"[\s\[\]|()]+", header.group(2).lower()) if WORD.fullmatch(w)])
            hints.usage(f"/{command} " + re.sub(r"<(?:\w+:\s*)?(\w+)[^>]*>", r"<\1>", header.group(2).lower()))
            continue
        event = re.match(r"^(?:on\s+)?(.+?):\s*$", line)
        if event and not line[:1].isspace():
            command = None
            for word, action in SKRIPT_EVENTS:
                if word in event.group(1).lower():
                    hints.prefer(action)
                    break
        if command:
            hints.command(command, path.name, re.findall(r'arg(?:ument)?[- ]?\d* (?:is|=) "([a-z0-9_-]+)"', line.lower()))
        for amount, unit in re.findall(r"\bwait (?:for )?(\d+) (tick|second|minute)", line):
            hints._add("ticks", int(amount) * {"tick": 1, "second": 20, "minute": 1200}[unit], 60)
        for x, y, z in re.findall(r"location\(\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)", line):
            hints.place(x, y, z, path.name)


def hints_from_mod(path: Path, hints: Hints) -> None:
    """Registered ids from a mod's own language and data files; mod commands come from the running server."""
    ids: set[str] = set()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            match = re.fullmatch(r"assets/[\w.-]+/lang/en_us\.json", name)
            if match:
                try:
                    data = json.loads(z.read(name))
                except ValueError:
                    continue
                for key in data if isinstance(data, dict) else ():
                    found = re.fullmatch(r"(item|block|entity)\.([\w-]+)\.([\w/-]+)", key)
                    if found and f"{found[1]}|{found[2]}:{found[3]}" not in ids:
                        ids.add(f"{found[1]}|{found[2]}:{found[3]}")
    for value in sorted(ids):
        kind, ident = value.split("|", 1)
        hints._add("entities" if kind == "entity" else "materials", ident)


def collect_hints(folder: str | Path | None = None, *, plugins=(), mods=(), datapacks=(), scripts=()) -> Hints:
    """Read hints from a server folder and/or loose content files. Nothing is executed."""
    hints = Hints()
    plugins, mods, datapacks, scripts = ([Path(p) for p in group] for group in (plugins, mods, datapacks, scripts))
    if folder is not None:
        from .workspace import inspect_server
        root = Path(folder).resolve()
        info = inspect_server(root)
        plugins += [root / p["file"] for p in info["plugins"]]
        mods += [root / p["file"] for p in info["mods"]]
        datapacks += [root / p["file"] for p in info["datapacks"]]
        scripts += [root / p["file"] for p in info["scripts"]]
        for path in _config_files(root):
            relative = path.relative_to(root)
            if relative.parts[0] in ("plugins", "config") and path.suffix.lower() in CONFIG_SUFFIXES:
                hints_from_settings(read_settings(path), hints, relative.as_posix())
    for group, reader in ((plugins, hints_from_jar), (mods, hints_from_mod), (datapacks, hints_from_datapack), (scripts, hints_from_skript)):
        for path in group:
            try:
                reader(path, hints)
                hints._add("sources", path.name)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
                hints._add("problems", f"{path.name}: {error}", 50)
    for jar in plugins:
        # Defaults inside the jar stand in for settings that were never written out.
        try:
            with zipfile.ZipFile(jar) as z:
                if "config.yml" in z.namelist():
                    from .workspace import _indented
                    hints_from_settings(_indented(z.read("config.yml").decode("utf-8", errors="replace")), hints, f"{jar.name}!config.yml")
        except (OSError, zipfile.BadZipFile):
            pass
    return hints


def hints_from_runtime(discovery: dict, hints: Hints) -> None:
    """Commands that are really registered, plus what the server suggests for them."""
    for command in discovery.get("commands", ()):
        name = str(command.get("name", ""))
        if ":" in name or str(command.get("class", "")).startswith(("org.bukkit.command.defaults", "io.papermc.paper.command")):
            continue
        hints.command(name, command.get("description") or "runtime", command.get("suggestions", ()), command.get("permission"))
        for shape in command.get("shapes", ()):
            hints.usage(f"/{name} {shape}")
