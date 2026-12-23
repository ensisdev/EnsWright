"""A tiny scripted world with the explorer's target contract.

It is a test bench for the search itself: no Minecraft code runs here, so a pass says
nothing about a real plugin.
"""
from __future__ import annotations
from .actions import KINDS, Action
from .observation import Observation, PlayerView


class SimulatedServer:
    """State that a simulated plugin may change."""

    def __init__(self, players):
        self.tick, self.alive, self.detail = 0, True, ""
        self.entities: dict[str, int] = {}
        self.players = {name: PlayerView(health=20.0, gamemode="SURVIVAL", balance=100.0, position=(0.0, 64.0, 0.0)) for name in players}
        self.errors: list[str] = []
        self.messages: dict[str, list[str]] = {name: [] for name in players}
        self.later: list[tuple[int, object]] = []
        self.base_ms = 2.0

    def say(self, player, text):
        self.messages[player].append(text)

    def broadcast(self, text):
        for name in self.players:
            self.say(name, text)

    def give(self, player, item, amount=1):
        items = self.players[player].items
        items[item] = items.get(item, 0) + amount
        if items[item] <= 0:
            del items[item]

    def spawn(self, kind, amount=1):
        self.entities[kind] = max(0, self.entities.get(kind, 0) + amount)

    def after(self, ticks, task):
        self.later.append((self.tick + ticks, task))


class SimulatedPlugin:
    """Override what the plugin reacts to. `commands` maps a name to its known words."""
    commands: dict[str, tuple[str, ...]] = {}
    places: tuple = ()

    def command(self, server, player, name, args): ...
    def action(self, server, action): ...
    def on_tick(self, server): ...
    def tick_cost(self, server) -> float:
        return server.base_ms + sum(server.entities.values()) * 0.02


class SimulatedTarget:
    name, realtime = "simulated", False
    actions = frozenset(KINDS)
    notes = ("Scripted simulation; no Minecraft or plugin code ran",)

    def __init__(self, plugins, players=("Alex", "Blair")):
        self.factories, self.player_names, self.starts = list(plugins), list(players), 0

    def fresh(self, hard=True):
        self.server, self.plugins = SimulatedServer(self.player_names), [make() for make in self.factories]
        self.starts += 1
        return self.observe()

    def discover(self):
        return {"commands": [{"name": n, "suggestions": list(w)} for p in self.plugins for n, w in p.commands.items()]}

    def _advance(self, ticks):
        cost = 0.0
        for _ in range(ticks):
            if not self.server.alive:
                break
            self.server.tick += 1
            due = [t for t in self.server.later if t[0] <= self.server.tick]
            self.server.later = [t for t in self.server.later if t[0] > self.server.tick]
            for _, task in due:
                task()
            for plugin in self.plugins:
                plugin.on_tick(self.server)
            cost += max([plugin.tick_cost(self.server) for plugin in self.plugins] or [self.server.base_ms])
        self.cost = cost / max(1, ticks)

    def perform(self, action: Action) -> dict:
        server, view = self.server, self.server.players[action.actor]
        if not server.alive:
            return {"ok": False, "error": "server is gone"}
        ok = True
        if action.kind == "respawn":
            view.dead, view.health = False, 20.0
        elif action.kind == "die":
            view.dead, view.health = True, 0.0
        elif action.kind in ("close", "relog"):
            pass
        elif action.kind == "teleport":
            view.position = (action.get("x"), action.get("y"), action.get("z"))
        elif action.kind == "drop" and view.items:
            item = next(iter(view.items))
            self.server.give(action.actor, item, -(view.items[item] if action.get("all") else 1))
        elif action.kind == "command":
            name, *args = action.get("text").split()
            owners = [p for p in self.plugins if name in p.commands]
            ok = bool(owners)
            for plugin in owners:
                try:
                    plugin.command(server, action.actor, name, args)
                except Exception as error:      # what a server does: log it and carry on
                    server.errors.append(f"[ERROR] Unhandled exception executing command '{name}'\njava.lang.{type(error).__name__}: {error}\n"
                                         f"\tat sim.{type(plugin).__name__}.command(Sim.java:1)")
        for plugin in self.plugins:
            plugin.action(server, action)
        if action.kind in ("close", "relog"):
            view.menu = None
        self._advance(action.get("ticks", 1) if action.kind in ("wait", "move") else 1)
        return {"ok": ok}

    def idle(self, ticks):
        self._advance(ticks)
        return self.observe()

    def observe(self):
        s = self.server
        import copy
        seen = Observation(s.alive, s.tick, getattr(self, "cost", s.base_ms), {k: v for k, v in s.entities.items() if v},
                           copy.deepcopy(s.players), s.errors, s.messages, s.detail)
        s.errors, s.messages = [], {name: [] for name in s.players}
        return seen

    def close(self):
        pass
