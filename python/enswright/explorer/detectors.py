"""General rules for 'this should not happen', and a score that explains itself.

No rule knows any plugin, item or mob. Each looks at an invariant: the process lives, ticks stay
affordable, growth stops by itself, players are not harmed, and wealth is not made from nothing.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
from .actions import CONSERVING, PRODUCTIVE
from .observation import error_signature

BUG, REVIEW = 70, 35


@dataclass
class Finding:
    kind: str
    subject: str
    title: str
    reasons: list = field(default_factory=list)       # [{"points": int, "why": str}]
    trigger: str = ""
    evidence: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    status: str = "unconfirmed"
    reproduced: dict = field(default_factory=dict)
    known: str | None = None
    seen: int = 1

    @property
    def score(self) -> int:
        return max(0, min(100, sum(r["points"] for r in self.reasons)))

    @property
    def tier(self) -> str:
        return "bug" if self.score >= BUG else "review" if self.score >= REVIEW else "info"

    @property
    def key(self) -> str:
        """Same problem, same key: growth and errors ignore the step that happened to expose them."""
        trigger = self.trigger if self.kind in ("gain", "harm", "privilege", "loss", "stall") else ""
        return f"{self.kind}|{self.subject}|{trigger}"

    @property
    def id(self) -> str:
        return hashlib.sha256(self.key.encode()).hexdigest()[:12]

    def because(self, points: int, why: str) -> "Finding":
        self.reasons.append({"points": points, "why": why})
        return self

    def as_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "subject": self.subject, "title": self.title, "score": self.score, "tier": self.tier,
                "status": self.status, "reasons": self.reasons, "trigger": self.trigger, "evidence": self.evidence, "known": self.known,
                "times_seen": self.seen, "reproduced": self.reproduced, "steps": [s.as_dict() for s in self.steps],
                "steps_text": [s.describe() for s in self.steps]}


class KnownEvents:
    """Events the owner expects. They are moved to their own list with the reason, never dropped."""
    FIELDS = {"id", "kind", "subject", "command", "reason"}

    def __init__(self, entries=()):
        self.entries = []
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - self.FIELDS or not entry.get("reason"):
                raise ValueError("A known event needs a reason and only these fields: " + ", ".join(sorted(self.FIELDS)))
            if not set(entry) - {"reason"}:
                raise ValueError("A known event must say what it matches")
            if entry.get("kind") == "crash" and "id" not in entry:
                raise ValueError("Crashes can only be marked as known by their exact id")
            self.entries.append(entry)

    @classmethod
    def load(cls, path) -> "KnownEvents":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data["known"] if isinstance(data, dict) else data)

    def match(self, finding: Finding) -> str | None:
        for entry in self.entries:
            if finding.kind == "crash" and entry.get("id") != finding.id:
                continue
            if "id" in entry and entry["id"] != finding.id:
                continue
            if any(k in entry and not re.search(entry[k], getattr(finding, k), re.I) for k in ("kind", "subject")):
                continue
            if "command" in entry:
                wanted = entry["command"].strip().lstrip("/").lower()
                # Before minimisation the steps still hold unrelated commands; only the trigger is certain.
                used = [str(s.get("text", "")).lower() for s in finding.steps if s.kind == "command"] if finding.status == "confirmed" \
                    else [finding.trigger.removeprefix("command:")]
                if not any(u == wanted or u.startswith(wanted + " ") for u in used):
                    continue
            return entry["reason"]
        return None


# ------------------------------------------------------------------ single step

@dataclass
class Baseline:
    tick_ms: float = 2.0
    entities: dict = field(default_factory=dict)
    growth_per_tick: float = 0.0
    errors: set = field(default_factory=set)

    @property
    def slow_ms(self) -> float:
        """Below ten ticks a second, or five times worse than this server's own idle cost."""
        return max(100.0, self.tick_ms * 5)


def crash(before, after, action) -> Finding | None:
    if after.alive:
        return None
    signature, title, _ = error_signature(after.detail or "")
    return Finding("crash", signature or "process exit", f"The server stopped: {title or 'process exited'}", trigger=action.signature,
                   evidence={"detail": after.detail[-4000:]}).because(100, "The server process ended or stopped answering")


def errors(after, action, baseline) -> list[Finding]:
    found = []
    for text in after.errors:
        signature, title, exception = error_signature(text)
        if not signature or signature in baseline.errors:
            continue
        finding = Finding("error", signature, title, trigger=action.signature, evidence={"log": text[:4000]})
        finding.because(70 if exception else 40, "Unhandled exception in the console" if exception else "Error line in the console")
        if exception and action.nonsense:
            finding.because(-5, "Needed an input no ordinary player types")
        found.append(finding)
    return found


def harm(before, after, action, assisted_recently: bool) -> list[Finding]:
    found = []
    for name, view in after.players.items():
        old = before.players.get(name)
        if old is None:
            continue
        cause = action.signature
        if view.dead and not old.dead and action.kind not in ("die", "attack") and not assisted_recently:
            finding = Finding("harm", "death", f"{name} died after: {action.describe()}", trigger=cause, evidence={"player": name, "health_before": old.health})
            finding.because(45, "A player died without fighting or falling")
            if name != action.actor:
                finding.because(20, "The victim was not the one who acted")
            found.append(finding)
        if view.kick and not old.kick:
            found.append(Finding("harm", "kick", f"{name} was kicked: {view.kick[:120]}", trigger=cause, evidence={"reason": view.kick})
                         .because(50, "An ordinary action disconnected the player"))
        if view.op and not old.op:
            found.append(Finding("privilege", "operator", f"{name} became an operator", trigger=cause)
                         .because(90, "An ordinary player gained operator rights"))
        if view.gamemode != old.gamemode and view.gamemode in ("CREATIVE", "SPECTATOR") and old.gamemode:
            found.append(Finding("privilege", view.gamemode.lower(), f"{name} switched to {view.gamemode.lower()}", trigger=cause)
                         .because(50, "An ordinary player changed game mode; lobbies may do this on purpose"))
        if view.balance is not None and old.balance is not None and view.balance < 0 <= old.balance:
            found.append(Finding("balance", "negative", f"{name} has a negative balance ({view.balance:g})", trigger=cause,
                                 evidence={"before": old.balance, "after": view.balance}).because(60, "Money went below zero")
                         .because(15 if action.nonsense else 0, "Caused by an impossible input" if action.nonsense else "Some servers allow debt"))
        if view.balance is not None and (view.balance != view.balance or abs(view.balance) >= 1e15):
            found.append(Finding("balance", "overflow", f"{name} has an impossible balance ({view.balance})", trigger=cause)
                         .because(85, "Money is not a usable number any more"))
        if action.kind in ("relog", "close") and action.actor == name and old.menu is None:
            lost = {k: v - view.items.get(k, 0) for k, v in old.items.items() if view.items.get(k, 0) < v}
            if lost and view.online:
                found.append(Finding("loss", "items", f"{name} lost items by: {action.describe()}", trigger=cause, evidence={"lost": lost})
                             .because(70, "Leaving or closing a menu must not destroy items"))
    return found


# ------------------------------------------------------------------ watching what happens next

def growth_verdict(series, peak_before: int, baseline: Baseline) -> tuple[str, dict]:
    """Decide between an event and a runaway from entity totals sampled while nobody acts."""
    counts, ticks = [c for _, c in series], [t for t, _ in series]
    top, last = max(counts), counts[-1]
    expected = baseline.growth_per_tick * (ticks[-1] - ticks[0]) * 3
    rising = sum(b > a for a, b in zip(counts, counts[1:]))
    info = {"samples": [{"tick": t, "entities": c} for t, c in series], "before": peak_before, "peak": top, "last": last}
    extra = top - peak_before
    if extra <= 0 or last - peak_before <= 0.3 * extra:
        return "recovered", info
    tail = counts[len(counts) // 2:]
    if last - counts[0] > max(30, expected) and rising >= 0.6 * (len(counts) - 1) and tail[-1] > tail[0]:
        return "runaway", info
    return "residue", info


def growth(verdict: str, info: dict, subject: str, trigger: str, ticks: int) -> Finding:
    finding = Finding("growth", subject, "", trigger=trigger, evidence=info)
    extra = info["peak"] - info["before"]
    if verdict == "runaway":
        finding.title = f"{subject} keeps multiplying: {info['before']} to {info['last']} and still rising"
        finding.because(80, f"Still growing {ticks} ticks after the last action").because(10 if info["last"] > 500 else 0, "More than 500 entities")
    elif verdict == "residue":
        finding.title = f"{extra} {subject} left behind"
        finding.because(35, f"Did not clean up within {ticks} ticks").because(min(25, extra // 40), f"{extra} extra entities")
    else:
        finding.title = f"Burst of {extra} {subject} that ended by itself"
        finding.because(15, "The number returned to normal, which is how a planned event behaves")
    return finding


def lag(series, baseline: Baseline, trigger: str, cause: str) -> Finding | None:
    """`series` holds tick costs: the step itself first, then the idle samples after it."""
    worst, last = max(series), series[-1]
    if worst < baseline.slow_ms:
        return None
    if last < baseline.slow_ms and worst < 3 * baseline.slow_ms:
        return None         # one hitch, such as a class being loaded, is not worth a line
    tps = min(20.0, 1000.0 / worst)
    finding = Finding("lag", cause, f"Ticks took {worst:.0f} ms (about {tps:.1f} TPS)", trigger=trigger,
                      evidence={"tick_ms": [round(v, 1) for v in series], "idle_tick_ms": round(baseline.tick_ms, 1)})
    if last >= baseline.slow_ms:
        finding.because(75, "Still slow after nobody did anything").because(10 if last >= 0.8 * worst else 0, "Shows no sign of recovering")
    else:
        finding.because(20, "Recovered by itself").because(min(30, int(worst / 100)), f"The server stood still for {worst:.0f} ms per tick")
    return finding


# ------------------------------------------------------------------ wealth

def wealth_gain(earlier, now):
    """What the players own now that they did not own then, if nothing else was given up for it."""
    old, new = earlier.items, now.items
    if any(new.get(name, 0) < amount for name, amount in old.items()):
        return None
    gained = {name: amount - old.get(name, 0) for name, amount in new.items() if amount > old.get(name, 0)}
    money = None
    if earlier.balance is not None and now.balance is not None:
        money = now.balance - earlier.balance
        if money < -1e-6:
            return None
        money = money if money > 1e-6 else None
    return {"items": gained, "money": money} if gained or money else None


def gain_subject(gain) -> str:
    return "money" if gain["money"] else max(gain["items"], key=gain["items"].get)


def dipped_below(start, middle) -> bool:
    """Something owned at `start` was given up on the way, so the segment is a trade and not a gift."""
    return any(middle.items.get(name, 0) < amount for name, amount in start.items.items()) or \
        start.balance is not None and middle.balance is not None and middle.balance < start.balance - 1e-6


def gain_finding(segment, gain, repeats: int, attempts: int, *, dipped=False, by_itself=False, odd_input=False, taken=False) -> Finding:
    """`segment` turned nothing into something; it was then repeated on the spot `attempts` times."""
    amount = f"{gain['money']:g} money" if gain["money"] else ", ".join(f"{v} {k}" for k, v in sorted(gain["items"].items())[:4])
    trigger = "time" if by_itself else "loop:" + "+".join(sorted({s.signature for s in segment if s.kind in ("command", "click", "place")})) if dipped else segment[-1].signature
    finding = Finding("gain", gain_subject(gain), f"{amount} from nothing: " + "; ".join(s.describe() for s in segment[-4:]), trigger=trigger,
                      evidence={"gain": gain, "repeats": repeats, "attempts": attempts})
    if repeats < attempts:
        return finding.because(20, f"Worked {repeats} of {attempts} further times, like a one-time reward or a cooldown")
    if by_itself:
        finding.title = f"{amount} arrives without anybody doing anything"
        return finding.because(30, "Waiting paid out as well; salaries and running rewards do this")
    if segment[-1].kind in CONSERVING:
        return finding.because(85, "The reward came from leaving, closing or dropping, not from asking for it")
    if taken:
        return finding.because(75, "The menu let its own item be taken out, again after every reopening")
    if odd_input:
        return finding.because(80, "An impossible input was accepted and paid out; an ordinary one was not")
    if dipped:
        return finding.because(75, "A loop of paying and getting back leaves a profit every time")
    return finding.because(45, "Free and repeatable without limit; fine for a kit, not for an economy")


def natural(segment) -> bool:
    """Vanilla explains the gain: digging, fighting or using a block gave something."""
    return any(s.kind in PRODUCTIVE for s in segment)
