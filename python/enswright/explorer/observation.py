"""What the explorer can see after each action, in one shape for every backend."""
from __future__ import annotations
from dataclasses import dataclass, field
import re

EXCEPTION = re.compile(r"(?:^|[\s:])((?:[a-zA-Z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable|Failure))\b")
FRAME = re.compile(r"^\s*at (?:[\w.\-]+(?:@[\w.\-]+)?/+)*([\w$.]+)\.([\w$<>]+)\(")
LEVEL_ERROR = re.compile(r"\b(?:ERROR|SEVERE|FATAL)\b\]?")
PLATFORM = ("java.", "javax.", "jdk.", "sun.", "com.sun.", "kotlin.", "org.bukkit.", "net.minecraft.", "io.papermc.", "com.destroystokyo.",
            "org.mockbukkit.", "com.mojang.", "org.spigotmc.", "co.aikar.", "com.google.", "io.netty.", "net.fabricmc.", "net.minecraftforge.",
            "net.neoforged.", "dev.ensisdev.enswright.Engine", "dev.ensisdev.enswright.Explore", "dev.ensisdev.enswright.MockMain",
            "dev.ensisdev.enswright.Protocol", "dev.ensisdev.enswright.PaperBridge", "dev.ensisdev.enswright.RpcHttp")


@dataclass
class PlayerView:
    online: bool = True
    dead: bool = False
    health: float | None = None
    op: bool = False
    gamemode: str | None = None
    items: dict = field(default_factory=dict)
    balance: float | None = None
    menu: dict | None = None
    position: tuple | None = None
    kick: str | None = None


@dataclass
class Observation:
    alive: bool = True
    tick: int = 0
    tick_ms: float | None = None      # average cost of a tick since the previous observation
    entities: dict = field(default_factory=dict)
    players: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    messages: dict = field(default_factory=dict)
    detail: str = ""

    @property
    def entity_total(self) -> int:
        return sum(self.entities.values())

    @property
    def items(self) -> dict:
        """Everything held by all players together, plus stacks lying on the ground."""
        total: dict[str, int] = {}
        for view in self.players.values():
            for name, amount in view.items.items():
                total[name] = total.get(name, 0) + amount
        return total

    @property
    def balance(self) -> float | None:
        values = [v.balance for v in self.players.values() if v.balance is not None]
        return sum(values) if values else None


def template(text: str, names=()) -> str:
    """A message without its changing parts, so '90 coins left' and '80 coins left' count as one."""
    text = re.sub(r"§.", "", str(text))
    for name in names:
        text = text.replace(name, "<player>")
    text = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", "<uuid>", text)
    return re.sub(r"-?\d+(?:[.,]\d+)*", "#", text).strip()[:160]


def split_errors(lines) -> list[str]:
    """Group log lines into problems: a stack trace is one, a lone ERROR line is one."""
    problems: list[list[str]] = []
    open_trace = False
    for raw in lines:
        line = str(raw).rstrip()
        continuation = FRAME.match(line) or re.match(r"^\s*(?:\.\.\. \d+ more|Caused by:|Suppressed:)", line)
        if continuation and problems and open_trace:
            problems[-1].append(line)
        elif EXCEPTION.search(line) or LEVEL_ERROR.search(line):
            # Bukkit prints a headline and then the exception itself; keep them together.
            if problems and open_trace and len(problems[-1]) == 1 and EXCEPTION.search(line) and not LEVEL_ERROR.search(line):
                problems[-1].append(line)
            else:
                problems.append([line])
            open_trace = True
        else:
            open_trace = False
    return ["\n".join(p[:60]) for p in problems]


def error_signature(text: str) -> tuple[str, str, bool]:
    """(stable key, short title, has exception) of one problem."""
    root, frame = None, None
    for line in text.splitlines():
        found = EXCEPTION.search(line)
        if found and not FRAME.match(line):
            root, frame = found.group(1), None      # the innermost cause wins
        at = FRAME.match(line)
        if at and frame is None and not at.group(1).startswith(PLATFORM):
            frame = f"{at.group(1)}.{at.group(2)}"
    head = template(re.sub(r"^\[?[\d:. ]+[^\]]*\]?:?\s*", "", text.splitlines()[0])) if text else ""
    if root:
        return f"{root}@{frame or head}", f"{root.rsplit('.', 1)[-1]}" + (f" in {frame}" if frame else f": {head}"), True
    return head, head, False
