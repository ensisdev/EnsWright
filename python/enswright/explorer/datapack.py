"""Run a data pack's functions without Minecraft: scores, tags, entities, items and schedules.

This is a model of the common commands, not a server. Anything it cannot do is listed in the notes, and a
branch that depends on it is not taken, so a clean result covers only the simulated commands.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
import sys
from .actions import Action
from .observation import Observation, PlayerView

CHAIN_LIMIT = 65536             # vanilla default of maxCommandChainLength
DEEPEST = 10000                 # nested calls; an endless loop would end at the chain limit in the game
QUIET = {"say", "tell", "msg", "w", "me", "title", "playsound", "stopsound", "particle", "bossbar", "gamerule", "team", "effect", "xp",
         "experience", "advancement", "recipe", "time", "weather", "worldborder", "spawnpoint", "setworldspawn", "difficulty", "forceload", "spectate"}


class Unsupported(Exception):
    pass


@dataclass(eq=False)
class Entity:
    key: str
    type: str
    pos: tuple = (0.0, 64.0, 0.0)
    tags: set = field(default_factory=set)
    items: dict = field(default_factory=dict)
    player: bool = False
    dead: bool = False
    gamemode: str = "survival"


def split(text: str, separator=" ") -> list[str]:
    """Split outside brackets and quotes."""
    parts, depth, quote, current, escaped = [], 0, None, "", False
    for char in text:
        if quote:
            quote = None if char == quote and not escaped else quote
            escaped = char == "\\" and not escaped
        elif char in "\"'":
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        if char == separator and depth <= 0 and not quote:
            if current:
                parts.append(current)
            current = ""
        else:
            current += char
    return parts + ([current] if current else [])


def plain(ident: str) -> str:
    return re.split(r"[\[{]", ident)[0].removeprefix("minecraft:")


def in_range(value, text: str) -> bool:
    low, dots, high = text.partition("..")
    if not dots:
        return value == float(low)
    return (not low or value >= float(low)) and (not high or value <= float(high))


class DatapackWorld:
    def __init__(self, packs, players):
        self.functions: dict[str, list[str]] = {}
        self.tags: dict[str, list[str]] = {}
        self.gaps: dict[str, int] = {}
        for pack in packs:
            self._read(Path(pack))
        self.players = [Entity(name, "player", player=True) for name in players]
        self.entities: list[Entity] = []
        self.scores: dict[str, dict[str, int]] = {}
        self.criteria: dict[str, str] = {}
        self.enabled: set = set()
        self.later: list[tuple[int, str]] = []
        self.tick, self.serial, self.spent, self.errors = 0, 0, 0, []
        self.messages = {name: [] for name in players}
        self._root("#minecraft:load")

    def _read(self, pack: Path) -> None:
        from .hints import _archive_files, _dir_files
        files = _dir_files(pack) if pack.is_dir() else _archive_files(pack)[0]
        for name, read in sorted(files.items()):
            parts = name.split("/")
            if len(parts) < 4 or parts[0] != "data":
                continue
            if parts[2] in ("function", "functions") and name.endswith(".mcfunction"):
                text = re.sub(r"\\\s*\n\s*", "", (read() or b"").decode("utf-8", errors="replace").replace("\r", ""))
                self.functions[f"{parts[1]}:{'/'.join(parts[3:])[:-11]}"] = [s for line in text.split("\n") if (s := line.strip()) and s[0] != "#"]
            elif parts[2] == "tags" and parts[3] in ("function", "functions") and name.endswith(".json"):
                try:
                    values = json.loads(read() or b"{}").get("values", [])
                except ValueError:
                    continue
                self.tags.setdefault(f"{parts[1]}:{'/'.join(parts[4:])[:-5]}", []).extend(v["id"] if isinstance(v, dict) else v for v in values)

    # ------------------------------------------------------------ time

    def _root(self, name):
        """Functions may nest far deeper than Python normally allows."""
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(limit, DEEPEST * 5))
        try:
            self._call(name, None, (0.0, 64.0, 0.0), 0)
        finally:
            sys.setrecursionlimit(limit)

    def step(self) -> float:
        """One tick; returns an estimated cost in milliseconds."""
        self.tick += 1
        self.spent = 0
        due = [f for t, f in self.later if t <= self.tick]
        self.later = [(t, f) for t, f in self.later if t > self.tick]
        self._root("#minecraft:tick")
        for name in due:
            self._root(name)
        return 1.0 + self.spent * 0.002 + len(self.entities) * 0.02

    def _call(self, name: str, me, at, depth) -> int:
        if name.startswith("#"):
            names = self.tags.get(name[1:] if ":" in name else f"minecraft:{name[1:]}", [])
            return sum(self._call(n, me, at, depth) for n in names)
        name = name if ":" in name else f"minecraft:{name}"
        lines = self.functions.get(name)
        if lines is None:
            self._error(f"Unknown function {name}")
            return 0
        if depth > DEEPEST:
            self._error(f"Function {name} calls itself without an end")
            return 0
        for line in lines:
            if self.spent >= CHAIN_LIMIT:
                self._error(f"Command limit of {CHAIN_LIMIT} reached in function {name}")
                return 0
            self.spent += 1
            if line.startswith("$"):
                self._gap("macro lines ($)")
                continue
            if line.split(" ", 1)[0] == "return":
                value = line.split(" ", 2)
                return self.run(value[2], me, at, depth) if value[1:2] == ["run"] else int(value[1]) if value[1:] and re.fullmatch(r"-?\d+", value[1]) else 0
            self.run(line, me, at, depth)
        return 1

    def _error(self, text):
        line = f"[00:00:00 ERROR]: {text}"
        if line not in self.errors:
            self.errors.append(line)

    def _gap(self, what):
        self.gaps[what] = self.gaps.get(what, 0) + 1

    # ------------------------------------------------------------ commands

    def run(self, line: str, me, at, depth=0) -> int:
        words = split(line.lstrip("/"))
        try:
            handler = getattr(self, "_do_" + words[0].replace("-", "_"), None)
            if words[0] in QUIET:
                return 1
            if handler is None:
                raise Unsupported(words[0])
            return int(handler(words, me, at, depth) or 0)
        except Unsupported as gap:
            self._gap(str(gap))
        except (IndexError, ValueError, KeyError, OverflowError):
            self._gap(f"unreadable `{words[0]}` line")
        return 0

    def _do_tellraw(self, w, me, at, depth):
        for target in self.select(w[1], me, at):
            if target.player:
                text = "".join(re.findall(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"', w[2])) or w[2].strip('"')
                self.messages[target.key] = [*self.messages[target.key][-49:], text]
        return 1

    def _do_function(self, w, me, at, depth):
        if len(w) > 2:
            self._gap("function arguments")
        return self._call(w[1], me, at, depth + 1)

    def _do_schedule(self, w, me, at, depth):
        if w[1] == "clear":
            self.later = [(t, f) for t, f in self.later if f != w[2]]
            return 1
        amount, unit = re.fullmatch(r"([\d.]+)([tsd]?)", w[3]).groups()
        ticks = max(1, int(float(amount) * {"": 1, "t": 1, "s": 20, "d": 24000}[unit]))
        if w[4:5] != ["append"]:
            self.later = [(t, f) for t, f in self.later if f != w[2]]
        self.later.append((self.tick + ticks, w[2]))
        return ticks

    def _do_summon(self, w, me, at, depth):
        self.serial += 1
        body = w[5] if len(w) > 5 else ""
        tags = re.search(r"\bTags\s*:\s*\[([^\]]*)\]", body)
        entity = Entity(f"e{self.serial}", plain(w[1]), self._point(w[2:5], at) if len(w) >= 5 else at,
                        set(re.findall(r"[\w.+-]+", tags.group(1))) if tags else set())
        self.entities.append(entity)
        return 1

    def _do_kill(self, w, me, at, depth):
        targets = self.select(w[1] if len(w) > 1 else "@s", me, at)
        gone = {id(t) for t in targets if not t.player}
        self.entities = [e for e in self.entities if id(e) not in gone]
        for target in targets:
            if target.player:
                self.died(target)
        return len(targets)

    def _do_tag(self, w, me, at, depth):
        changed = 0
        for target in self.select(w[1], me, at):
            if w[2] == "add":
                changed += w[3] not in target.tags
                target.tags.add(w[3])
            elif w[2] == "remove":
                changed += w[3] in target.tags
                target.tags.discard(w[3])
        return changed

    def _do_give(self, w, me, at, depth):
        targets = [t for t in self.select(w[1], me, at) if t.player]
        for target in targets:
            item = plain(w[2]).upper()
            target.items[item] = target.items.get(item, 0) + (int(w[3]) if len(w) > 3 else 1)
        return len(targets)

    def _do_clear(self, w, me, at, depth):
        total, limit = 0, int(w[3]) if len(w) > 3 else None
        for target in self.select(w[1] if len(w) > 1 else "@s", me, at):
            for item in [plain(w[2]).upper()] if len(w) > 2 else list(target.items):
                have = target.items.get(item, 0)
                take = have if limit is None else min(have, limit)
                total += have if limit == 0 else take
                if limit != 0:
                    target.items[item] = have - take
                    if have == take:
                        target.items.pop(item, None)
        return total

    def _do_gamemode(self, w, me, at, depth):
        for target in self.select(w[2] if len(w) > 2 else "@s", me, at):
            target.gamemode = w[1]
        return 1

    def _do_tp(self, w, me, at, depth):
        spot = w[-3:] if len(w) >= 4 and re.match(r"[~^\d.-]", w[-1]) else None
        targets = self.select(w[1], me, at) if len(w) in (3, 5) else [me] if me else []
        point = self._point(spot, at) if spot else next((t.pos for t in self.select(w[-1], me, at)), None)
        if point:
            for target in targets:
                target.pos = point
        return len(targets) if point else 0
    _do_teleport = _do_tp

    def _do_scoreboard(self, w, me, at, depth):
        if w[1] == "objectives":
            if w[2] == "add":
                self.scores.setdefault(w[3], {})
                self.criteria[w[3]] = w[4]
            elif w[2] == "remove":
                self.scores.pop(w[3], None)
                self.criteria.pop(w[3], None)
            return 1
        verb, names = w[2], self._holders(w[3], me, at) if len(w) > 3 else []
        if verb == "enable":
            self.enabled |= {(n, w[4]) for n in names}
            return len(names)
        if verb == "reset":
            for table in [self.scores[w[4]]] if len(w) > 4 else self.scores.values():
                for name in names:
                    table.pop(name, None)
            return len(names)
        table = self.scores[w[4]]
        if verb == "get":
            return table.get(names[0], 0)
        if verb in ("set", "add", "remove"):
            for name in names:
                amount = int(w[5])
                table[name] = _int32(amount if verb == "set" else table.get(name, 0) + (amount if verb == "add" else -amount))
            return table[names[-1]] if names else 0
        if verb == "operation":
            source, result = self.scores[w[7]], 0
            for name in names:
                for other in self._holders(w[6], me, at):
                    a, b = table.get(name, 0), source.get(other, 0)
                    if w[5] == "><":
                        table[name], source[other] = b, a
                        continue
                    if w[5] in ("/=", "%=") and b == 0:
                        continue
                    table[name] = _int32({"=": lambda: b, "+=": lambda: a + b, "-=": lambda: a - b, "*=": lambda: a * b, "/=": lambda: a // b,
                                          "%=": lambda: a % b, "<": lambda: min(a, b), ">": lambda: max(a, b)}[w[5]]())
                    result = table[name]
            return result
        raise Unsupported(f"scoreboard players {verb}")

    def _do_execute(self, w, me, at, depth):
        contexts, index, store, tested = [(me, at)], 1, None, None
        while index < len(w):
            part = w[index]
            if part == "run":
                line, results = " ".join(w[index + 1:]), []
                for one, spot in contexts:
                    if self.spent >= CHAIN_LIMIT:
                        break
                    self.spent += 1
                    results.append(self.run(line, one, spot, depth))
                    if store:
                        self._store(store, results[-1], one, spot)
                return sum(results)
            if part == "as":
                contexts, index = [(t, spot) for one, spot in contexts for t in self.select(w[index + 1], one, spot)], index + 2
            elif part == "at":
                contexts, index = [(one, t.pos) for one, spot in contexts for t in self.select(w[index + 1], one, spot)], index + 2
            elif part == "positioned" and w[index + 1] == "as":
                contexts, index = [(one, t.pos) for one, spot in contexts for t in self.select(w[index + 2], one, spot)], index + 3
            elif part == "positioned" and w[index + 1] != "over":
                contexts, index = [(one, self._point(w[index + 1:index + 4], spot)) for one, spot in contexts], index + 4
            elif part in ("align", "anchored", "in", "on"):
                if part == "on":
                    raise Unsupported("execute on")
                index += 2
            elif part == "rotated":
                index += 3
            elif part == "facing":
                index += 4
            elif part == "store":
                if w[index + 2] != "score":
                    raise Unsupported(f"execute store {w[index + 2]}")
                store, index = (w[index + 1], w[index + 3], w[index + 4]), index + 5
            elif part in ("if", "unless"):
                size, test = self._condition(w, index + 1)
                kept = [c for c in contexts if test(*c) == (part == "if")]
                contexts, index, tested = kept, index + 1 + size, len(kept)
            else:
                raise Unsupported(f"execute {part}")
        if store:
            self._store(store, tested or 0, me, at)
        return tested or 0

    def _store(self, store, value, me, at):
        mode, who, objective = store
        for name in self._holders(who, me, at):
            self.scores[objective][name] = _int32(value if mode == "result" else int(value > 0))

    def _condition(self, w, i):
        if w[i] == "entity":
            return 2, lambda one, spot: bool(self.select(w[i + 1], one, spot))
        if w[i] == "score" and w[i + 3] == "matches":
            def matches(one, spot):
                values = [self.scores.get(w[i + 2], {}).get(n) for n in self._holders(w[i + 1], one, spot)]
                return any(v is not None and in_range(v, w[i + 4]) for v in values)
            return 5, matches
        if w[i] == "score":
            def compares(one, spot):
                left = [self.scores.get(w[i + 2], {}).get(n) for n in self._holders(w[i + 1], one, spot)][:1]
                right = [self.scores.get(w[i + 5], {}).get(n) for n in self._holders(w[i + 4], one, spot)][:1]
                if not left or not right or left[0] is None or right[0] is None:
                    return False
                return {"=": left[0] == right[0], "<": left[0] < right[0], "<=": left[0] <= right[0], ">": left[0] > right[0], ">=": left[0] >= right[0]}[w[i + 3]]
            return 6, compares
        if w[i] == "items" and w[i + 1] == "entity":
            return 5, lambda one, spot: any(t.items.get(plain(w[i + 4]).upper()) for t in self.select(w[i + 2], one, spot))
        if w[i] == "function":
            return 2, lambda one, spot: self._call(w[i + 1], one, spot, 1) != 0
        raise Unsupported(f"execute if {w[i]}")

    # ------------------------------------------------------------ targets

    def _holders(self, text, me, at) -> list[str]:
        if text == "*":
            return sorted({n for table in self.scores.values() for n in table})
        return [t.key for t in self.select(text, me, at)] if text.startswith("@") else [text]

    def _point(self, words, at):
        if any(w.startswith("^") for w in words):
            self._gap("local coordinates (^)")
            return at
        return tuple(base + float(w[1:] or 0) if w.startswith("~") else float(w) for w, base in zip(words, at, strict=True))

    def select(self, text, me, at) -> list[Entity]:
        if not text.startswith("@"):
            return [p for p in self.players if p.key == text]
        kind, found = text[1], []
        online = [p for p in self.players if not p.dead]
        if kind == "s":
            found = [me] if me is not None else []
        elif kind in "apr":
            found = list(self.players if kind == "a" else online)
        elif kind in "en":
            found = [*online, *self.entities]
        limit, order = 1 if kind in "prn" else None, "nearest" if kind in "pn" else "arbitrary"
        for part in split(text[3:-1], ",") if text[2:3] == "[" else ():
            key, _, value = part.partition("=")
            key, no, value = key.strip(), value.strip().startswith("!"), value.strip().lstrip("!").strip()
            if key == "type":
                if value.startswith("#"):
                    raise Unsupported("entity type tags")
                test = lambda e, v=plain(value): e.type == v
            elif key == "tag":
                test = lambda e, v=value: v in e.tags if v else bool(e.tags)
            elif key == "name":
                test = lambda e, v=value.strip('"'): e.key == v
            elif key == "gamemode":
                test = lambda e, v=value: e.player and e.gamemode == v
            elif key == "distance":
                test = lambda e, v=value: in_range(math.dist(e.pos, at), v)
            elif key == "scores":
                rules = [r.split("=", 1) for r in split(value[1:-1], ",")]
                test = lambda e, rules=rules: all((s := self.scores.get(o.strip(), {}).get(e.key)) is not None and in_range(s, r.strip()) for o, r in rules)
            elif key == "limit":
                limit = int(value)
                continue
            elif key == "sort":
                order = value
                continue
            else:
                raise Unsupported(f"selector {key}=")
            found = [e for e in found if test(e) != no]
        if order in ("nearest", "furthest"):
            found.sort(key=lambda e: math.dist(e.pos, at), reverse=order == "furthest")
        return found[:limit]

    # ------------------------------------------------------------ what players cause

    def count(self, player: Entity, *criteria, amount=1):
        for objective, criterion in self.criteria.items():
            if criterion.replace("minecraft.", "").replace("minecraft:", "") in criteria:
                self.scores[objective][player.key] = self.scores[objective].get(player.key, 0) + amount

    def died(self, player: Entity):
        if not player.dead:
            player.dead = True
            player.items = {}
            self.count(player, "deathCount", "custom:deaths")

    def trigger(self, player: Entity, words) -> bool:
        objective = words[0] if words else ""
        if self.criteria.get(objective) != "trigger" or (player.key, objective) not in self.enabled:
            self.messages[player.key].append("You cannot trigger this objective yet")
            return False
        verb, value = (words[1], words[2]) if len(words) > 2 else ("add", "1")
        if verb not in ("add", "set") or not re.fullmatch(r"-?\d{1,10}", value):
            return False
        self.enabled.discard((player.key, objective))
        table = self.scores[objective]
        table[player.key] = _int32(int(value) + (table.get(player.key, 0) if verb == "add" else 0))
        return True


def _int32(value: int) -> int:
    return (int(value) + 2 ** 31) % 2 ** 32 - 2 ** 31


class DatapackTarget:
    """The explorer's target contract over DatapackWorld."""
    name, realtime = "datapack", False
    actions = frozenset({"command", "wait", "move", "sneak", "interact", "teleport", "die", "respawn", "relog"})

    def __init__(self, packs, players=("Alex", "Blair")):
        self.packs, self.player_names, self.starts = list(packs), list(players), 0
        self.base_notes = ["The data pack was simulated, not run by Minecraft; blocks, NBT, predicates and mob behaviour do not exist here",
                           "Tick cost is an estimate from the number of commands and entities"]
        self.gaps: dict[str, int] = {}

    @property
    def notes(self):
        return self.base_notes + [f"Not simulated: {what}" for what in sorted(self.gaps)[:40]]

    def fresh(self, hard=True):
        self.starts += 1
        self.world, self.cost = DatapackWorld(self.packs, self.player_names), 1.0
        if not self.world.functions:
            from ..errors import LabError
            raise LabError("EMPTY_DATAPACK", "No functions found in the data pack")
        self._pass(1)
        return self.observe()

    def _pass(self, ticks):
        self.cost = max(self.world.step() for _ in range(ticks)) if ticks < 10 else sum(self.world.step() for _ in range(ticks)) / ticks
        self.gaps.update(self.world.gaps)

    def discover(self):
        triggers = [o for o, c in self.world.criteria.items() if c == "trigger"]
        return {"commands": [{"name": "trigger", "suggestions": triggers, "shapes": [s for o in triggers for s in (o, f"{o} set <number>")]}]} if triggers else {}

    def perform(self, action: Action) -> dict:
        world, ok, ticks = self.world, True, int(action.get("ticks") or 1)
        player = next(p for p in world.players if p.key == action.actor)
        if action.kind == "command":
            words = str(action.get("text")).split()
            ok = bool(words) and words[0] == "trigger" and not player.dead and world.trigger(player, words[1:])
        elif action.kind == "move":
            player.pos = (player.pos[0], player.pos[1], player.pos[2] + ticks * 0.2)
            world.count(player, "custom:walk_one_cm", amount=ticks * 20)
        elif action.kind == "sneak":
            world.count(player, "custom:sneak_time")
        elif action.kind == "interact":
            world.count(player, f"used:{str(action.get('item') or 'air').lower()}")
        elif action.kind == "teleport":
            player.pos = tuple(float(action.get(a)) for a in "xyz")
        elif action.kind == "die":
            world.died(player)
        elif action.kind == "respawn":
            ok, player.dead = player.dead, False
        elif action.kind == "relog":
            world.count(player, "custom:leave_game")
        self._pass(ticks)
        return {"ok": ok}

    def idle(self, ticks):
        self._pass(ticks)
        return self.observe()

    def observe(self) -> Observation:
        world, counts = self.world, {}
        for entity in world.entities:
            counts[entity.type.upper()] = counts.get(entity.type.upper(), 0) + 1
        seen = Observation(True, world.tick, self.cost, counts, {p.key: PlayerView(True, p.dead, 0.0 if p.dead else 20.0, False, p.gamemode.upper(),
                           dict(p.items), None, None, p.pos) for p in world.players}, world.errors, world.messages)
        world.errors, world.messages = [], {p.key: [] for p in world.players}
        return seen

    def close(self):
        pass
