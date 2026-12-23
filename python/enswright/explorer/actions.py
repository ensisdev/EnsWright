"""What a bot can do, and a seeded generator that invents sequences of it."""
from __future__ import annotations
from dataclasses import dataclass, field
import json
import random
import re

# Actions a player performs without any rule promising a reward: wealth must not grow through them.
CONSERVING = {"close", "relog", "drop", "sneak", "move", "chat", "teleport", "wait", "respawn"}
# Vanilla itself hands out items for these, so a gain alone says nothing.
PRODUCTIVE = {"break", "attack", "interact"}
# Done by the harness on the player's behalf; reports name them because a player needs time or luck to get there.
ASSISTED = {"teleport", "die"}
KINDS = ("command", "chat", "click", "close", "teleport", "move", "interact", "break", "place", "drop", "sneak", "attack", "die",
         "respawn", "relog", "wait")
ODD_NUMBERS = (-1, 0, 1, 2, 64, 65, 2147483647, -2147483648, 10 ** 12)
NONSENSE = re.compile(r"NaN|Infinity|-\d+(\.\d+)?|\d{10,}|\d(\.\d+)?e\d+")
ODD_TEXT = ("NaN", "Infinity", "1e9", "0.0001", "-0.5", "%s", "{}", "null", "~", "*", "a" * 40)


@dataclass(frozen=True)
class Action:
    kind: str
    actor: str
    params: tuple = field(default=())

    @classmethod
    def of(cls, kind, actor, **params):
        if kind not in KINDS:
            raise ValueError(f"Unknown action: {kind}")
        return cls(kind, actor, tuple(sorted(params.items())))

    @classmethod
    def from_dict(cls, value):
        return cls.of(value["kind"], value["actor"], **value.get("params", {}))

    def as_dict(self):
        return {"kind": self.kind, "actor": self.actor, "params": dict(self.params)}

    def get(self, name, default=None):
        return dict(self.params).get(name, default)

    @property
    def signature(self) -> str:
        """Family of the action: what it is, without the exact values."""
        if self.kind == "command":
            words = str(self.get("text", "")).split()
            # Bot names start with a capital letter; "/pay Alex" and "/pay Blair" are the same family.
            plain = words[:1] + [w for w in words[1:2] if re.fullmatch(r"[a-z][a-z0-9:._-]*", w)]
            return "command:" + " ".join(plain).lower()
        if self.kind == "click":
            return f"click:{self.get('slot')}:{self.get('mode', 'PICKUP')}"
        if self.kind in ("interact", "place", "break"):
            return f"{self.kind}:{self.get('item') or ''}"
        return self.kind

    @property
    def nonsense(self) -> bool:
        """The input holds a value no honest player would type, such as a negative amount."""
        if self.kind != "command":
            return False
        return any(NONSENSE.fullmatch(word) for word in str(self.get("text", "")).split()[1:])

    def sane(self) -> list["Action"]:
        """The same command with impossible values made ordinary, and with them left out."""
        words = str(self.get("text", "")).split()
        odd = [i for i, w in enumerate(words) if i and NONSENSE.fullmatch(w)]
        plain = [("1" if i in odd else w) for i, w in enumerate(words)]
        return [Action.of("command", self.actor, text=" ".join(plain)), Action.of("command", self.actor, text=" ".join(words[:odd[0]]))] if odd else []

    def describe(self) -> str:
        p = dict(self.params)
        text = {"command": lambda: f"/{p.get('text', '')}", "chat": lambda: f"chat: {p.get('text', '')!r}",
                "click": lambda: f"click slot {p.get('slot')}" + (f" ({p['mode']})" if p.get("mode", "PICKUP") != "PICKUP" else ""),
                "teleport": lambda: f"go to {p.get('x')} {p.get('y')} {p.get('z')}", "wait": lambda: f"wait {p.get('ticks')} ticks",
                "move": lambda: f"walk {p.get('direction')} for {p.get('ticks')} ticks", "close": lambda: "close the menu",
                "relog": lambda: "leave and rejoin", "drop": lambda: "drop " + ("everything held" if p.get("all") else "one item"),
                "die": lambda: "die", "respawn": lambda: "respawn"}.get(self.kind)
        if text:
            return f"{self.actor}: {text()}"
        where = f" at offset {p.get('dx', 0)},{p.get('dy', 0)},{p.get('dz', 0)}" if "dx" in p else ""
        return f"{self.actor}: {self.kind}" + (f" with {p['item']}" if p.get("item") else "") + where


class ActionGenerator:
    """Chooses the next action. Kinds and commands that recently revealed something new are chosen more often."""

    def __init__(self, hints, players, seed=0, allowed=KINDS):
        self.hints, self.players = hints, list(players)
        self.random = random.Random(seed)
        self.allowed = [k for k in KINDS if k in allowed]
        self.tries: dict[str, int] = {}
        self.gains: dict[str, float] = {}
        self.queue: list[tuple[str, ...]] = []
        self.visited: set[int] = set()
        self._fill_queue()

    def _fill_queue(self):
        """Every hinted command is tried once, plainly and with each known word, before random search."""
        for name, entry in self.hints.commands.items():
            self.queue.append((name,))
        for name, entry in self.hints.commands.items():
            self.queue.extend((name, word) for word in entry["words"][:60])
        self.shapes: list[tuple] = []
        for name, entry in self.hints.commands.items():
            for shape in entry.get("shapes", ()):
                self.learn(name, shape)
        # Without help text, the two most common argument orders are still worth one look each.
        for name, entry in self.hints.commands.items():
            for word in ((), *((w,) for w in entry["words"][:12])):
                self.shapes += [(name, (*word, "@player", "@odd")), (name, (*word, "@odd"))]
        self.queue.reverse()

    def learn(self, name: str, shape: tuple) -> None:
        self.shapes[:0] = [(name, shape)] * 2 + [(name, tuple("@odd" if p == "@number" else p for p in shape))] * 3

    def _fill(self, actor: str, part: str) -> str:
        if part.startswith("="):
            return self.random.choice([w.strip() for w in part[1:].split("|") if w.strip()] or ["1"])
        if part == "@player":
            return self.random.choice([p for p in self.players if p != actor] or self.players)
        if part == "@odd":
            return str(self.random.choice((-1, -1, -5, 0, 2147483647, 10 ** 12)))
        return str(self.number()) if part == "@number" else self.argument(actor, self.hints.words) if part == "@any" else part

    # ------------------------------------------------------------ learning

    def reward(self, action: Action, value: float) -> None:
        for key in (action.kind, action.signature):
            self.tries[key] = self.tries.get(key, 0) + 1
            self.gains[key] = self.gains.get(key, 0.0) * 0.97 + min(value, 5.0)

    def _score(self, key: str, base: float = 1.0) -> float:
        return base * (1.0 + self.gains.get(key, 0.0)) / (1.0 + self.tries.get(key, 0)) ** 0.5

    def _pick(self, options, weights):
        return self.random.choices(options, weights=[max(w, 1e-6) for w in weights])[0]

    # ------------------------------------------------------------ values

    def number(self) -> int:
        roll = self.random.random()
        if roll < 0.35:
            return self.random.choice(ODD_NUMBERS)
        if roll < 0.7 and self.hints.numbers:
            return self.random.choice(self.hints.numbers) + self.random.choice((-1, 0, 0, 1))
        return self.random.randint(1, 100)

    def argument(self, actor: str, words) -> str:
        others = [p for p in self.players if p != actor] or self.players
        options = [lambda: str(self.number()), lambda: self.random.choice(others)]
        weights = [4, 2]
        if words:
            options.append(lambda: self.random.choice(words))
            weights.append(4)
        if self.hints.materials:
            options.append(lambda: self.random.choice(self.hints.materials).lower())
            weights.append(1)
        options.append(lambda: self.random.choice(ODD_TEXT))
        weights.append(0.6)
        return self._pick(options, weights)()

    def command(self, actor: str) -> Action | None:
        if not self.hints.commands:
            return None
        if self.queue and self.random.random() < 0.6:
            parts = list(self.queue.pop())
        elif self.shapes and self.random.random() < 0.4:
            name, shape = self.shapes.pop(0)
            self.shapes.append((name, shape))
            return Action.of("command", actor, text=" ".join([name, *(self._fill(actor, p) for p in shape)])[:240].replace("\n", " "))
        else:
            names = list(self.hints.commands)
            name = self._pick(names, [self._score("command:" + n) for n in names])
            words = self.hints.commands[name]["words"]
            parts = [name]
            if words and self.random.random() < 0.85:
                parts.append(self._pick(words, [self._score(f"command:{name} {w}") for w in words]))
        words = self.hints.commands.get(parts[0], {"words": []})["words"]
        while len(parts) < 5 and self.random.random() < 0.5:
            parts.append(self.argument(actor, words))
        return Action.of("command", actor, text=" ".join(parts)[:240])

    # ------------------------------------------------------------ next action

    def next(self, view=None) -> Action:
        """`view` is the current observation, or None when nothing was seen yet."""
        actor = self.random.choice(self.players)
        seen = view.players.get(actor) if view is not None else None
        kinds, weights = [], []
        for kind in self.allowed:
            base = {"command": 5.0, "chat": 0.3, "wait": 0.8, "click": 0.0, "close": 0.0, "teleport": 1.0 if self.hints.places else 0.0,
                    "move": 0.4, "relog": 0.5, "die": 0.2, "respawn": 0.0, "drop": 0.3, "attack": 0.2}.get(kind, 0.4)
            if kind == "command" and not self.hints.commands:
                base = 0.0
            if kind in self.hints.actions:
                base += 0.8 * min(3.0, self.hints.actions[kind])
            if seen is not None:
                if seen.menu:
                    base = {"click": 8.0, "close": 1.0, "relog": 0.8}.get(kind, base * 0.4)
                elif kind in ("click", "close"):
                    base = 0.0
                if kind == "respawn" and seen.dead:
                    base = 50.0
                if kind == "drop" and not seen.items:
                    base = 0.0
            kinds.append(kind)
            weights.append(self._score(kind, base) if base else 0.0)
        if not any(weights):
            return Action.of("wait", actor, ticks=20)
        return self.build(self._pick(kinds, weights), actor, seen) or Action.of("wait", actor, ticks=20)

    def build(self, kind: str, actor: str, seen=None) -> Action | None:
        r = self.random
        if kind == "command":
            return self.command(actor)
        if kind == "chat":
            return Action.of("chat", actor, text=str(self.argument(actor, self.hints.words))[:200])
        if kind == "click":
            slots = [i["slot"] for i in (seen.menu or {}).get("items", [])] if seen else []
            size = (seen.menu or {}).get("size", 9) if seen else 9
            slot = self._pick(slots, [self._score(f"click:{s}:PICKUP") for s in slots]) if slots and r.random() < 0.9 else r.randrange(max(1, size))
            return Action.of("click", actor, slot=slot, button=0 if r.random() < 0.8 else 1)
        if kind == "teleport":
            fresh = [i for i in range(len(self.hints.places)) if i not in self.visited] or list(range(len(self.hints.places)))
            index = r.choice(fresh)
            self.visited.add(index)
            place = self.hints.places[index]
            return Action.of("teleport", actor, x=place["x"], y=place["y"], z=place["z"], **({"world": place["world"]} if place.get("world") else {}))
        if kind in ("interact", "break", "place"):
            item = None
            if kind != "break" and (self.hints.materials or kind == "place"):
                item = r.choice(self.hints.materials) if self.hints.materials and r.random() < 0.8 else ("STONE" if kind == "place" else None)
            dx, dy, dz = r.choice(((0, -1, 0), (0, -1, 0), (1, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)))
            return Action.of(kind, actor, dx=dx, dy=dy, dz=dz, **({"item": item} if item else {}))
        if kind == "move":
            return Action.of("move", actor, direction=r.choice(("forward", "back", "left", "right", "jump")), ticks=r.choice((5, 20, 40)))
        if kind == "drop":
            return Action.of("drop", actor, all=r.random() < 0.5)
        if kind == "wait":
            return Action.of("wait", actor, ticks=min(2400, r.choice(self.hints.ticks) + 1) if self.hints.ticks and r.random() < 0.4 else r.choice((1, 5, 20, 100)))
        return Action.of(kind, actor)

    def mutate(self, sequence: list[Action]) -> list[Action]:
        """A close relative of a sequence that already led somewhere new."""
        r, steps = self.random, list(sequence)
        if not steps:
            return steps
        roll, index = r.random(), r.randrange(len(steps))
        if roll < 0.2:
            steps[index:index] = [steps[index]] * r.randint(1, 3)
        elif roll < 0.4:
            kind = r.choice([k for k in ("relog", "close", "wait") if k in self.allowed] or ["wait"])
            steps.insert(index + 1, Action.of(kind, steps[index].actor, **({"ticks": 20} if kind == "wait" else {})))
        elif roll < 0.7:
            changed = steps[index]
            if changed.kind == "command":
                words = str(changed.get("text", "")).split()
                places = [i for i, w in enumerate(words) if i and re.fullmatch(r"-?\d+(\.\d+)?", w)]
                if places:
                    words[r.choice(places)] = str(self.number())
                elif len(words) < 5:
                    words.append(self.argument(changed.actor, []))
                steps[index] = Action.of("command", changed.actor, text=" ".join(words))
        elif roll < 0.85 and len(self.players) > 1:
            step = steps[index]
            steps[index] = Action(step.kind, r.choice([p for p in self.players if p != step.actor]), step.params)
        else:
            steps = steps[:index + 1]
        return steps


def load_sequence(path) -> list[Action]:
    from pathlib import Path
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    steps = data.get("steps", data) if isinstance(data, dict) else data
    return [Action.from_dict(s) for s in steps]
