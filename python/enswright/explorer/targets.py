"""Where the explorer plays: the mock JVM, or a real server with protocol bots.

A target offers `fresh`, `perform`, `observe`, `idle`, `discover` and `close`, and says in `notes`
and `actions` what it cannot do. Nothing is silently skipped.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import shutil
import time
from ..errors import CapabilityError, LabError
from .actions import KINDS, Action
from .observation import Observation, PlayerView, split_errors

UNSUPPORTED_BY_MOCK = "UnimplementedOperationException"


def _players(data: dict) -> dict:
    return {name: PlayerView(True, v["dead"], v["health"], v["op"], v["gameMode"], v["items"], v.get("balance"), v.get("menu"), (v["x"], v["y"], v["z"]))
            for name, v in data.items()}


def _warm_archive(lab, runtime: Path, plugin: str) -> tuple[str, ...]:
    """JVM options that halve start-up by sharing loaded classes; any problem just means a slower start."""
    from ..fastboot import default_cache
    quick = ("-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC")
    try:
        stamp = runtime.stat()
        key = hashlib.sha256(f"{lab.java}|{runtime}|{stamp.st_size}|{stamp.st_mtime_ns}".encode()).hexdigest()[:16]
        folder = default_cache() / "cds"
        archive = folder / f"mock-{key}.jsa"
        if not archive.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            draft = folder / f"{archive.name}.{os.getpid()}.tmp"
            session = lab.mock(runtime, [plugin], jvm_args=(*quick, f"-XX:ArchiveClassesAtExit={draft}"))
            session.call("player.create", name="Warm")
            session.close()
            lab.sessions.pop(session.id, None)
            if not draft.is_file():
                return quick
            os.replace(draft, archive)
        return *quick, f"-XX:SharedArchiveFile={archive}", "-Xshare:auto"
    except (LabError, OSError):
        return quick


class MockTarget:
    """Real plugin code on MockBukkit with a virtual clock. Every clean start is a new JVM."""
    name, realtime = "mock", False
    actions = frozenset(KINDS)

    def __init__(self, plugins, *, runtime_jar=None, root=".enswright/explore", java=None, players=("Alex", "Blair"), spares=2, timeout=30):
        from ..fastboot import default_dist_jar, default_java
        from ..lab import Lab
        self.runtime = Path(runtime_jar or default_dist_jar("EnsWright-MockRuntime.jar"))
        self.plugins, self.player_names, self.timeout = [str(p) for p in plugins], list(players), timeout
        if not self.plugins:
            raise ValueError("The mock backend needs at least one plugin JAR")
        self.lab, self.session, self.starts, self.notes = Lab(root, java or default_java()), None, 0, [
            "The mock runs plugin code, not Minecraft: no physics, mob AI, redstone or world generation"]
        self.jvm_args = _warm_archive(self.lab, self.runtime, self.plugins[0])
        # Starting a JVM is most of the cost, so the next ones warm up while this one plays.
        self.pool, self.spares = ThreadPoolExecutor(max_workers=spares), []
        self.spare_count = spares

    def _boot(self):
        session = self.lab.mock(self.runtime, self.plugins, timeout=self.timeout, jvm_args=self.jvm_args)
        for name in self.player_names:
            session.call("player.create", name=name)
        return session

    def _retire(self, session):
        self.lab.sessions.pop(session.id, None)
        try:
            session.close()
        except (LabError, OSError):
            pass
        shutil.rmtree(session.directory, ignore_errors=True)

    def fresh(self, hard=True):
        if self.session is not None:
            self.pool.submit(self._retire, self.session)
        self.session = self.spares.pop(0).result() if self.spares else self._boot()
        while len(self.spares) < self.spare_count:
            self.spares.append(self.pool.submit(self._boot))
        self.starts += 1
        self.gone, self.errors, self.offline, self.dead = "", [], set(), {}
        self.idle(2)
        return self.observe()

    def _call(self, operation, **params):
        try:
            return self.session.call(operation, **params)
        except CapabilityError:
            raise
        except LabError as error:
            if error.code not in ("TRANSPORT_FAILURE", "PROCESS_EXITED", "SESSION_BROKEN", "ENCODING_ERROR"):
                raise
            log = "\n".join(list(self.session.owned.log)[-80:])
            running = self.session.owned.process.poll() is None
            self.gone = (f"No answer for {self.timeout} seconds; the main thread is blocked" if running else "The server process exited") + "\n" + log
            return None

    def _act(self, action: Action):
        return self._call("explore.act", player=action.actor, kind=action.kind, **dict(action.params))

    def perform(self, action: Action) -> dict:
        if self.gone:
            return {"ok": False}
        if action.kind == "click" and action.get("button") is None:
            action = Action.of("click", action.actor, slot=action.get("slot"), button=0)
        try:
            result = self._act(action)
        except LabError as error:
            return {"ok": False, "error": str(error)}
        if result is None:
            return {"ok": False}
        self._keep(result["errors"])
        return {"ok": result["ok"], "main_thread_ms": result["mainThreadMs"], "taken": result["taken"]}

    def _keep(self, errors):
        for text in errors:
            if UNSUPPORTED_BY_MOCK in text:
                called = re.search(r"at org\.mockbukkit\.mockbukkit\.([\w.$]+)\(", text)
                note = f"The mock cannot do this, so that code path was not tested: {called.group(1) if called else 'unknown call'}"
                if note not in self.notes and len(self.notes) < 40:
                    self.notes.append(note)
            else:
                self.errors.append(text)

    def idle(self, ticks):
        self.perform(Action.of("wait", self.player_names[0], ticks=ticks))
        return self.observe()

    def observe(self) -> Observation:
        data = None if self.gone else self._call("explore.observe")
        if data is None:
            return Observation(alive=False, detail=self.gone)
        seen = Observation(True, data["tick"], data["tickMs"], data["entities"], _players(data["players"]), self.errors)
        for name in self.player_names:
            if name in seen.players:
                seen.messages[name] = self._call("player.messages", player=name) or []
        self.errors = []
        return seen

    def discover(self) -> dict:
        found = self._call("discover") or {}
        for command in found.get("commands", ()):
            try:
                command["suggestions"] = self._call("explore.suggest", player=self.player_names[0], line=f"{command['name']} ") or []
            except LabError:
                command["suggestions"] = []
        return found

    def close(self):
        for spare in self.spares:
            try:
                self._retire(spare.result())
            except (LabError, OSError):
                pass
        if self.session is not None:
            self._retire(self.session)
        self.pool.shutdown(wait=True)
        self.lab.close()


class ServerTarget:
    """A real server process with protocol bots as players.

    The bridge plugin gives exact entity, tick and inventory data. Without it (mods, datapacks on
    vanilla) the bots' own view is used, which sees only what is near them; `notes` says so.
    """
    name, realtime = "server", True

    def __init__(self, launch, bots, *, version, players=("Alex", "Blair"), balance_command=None, balance_pattern=r"(-?\d[\d.,]*)", sleep=time.sleep):
        """`launch()` returns a started server (see launch.RunningServer); `bots()` returns a bot session."""
        self.launch, self.make_bots, self.version, self.player_names, self.sleep = launch, bots, version, list(players), sleep
        self.balance_command, self.balance_pattern = balance_command, re.compile(balance_pattern)
        self.server = self.bots = None
        self.clock_useless = False
        self.starts, self.notes, self.actions = 0, ["Bots reach far places by teleport; how a player gets there was not tested"], frozenset(KINDS) - {"teleport", "die"}

    # ------------------------------------------------------------ life cycle

    def fresh(self, hard=True):
        self._stop()
        self.server = self.launch()
        for note in getattr(self.launch, "notes", ()):
            self._note(note)
        self.starts += 1
        self.actions = frozenset(KINDS) if self.server.can_command else frozenset(KINDS) - {"teleport", "die"}
        if self.server.bridge is None:
            self._note("No bridge on this server: only entities the bots can see are counted, tick time is estimated from the world "
                       "clock, and operator rights are not visible")
        self.bots, self.connected, self.kicks = self.make_bots(), set(), {}
        for name in self.player_names:
            self._join(name)
        self.quiet = True       # nobody has acted yet
        self.clock, self.began = {}, time.monotonic()
        self.sleep(1)
        return self.observe()

    def _note(self, text):
        if text not in self.notes and len(self.notes) < 40:
            self.notes.append(text)

    def _join(self, name):
        self.bots.call("bot.create", name=name, port=self.server.port, version=self.version)
        self.connected.add(name)
        self.kicks.pop(name, None)

    def _stop(self):
        for part in (self.bots, self.server):
            if part is not None:
                try:
                    part.close()
                except (LabError, OSError):
                    pass
        self.bots = self.server = None

    close = _stop

    # ------------------------------------------------------------ actions

    def _lend(self, action) -> bool:
        item = str(action.get("item") or "")
        if not item:
            return False
        if self.server.bridge is not None:
            self.server.bridge.call("explore.prepare", player=action.actor, item=item)
        elif self.server.can_command:
            self.server.command(f"give {action.actor} {item.lower()} 1")
        else:
            return False
        self.sleep(0.15)
        try:
            self.bots.call("player.equip", player=action.actor, item=item.lower().removeprefix("minecraft:"))
        except LabError:
            pass
        return True

    def perform(self, action: Action) -> dict:
        actor, bots, result = action.actor, self.bots, {"ok": True}
        if not self.server.alive:
            return {"ok": False}
        if actor not in self.connected and action.kind not in ("wait", "relog"):
            return {"ok": False, "error": "player is offline"}
        self.quiet = self.quiet and action.kind == "wait"
        try:
            if action.kind == "wait":
                self.sleep(action.get("ticks") / 20)
                return result
            if action.kind == "command":
                bots.call("player.command", player=actor, command=action.get("text"))
            elif action.kind == "chat":
                bots.call("player.chat", player=actor, message=str(action.get("text")).lstrip("/")[:250] or "hello")
            elif action.kind == "click":
                bots.call("inventory.click", player=actor, slot=action.get("slot"), button=action.get("button") or 0, allowUnconfirmed=True)
            elif action.kind == "close":
                bots.call("inventory.close", player=actor)
            elif action.kind == "teleport":
                self.server.command(f"tp {actor} {action.get('x'):g} {action.get('y'):g} {action.get('z'):g}")
                self.sleep(0.5)
            elif action.kind == "die":
                self.server.command(f"kill {actor}")
            elif action.kind == "respawn":
                bots.call("player.respawn", player=actor)
            elif action.kind == "relog":
                if actor in self.connected:
                    bots.call("bot.disconnect", player=actor)
                    self.connected.discard(actor)
                    self.sleep(0.5)
                self._join(actor)
            elif action.kind == "move":
                bots.call("player.move", player=actor, direction=action.get("direction"), ticks=action.get("ticks"))
            elif action.kind == "sneak":
                bots.call("player.move", player=actor, direction="sneak", ticks=3)
            elif action.kind == "drop":
                bots.call("player.drop", player=actor, all=bool(action.get("all")))
            elif action.kind == "attack":
                bots.call("player.attack", player=actor)
            else:
                result["assisted"] = self._lend(action)
                at = bots.call("player.state", player=actor)["position"]
                spot = {axis: int(at[axis] // 1) + int(action.get("d" + axis) or 0) for axis in "xyz"}
                if action.kind == "break":
                    bots.call("player.dig", player=actor, **spot)
                elif action.kind == "place":
                    bots.call("player.place", player=actor, **{**spot, "y": spot["y"] if action.get("dy") else spot["y"] - 1}, face="up")
                else:
                    bots.call("player.interact", player=actor, **spot)
        except LabError as error:
            if error.code in ("TRANSPORT_FAILURE", "PROCESS_EXITED", "SESSION_BROKEN"):
                raise LabError("BOT_RUNTIME_LOST", "The bot process stopped; this says nothing about the server", {"cause": str(error)}) from error
            result.update(ok=False, error=str(error))
        self.sleep(0.15)
        return result

    # ------------------------------------------------------------ observation

    def idle(self, ticks):
        self.sleep(ticks / 20)
        return self.observe()

    def observe(self) -> Observation:
        lines = self.server.new_lines()
        if not self.server.alive:
            self.sleep(0.3)         # the last words of a dying process arrive a moment later
            lines += self.server.new_lines()
        seen = Observation(errors=split_errors(lines))
        if self.server.alive and self.server.bridge is not None:
            try:
                data = self.server.bridge.call("explore.observe")
            except CapabilityError:
                self._note("The installed bridge is older than the explorer; rebuild it for exact data")
                self.server.bridge, data = None, None
            except LabError as error:
                return Observation(False, detail=f"The bridge stopped answering: {error}\n" + "\n".join(self.server.tail()), errors=seen.errors)
            if data is not None:
                seen.tick, seen.tick_ms, seen.entities, seen.players = data["tick"], data["tickMs"], data["entities"], _players(data["players"])
        if not self.server.alive:
            return Observation(False, detail="The server process exited\n" + "\n".join(lines[-60:]), errors=seen.errors)
        for name in self.player_names:
            if name not in self.connected:
                seen.players[name] = PlayerView(online=False, kick=self.kicks.get(name))
                continue
            state = self.bots.call("player.state", player=name)
            if not state["connected"]:
                self.connected.discard(name)
                self.kicks[name] = (state.get("kick") or {}).get("reason") or "connection closed"
                seen.players[name] = PlayerView(online=False, kick=self.kicks[name])
                continue
            seen.messages[name] = self.bots.call("player.messages", player=name)
            if self.server.bridge is None:
                self._from_bot(name, state, seen)
        if self.balance_command:
            self._ask_balance(seen)
        return seen

    def _from_bot(self, name, state, seen):
        window, items = self.bots.call("inventory.snapshot", player=name), {}
        size, menu = window["size"], None
        own = window["items"]
        if window.get("title") or window.get("titleComponent"):
            top = max(0, size - 36)
            menu = {"title": window["title"], "size": top, "items": [i for i in own if i["slot"] < top]}
            own = [i for i in own if i["slot"] >= top]
        for item in own:
            key = item["material"].upper()
            items[key] = items.get(key, 0) + item["amount"]
        at = state.get("position") or {}
        seen.players[name] = PlayerView(True, (state["health"] or 0) <= 0, state["health"], False, str(state.get("gameMode") or "").upper() or None, items, None,
                                        menu, (at.get("x"), at.get("y"), at.get("z")))
        known = seen.__dict__.setdefault("_ids", set())
        for ident, kind in self.bots.call("entities.census", player=name):
            if ident not in known:
                known.add(ident)
                seen.entities[kind.upper()] = seen.entities.get(kind.upper(), 0) + 1
        age, now = state.get("worldAge"), time.monotonic()
        # Not every server sends its clock often, so waiting is counted in real time.
        seen.tick = int((now - self.began) * 20)
        if age is not None and not self.clock_useless:
            old_age, old_time = self.clock.get(name, (None, None))
            # The clock packet comes once a second, so shorter spans would only measure its jitter.
            if old_age is None or age < old_age:
                self.clock[name] = (age, now)
            elif now - old_time >= 3:
                busy = (now - old_time) * 1000 / max(1, age - old_age)
                if busy > 1000 and self.quiet:
                    self.clock_useless = True
                    self._note("This server does not send a usable world clock, so slow ticks cannot be seen without the bridge")
                    return
                seen.tick_ms = max(seen.tick_ms or 0.0, 0.0 if busy < 60 else busy)
                self.clock[name] = (age, now)

    def _ask_balance(self, seen):
        for name in list(self.connected):
            self.bots.call("player.command", player=name, command=self.balance_command)
        self.sleep(0.4)
        for name in list(self.connected):
            for line in self.bots.call("player.messages", player=name):
                found = self.balance_pattern.search(line)
                if found and name in seen.players:
                    try:
                        seen.players[name].balance = float(found.group(1).replace(",", ""))
                    except ValueError:
                        pass

    def discover(self) -> dict:
        if self.server.bridge is not None:
            found = self.server.bridge.call("discover")
            for command in found.get("commands", ()):
                try:
                    command["suggestions"] = self.server.bridge.call("explore.suggest", player=self.player_names[0], line=f"{command['name']} ")
                except LabError:
                    command["suggestions"] = []
            return found
        names = self.bots.call("commands.list", player=self.player_names[0])
        return {"commands": [{"name": n["name"], "suggestions": n["words"], "shapes": n["shapes"]} for n in names]}
