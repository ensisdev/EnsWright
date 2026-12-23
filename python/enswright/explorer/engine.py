"""Search, confirm, shorten: the loop that turns random play into reproducible findings."""
from __future__ import annotations
from dataclasses import dataclass, field
import math
import time
from ..errors import LabError
from ..testing import minimize
from . import detectors
from .actions import ASSISTED, KINDS, PRODUCTIVE, Action, ActionGenerator
from .detectors import Baseline, Finding, KnownEvents
from .hints import Hints, hints_from_runtime
from .observation import error_signature, template


@dataclass
class Settings:
    seed: int = 1
    max_steps: int = 600
    max_seconds: float = 300.0
    episode_steps: int = 40
    growth_threshold: int = 25       # extra entities that make the explorer stop and watch
    settle_ticks: int = 2400         # how long an event may take to clean up after itself
    slow_seconds: float = 12.0       # real time spent watching a server that stays slow
    entity_cap: int = 3000           # a runaway this large is proven; stop feeding it
    repeats: int = 3                 # further rounds a suspected gain must survive
    confirmations: int = 2           # fresh runs needed for "confirmed"
    replay_budget: int = 60          # fresh runs spent on shortening one finding
    verify_seconds: float = 300.0

    def __post_init__(self):
        for name, low, high in (("max_steps", 1, 10 ** 7), ("max_seconds", 1, 7 * 86400), ("episode_steps", 1, 5000), ("growth_threshold", 1, 10 ** 6),
                                ("settle_ticks", 20, 72000), ("slow_seconds", 1, 3600), ("entity_cap", 50, 10 ** 6), ("repeats", 1, 20), ("confirmations", 1, 10),
                                ("replay_budget", 1, 5000), ("verify_seconds", 1, 7 * 86400)):
            if not low <= getattr(self, name) <= high:
                raise ValueError(f"{name} must be {low}..{high}")


class Monitor:
    """Runs actions on one target and applies every rule after each of them."""

    def __init__(self, target, settings: Settings, baseline: Baseline | None = None):
        self.target, self.settings, self.baseline = target, settings, baseline
        self.trace: list[Action] = []

    def start(self, hard=True):
        self.view = self.target.fresh(hard)
        self.trace, self.points, self.settled = [], [self.view], dict(self.view.entities)
        self.spoiled, self.last_assist = False, -10
        return self.view

    def calibrate(self) -> Baseline:
        """Learn what this server does when nobody touches it, so its normal state is not reported."""
        first = self.start()
        known = {error_signature(e)[0] for e in first.errors}
        samples, ticks = [first], 40
        for _ in range(3):
            samples.append(self.target.idle(ticks))
            known |= {error_signature(e)[0] for e in samples[-1].errors}
        costs = sorted(s.tick_ms for s in samples[1:] if s.tick_ms is not None) or [2.0]
        grown = max(0, samples[-1].entity_total - first.entity_total)
        self.baseline = Baseline(costs[len(costs) // 2], dict(samples[-1].entities), grown / max(1, samples[-1].tick - first.tick), known)
        self.view = samples[-1]
        return self.baseline

    # ------------------------------------------------------------ one step

    def step(self, action: Action) -> list[Finding]:
        before, index = self.view, len(self.trace)
        result = self.target.perform(action) or {}
        after = self.view = self.target.observe()
        self.trace.append(action)
        self.points.append(after)
        if action.kind in ASSISTED or result.get("assisted"):
            self.last_assist = index
        here = list(self.trace)
        found = []
        dead = detectors.crash(before, after, action)
        if dead:
            self.spoiled = True
            found = detectors.errors(after, action, self.baseline)
            found.append(dead)
        else:
            found += detectors.errors(after, action, self.baseline)
            found += detectors.harm(before, after, action, index - self.last_assist <= 3)
            found += self._watch(action, after, result.get("main_thread_ms"))
            if not self.spoiled and not result.get("assisted"):
                found += self._wealth(action, before, after, result)
        for finding in found:
            finding.steps = finding.steps or here
        self.result = result
        return found

    def finish(self) -> list[Finding]:
        """Look once more at a quiet server: slow leaks need time, not another action."""
        if self.spoiled or not self.trace:
            return []
        last, before, found = self.trace[-1], self.view, []
        view = self.view = self.target.idle(40)
        if not view.alive:
            self.spoiled, found = True, [detectors.crash(before, view, last)]
        else:
            found = detectors.errors(view, last, self.baseline)
            leaking = view.entity_total > sum(self.settled.values())
            if leaking or (view.tick_ms or 0) >= self.baseline.slow_ms:
                found += self._watch(last, view, None, force=leaking)
        for finding in found:
            finding.steps = finding.steps or list(self.trace)
        return found

    def _watch(self, action, after, blocked_ms, force=False) -> list[Finding]:
        extra = {k: v - self.settled.get(k, 0) for k, v in after.entities.items() if v > self.settled.get(k, 0)}
        costs = [max(after.tick_ms or 0.0, blocked_ms or 0.0)]
        grew, slow = force or sum(extra.values()) >= self.settings.growth_threshold, costs[0] >= self.baseline.slow_ms
        if not grew and not slow:
            return []
        before_total, start, found = sum(self.settled.values()), after.tick, []
        series = [(after.tick, after.entity_total)]
        verdict, info, chunk, slow_since = "recovered", {}, 40, time.monotonic()
        while series[-1][0] - start < self.settings.settle_ticks:
            # A server that needs 200 ms per tick makes every look expensive, so look in shorter pieces.
            view = self.view = self.target.idle(max(4, min(chunk, int(1000 / max(1.0, costs[-1])))))
            if not view.alive:
                self.spoiled = True
                found.append(detectors.crash(after, view, action))
                break
            found += detectors.errors(view, action, self.baseline)
            found += detectors.harm(after, view, action, False)
            series.append((view.tick, view.entity_total))
            costs.append(view.tick_ms or 0.0)
            if grew:
                verdict, info = detectors.growth_verdict(series, before_total, self.baseline)
            calm = costs[-1] < self.baseline.slow_ms
            if calm:
                slow_since = time.monotonic()
            if len(series) >= 6 and (verdict == "recovered" and calm or view.entity_total >= self.settings.entity_cap
                                     or not calm and time.monotonic() - slow_since >= self.settings.slow_seconds):
                break
            if verdict == "recovered" and calm and len(series) >= 3:
                break
            chunk = min(200, chunk + 20)
        if grew and info and info["peak"] - info["before"] < self.settings.growth_threshold:
            grew = False        # a few mobs or items are not worth a line in the report
        if grew and info:
            now = self.view.entities if self.view.alive else after.entities
            peak = {k: max(now.get(k, 0), after.entities.get(k, 0)) - self.settled.get(k, 0) for k in {*now, *after.entities}}
            subject = max(peak, key=lambda k: (peak[k], k))
            found.append(detectors.growth(verdict, info, subject, action.signature, series[-1][0] - start))
            self.settled = dict(now)
        else:
            subject = None
        slow_finding = detectors.lag(costs, self.baseline, action.signature, f"growth of {subject}" if grew and verdict == "runaway" else action.signature)
        if slow_finding:
            found.append(slow_finding)
        if verdict == "runaway" or slow_finding and slow_finding.score >= detectors.BUG:
            self.spoiled = True
        # The wait is part of history but not an action somebody chose.
        self.points[-1] = self.view
        return found

    def _wealth(self, action, before, after, result) -> list[Finding]:
        now, was = after.items, before.items
        richer = any(v > was.get(k, 0) for k, v in now.items()) or \
            after.balance is not None and before.balance is not None and after.balance > before.balance + 1e-6
        last = len(self.trace)
        if result.get("taken"):
            taken = self._taken(action, before)
            if taken:
                return [taken]
        if not richer:
            return []
        for start in range(last - 1, max(-1, last - 9), -1):
            segment = self.trace[start:last]
            if start <= self.last_assist and self.trace[self.last_assist].kind not in ASSISTED:
                break       # the harness handed out an item in between
            if any(s.kind in ASSISTED | {"respawn"} for s in segment):
                break
            gain = detectors.wealth_gain(self.points[start], after)
            if gain is None:
                continue
            subject = detectors.gain_subject(gain)
            placed = any(s.kind == "place" and str(s.get("item", "")).upper() == subject for s in segment)
            if detectors.natural(segment) and not placed:
                return []
            dipped = any(detectors.dipped_below(self.points[start], point) for point in self.points[start + 1:last])
            steps, rounds = list(self.trace), self.settings.repeats
            repeats = self._pays(segment, rounds)
            by_itself = odd = False
            if repeats == rounds:
                # Controls: does it also arrive when nobody acts, or for an ordinary version of a strange input?
                pause = Action.of("wait", action.actor, ticks=max(1, sum(s.get("ticks", 1) for s in segment)))
                by_itself = segment[-1].kind == "wait" or self._pays([pause], rounds) == rounds
                if not by_itself and any(s.nonsense for s in segment):
                    plain = [[s.sane()[i] if s.nonsense else s for s in segment] for i in (0, 1)]
                    odd = not any(self._pays(version, 1) for version in plain)
            if repeats < self.settings.repeats and detectors.natural(self.trace[max(0, start - 5):start]):
                return []
            finding = detectors.gain_finding(segment, gain, repeats, rounds, dipped=dipped, by_itself=by_itself, odd_input=odd)
            finding.steps = steps
            return [finding]
        return []

    def _taken(self, action, before) -> Finding | None:
        """A menu gave its own item away: open it again and see whether the item is back for the next taker."""
        opened = len(self.trace) - 1
        while opened > 0 and self.points[opened].players[action.actor].menu is not None:
            opened -= 1
        steps, segment = list(self.trace), self.trace[opened:]
        if any(s.kind in ASSISTED | PRODUCTIVE for s in segment) or len(segment) > 8:
            return None
        gain = detectors.wealth_gain(before, self.view)
        self._quiet(Action.of("close", action.actor))
        rounds = self.settings.repeats
        repeats = self._pays([*segment, Action.of("close", action.actor)], rounds) if self.view.alive else 0
        if repeats < rounds or not gain:
            return None         # a real container that is empty afterwards, like a chest or a backpack
        finding = detectors.gain_finding(segment, gain, repeats, rounds, taken=True)
        finding.steps = steps
        return finding

    def _pays(self, segment, rounds: int) -> int:
        """How many times in a row the segment leaves the players richer."""
        for done in range(rounds):
            earlier = self.view
            for step in segment:
                self._quiet(step)
            if not self.view.alive or not detectors.wealth_gain(earlier, self.view):
                return done
        return rounds

    def _quiet(self, action):
        self.target.perform(action)
        self.view = self.target.observe()
        self.trace.append(action)
        self.points.append(self.view)
        if not self.view.alive:
            self.spoiled = True

    def replay(self, steps) -> list[Finding]:
        """Run a fixed sequence from a clean start."""
        self.start()
        found = []
        for action in steps:
            found += self.step(action)
            if self.spoiled:
                return found
        return found + self.finish()


class Explorer:
    def __init__(self, target, hints: Hints | None = None, *, settings: Settings | None = None, known: KnownEvents | None = None,
                 players=("Alex", "Blair"), on_event=None, clock=time.monotonic):
        self.target, self.hints, self.settings = target, hints or Hints(), settings or Settings()
        self.known, self.players, self.clock = known or KnownEvents(), list(players), clock
        self.emit = on_event or (lambda kind, data: None)
        self.findings: dict[str, Finding] = {}
        self.features: set = set()
        self.corpus: list[tuple[float, list[Action]]] = []
        self.stats = {"steps": 0, "episodes": 0, "rejected": 0, "replays": 0, "by_kind": {}, "commands_tried": set()}
        self.notes: list[str] = list(getattr(target, "notes", ()))

    # ------------------------------------------------------------ novelty

    def _features(self, action, view, result) -> set:
        seen = {("result", action.signature, bool(result.get("ok", True)))}
        for name, lines in view.messages.items():
            seen |= {("message", template(line, self.players)) for line in lines[:20]}
        for name, player in view.players.items():
            if player.menu:
                items = player.menu.get("items", [])
                seen.add(("menu", template(player.menu.get("title") or "", self.players), tuple(sorted((i["slot"], i.get("material")) for i in items))))
            seen |= {("item", item, int(math.log2(max(1, n)))) for item, n in player.items.items()}
            if player.balance is not None:
                seen.add(("balance", int(math.copysign(math.log10(1 + abs(player.balance)), player.balance)) if math.isfinite(player.balance) else "broken"))
            seen.add(("state", player.gamemode, player.dead, player.online))
        seen |= {("entity", kind, int(math.log2(max(1, n)))) for kind, n in view.entities.items()}
        seen |= {("error", error_signature(e)[0]) for e in view.errors}
        return seen

    def _record(self, finding: Finding) -> None:
        old = self.findings.get(finding.key)
        if old is None:
            self.findings[finding.key] = finding
            self.emit("explore.finding", {"id": finding.id, "title": finding.title, "score": finding.score, "tier": finding.tier})
        else:
            old.seen += 1
            if finding.score > old.score or finding.score == old.score and len(finding.steps) < len(old.steps):
                finding.seen = old.seen
                self.findings[finding.key] = finding

    # ------------------------------------------------------------ search

    def run(self) -> dict:
        s = self.settings
        self.monitor = Monitor(self.target, s)
        self.baseline = self.monitor.calibrate()
        if not self.monitor.view.alive:
            raise LabError("SERVER_NOT_READY", "The server was gone before the first action", {"detail": self.monitor.view.detail[-2000:]})
        try:
            listed = self.target.discover() or {}
            hints_from_runtime(listed, self.hints)
            self.notes += [f"The server could not list its {gap}" for gap in listed.get("unavailable", ())]
        except LabError as error:
            self.notes.append(f"Registered commands could not be listed: {error}")
        self.generator = ActionGenerator(self.hints, self.players, s.seed, self.target.actions)
        if self.baseline.tick_ms >= 50:
            self.notes.append(f"The server was already below 20 TPS before any action ({self.baseline.tick_ms:.0f} ms per tick)")
        self.emit("explore.started", {"seed": s.seed, "commands": len(self.hints.commands), "places": len(self.hints.places)})
        started = self.clock()      # booting and learning the idle state is not search time
        while self.stats["steps"] < s.max_steps and self.clock() - started < s.max_seconds:
            self._episode(started)
        self.stats["search_seconds"] = round(self.clock() - started, 1)
        self._verify()
        self.stats["seconds"] = round(self.clock() - started, 1)
        return self.report()

    def _episode(self, started) -> None:
        s, random = self.settings, self.generator.random
        self.stats["episodes"] += 1
        self.monitor.start()
        planned = []
        if self.corpus and random.random() < 0.5:
            planned = self.generator.mutate(random.choices([c for _, c in self.corpus], weights=[w for w, _ in self.corpus])[0])[-s.episode_steps // 2:]
        for _ in range(s.episode_steps):
            if self.stats["steps"] >= s.max_steps or self.clock() - started >= s.max_seconds:
                return
            action = planned.pop(0) if planned else self.generator.next(self.monitor.view)
            found = self.monitor.step(action)
            self._count(action)
            for finding in found:
                self._record(finding)
            features = self._features(action, self.monitor.view, self.monitor.result)
            for lines in self.monitor.view.messages.values():
                for line in lines[:20]:
                    for name, shape in self.hints.usage(line):
                        self.generator.learn(name, shape)
            news = features - self.features
            self.features |= news
            self.generator.reward(action, len(news))
            if news:
                self.corpus.append((min(len(news), 10), list(self.monitor.trace)))
                self.corpus = self.corpus[-300:]
            if self.monitor.spoiled:
                return
        for finding in self.monitor.finish():
            self._record(finding)

    def _count(self, action) -> None:
        self.stats["steps"] += 1
        self.stats["by_kind"][action.kind] = self.stats["by_kind"].get(action.kind, 0) + 1
        self.stats["rejected"] += not self.monitor.result.get("ok", True)
        if action.kind == "command":
            self.stats["commands_tried"].add(str(action.get("text")).split()[0].lower())

    # ------------------------------------------------------------ confirm and shorten

    def _replay(self, steps, key) -> Finding | None:
        self.stats["replays"] += 1
        return next((f for f in self.monitor.replay(steps) if f.key == key), None)

    def _verify(self) -> None:
        """Highest suspicion first, so a spent budget leaves the least interesting ones unconfirmed."""
        deadline = self.clock() + self.settings.verify_seconds
        for finding in sorted(self.findings.values(), key=lambda f: -f.score):
            if finding.tier != "info" and self.clock() < deadline:
                self._confirm(finding, deadline)
        self._merge()
        for finding in self.findings.values():
            finding.known = self.known.match(finding)

    def _merge(self) -> None:
        """Different routes can shrink to the same steps; keep the most telling one."""
        best: dict[tuple, Finding] = {}
        for finding in sorted(self.findings.values(), key=lambda f: (-f.score, len(f.steps))):
            steps = tuple(sorted({s.signature for s in finding.steps})) if finding.status == "confirmed" else (finding.key,)
            kept = best.setdefault((finding.kind, finding.subject, steps), finding)
            if kept is not finding:
                kept.seen += finding.seen
        self.findings = {f.key: f for f in best.values()}

    def _confirm(self, finding: Finding, deadline: float) -> None:
        wanted, steps, best = self.settings.confirmations, finding.steps, None
        # Most problems need only their last few actions; try those before replaying the whole episode.
        for size in (1, 2, 4, 8):
            if size < len(steps) and self.clock() < deadline:
                hit = self._replay(steps[-size:], finding.key)
                if hit:
                    steps, best = steps[-size:], hit
                    break
        hits = attempts = 0
        for _ in range(wanted):
            if self.clock() >= deadline and attempts:
                break
            hit = self._replay(steps, finding.key)
            attempts, hits, best = attempts + 1, hits + bool(hit), hit or best
        finding.reproduced = {"hits": hits, "attempts": attempts, "original_steps": len(finding.steps)}
        if not hits:
            finding.status = "not-reproduced"
            finding.because(-25, f"Did not happen again in {attempts} clean runs")
            return
        finding.status = "confirmed" if hits == attempts and attempts >= wanted else "flaky"
        if finding.status == "confirmed":
            def reproduces(candidate):
                nonlocal best
                if self.clock() >= deadline:
                    return candidate is steps
                hit = self._replay(candidate, finding.key)
                best = hit or best
                return hit is not None
            shorter = steps
            try:
                rough = self._rough(steps, reproduces) if len(steps) > 4 else steps
                result = minimize(rough, reproduces, budget=self.settings.replay_budget)
                shorter = result["steps"]
                shorter = self._plainer(shorter, reproduces)
                finding.reproduced["shortest_proven"] = not result["budget_exhausted"] and self.clock() < deadline
            except ValueError:
                finding.status = "flaky"
            steps = shorter
        if best is not None:
            finding.title, finding.reasons, finding.evidence, finding.trigger = best.title, best.reasons, best.evidence, best.trigger
        finding.steps = list(steps)

    @staticmethod
    def _rough(steps, reproduces) -> list[Action]:
        """Cheap guesses first: one player is usually enough, and strolling or chatting rarely matters."""
        last = len(steps) - 1
        for keep in (lambda s: s.actor == steps[last].actor, lambda s: s.kind in ("command", "click", "teleport", "interact", "place"),
                     lambda s: s.kind == "command"):
            shorter = [s for i, s in enumerate(steps) if i == last or keep(s)]
            if len(shorter) < len(steps) and reproduces(shorter):
                steps, last = shorter, len(shorter) - 1
        return steps

    @staticmethod
    def _plainer(steps, reproduces) -> list[Action]:
        """Drop command words that play no part, from the end."""
        steps = list(steps)
        for index, step in enumerate(steps):
            while step.kind == "command" and " " in step.get("text"):
                shorter = Action.of("command", step.actor, text=step.get("text").rsplit(" ", 1)[0])
                if not reproduces([*steps[:index], shorter, *steps[index + 1:]]):
                    break
                step = steps[index] = shorter
        return steps

    # ------------------------------------------------------------ result

    def report(self) -> dict:
        self.notes += [n for n in getattr(self.target, "notes", ()) if n not in self.notes]
        ordered = sorted(self.findings.values(), key=lambda f: (-f.score, f.kind, f.subject))
        tried = self.stats["commands_tried"]
        groups = {"findings": [f for f in ordered if not f.known and f.tier != "info"], "known_events": [f for f in ordered if f.known],
                  "observations": [f for f in ordered if not f.known and f.tier == "info"]}
        return {"schema": "enswright.explore/v1", "target": self.target.name, "seed": self.settings.seed,
                "summary": {"bugs": sum(f.tier == "bug" and f.status == "confirmed" for f in groups["findings"]),
                            "review": sum(not (f.tier == "bug" and f.status == "confirmed") for f in groups["findings"]),
                            "known": len(groups["known_events"]), "observations": len(groups["observations"])},
                **{name: [f.as_dict() for f in group] for name, group in groups.items()},
                "coverage": {**{k: v for k, v in self.stats.items() if k != "commands_tried"}, "distinct_behaviours": len(self.features),
                             "commands_known": len(self.hints.commands), "commands_tried": sorted(tried & set(self.hints.commands)),
                             "commands_untried": sorted(set(self.hints.commands) - tried),
                             "places_known": len(self.hints.places), "places_visited": len(self.generator.visited),
                             "actions_unavailable": sorted(set(KINDS) - set(self.target.actions))},
                "baseline": {"tick_ms": round(self.baseline.tick_ms, 2), "entities": self.baseline.entities, "startup_errors": sorted(self.baseline.errors)},
                "hint_sources": self.hints.sources, "hint_problems": self.hints.problems, "notes": self.notes,
                "limits": ["An empty list means nothing was found within this budget, not that the server has no bugs",
                           "The score orders suspicion; only 'confirmed' findings were seen again on a clean start",
                           "A time limit can change what one seed explores; use a step limit to repeat a run exactly"]}


def explore(target, hints=None, *, output=None, known=None, players=("Alex", "Blair"), on_event=None, **settings) -> dict:
    """Run one exploration and write its report when `output` is given."""
    explorer = Explorer(target, hints, settings=Settings(**settings), known=known, players=players, on_event=on_event)
    try:
        report = explorer.run()
    finally:
        target.close()
    if output is not None:
        from .report import write
        report["files"] = write(report, output)
    return report
