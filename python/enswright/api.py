"""Playwright-style ergonomic Python SDK (`EnsWright`, `expect`) for Minecraft testing."""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
import re
import shutil
from .errors import LabError
from .fastboot import default_cache, default_dist_jar, default_java
from .lab import Lab
from .shot import RealClientRig
from .telemetry_bus import StudioBus

_ORIGINAL_REAL_CLIENT_RIG = RealClientRig
_UNSUPPORTED_CODES = {"UNSUPPORTED", "METHOD_NOT_SUPPORTED", "CAPABILITY_UNSUPPORTED", "NOT_SUPPORTED"}


class Expectation:
    def __init__(self, actual):
        self.actual = actual

    def to_equal(self, expected):
        if self.actual != expected:
            raise AssertionError(f"Expected {expected!r}, got {self.actual!r}")
        return self

    def to_not_equal(self, unexpected):
        if self.actual == unexpected:
            raise AssertionError(f"Expected value not to equal {unexpected!r}")
        return self

    def to_contain(self, needle):
        hay = self.actual
        if isinstance(hay, (list, tuple, set)):
            found = any(needle in str(item) if isinstance(item, str) and isinstance(needle, str) else item == needle for item in hay)
            if not found:
                raise AssertionError(f"Expected {hay!r} to contain {needle!r}")
            return self
        if isinstance(hay, dict):
            if needle not in hay and needle not in str(hay):
                raise AssertionError(f"Expected dict to contain {needle!r}: {hay!r}")
            return self
        if str(needle) not in str(hay):
            raise AssertionError(f"Expected {hay!r} to contain {needle!r}")
        return self

    def to_match(self, pattern):
        text = "\n".join(str(x) for x in self.actual) if isinstance(self.actual, (list, tuple)) else str(self.actual)
        if not re.search(pattern, text):
            raise AssertionError(f"Expected {text!r} to match /{pattern}/")
        return self

    def to_have_title(self, expected):
        title = self.actual.get("title") if isinstance(self.actual, dict) else getattr(self.actual, "title", None)
        if str(expected) not in str(title or ""):
            raise AssertionError(f"Expected inventory title containing {expected!r}, got {title!r}")
        return self

    def to_have_slot(self, slot: int, *, material: str | None = None, name: str | None = None):
        items = self.actual.get("items", []) if isinstance(self.actual, dict) else []
        match = next((it for it in items if it.get("slot") == slot), None)
        if not match:
            raise AssertionError(f"Expected slot {slot} to be occupied, found empty (items={items!r})")
        if material and str(match.get("material", "")).upper() != material.upper():
            raise AssertionError(f"Slot {slot} material expected {material}, got {match.get('material')}")
        if name and name not in str(match.get("name", "")):
            raise AssertionError(f"Slot {slot} name expected to contain {name!r}, got {match.get('name')!r}")
        return self

    def to_have_no_confirmed_bugs(self):
        """For an exploration report. Passing means nothing was found within that budget, not that nothing exists."""
        bugs = [f for f in self.actual["findings"] if f["tier"] == "bug" and f["status"] == "confirmed"]
        if bugs:
            raise AssertionError("The explorer confirmed problems:\n" + "\n".join(f"- {f['title']}: " + " -> ".join(f["steps_text"]) for f in bugs))
        return self

    def to_be_truthy(self):
        if not self.actual:
            raise AssertionError(f"Expected truthy value, got {self.actual!r}")
        return self

    def to_be_falsy(self):
        if self.actual:
            raise AssertionError(f"Expected falsy value, got {self.actual!r}")
        return self

    def to_have_length(self, count: int):
        actual_len = len(self.actual)
        if actual_len != count:
            raise AssertionError(f"Expected length {count}, got {actual_len}")
        return self

    def to_have_screenshot(self, baseline, *, threshold: int = 16, max_changed_ratio: float = 0.02, output=None):
        """Compare the actual screenshot against a baseline PNG (via `visual.compare_images`).

        `actual` may be a screenshot path or a capture-info dict with a ``path`` key
        (as returned by `RealClientContext.screenshot` / `RealClientRig.capture`).
        Returns `self` when it passes; raises `AssertionError` otherwise. Pillow is
        required — without it this fails loudly instead of silently skipping.
        """
        from .visual import compare_images

        actual = self.actual
        if isinstance(actual, dict):
            actual = actual.get("path")
        elif hasattr(actual, "path"):
            actual = getattr(actual, "path")
        if actual is None or not Path(actual).is_file():
            raise AssertionError(f"Expected screenshot to exist at {actual!r}, got {self.actual!r}")
        if not Path(baseline).is_file():
            raise AssertionError(f"Baseline screenshot not found: {baseline!r}")
        try:
            result = compare_images(
                baseline, actual,
                threshold=threshold, max_changed_ratio=max_changed_ratio, output=output,
            )
        except ImportError as exc:
            raise AssertionError(
                "Pillow is required for screenshot comparison (pip install Pillow)"
            ) from exc
        if not result.get("passed"):
            reason = result.get("reason") or (
                f"changed_ratio={result.get('changed_ratio')} "
                f"(changed_pixels={result.get('changed_pixels')}, "
                f"threshold={result.get('threshold')}, max_changed_ratio={result.get('max_changed_ratio')})"
            )
            raise AssertionError(f"Screenshot does not match baseline {baseline!r}: {reason}; full result: {result!r}")
        return self


def expect(actual) -> Expectation:
    return Expectation(actual)


class MockContext:
    def __init__(self, lab: Lab, session, bus: StudioBus):
        self.lab = lab
        self.session = session
        self.bus = bus

    def player(self, name: str = "Player1", *, create: bool = True):
        return self.session.player(name, create=create)

    def tick(self, ticks: int = 1):
        return self.session.advance(ticks)

    def command(self, cmd: str):
        return self.session.call("console.command", command=cmd.lstrip("/"))

    def discover(self):
        return self.session.call("discover")

    def displays(self, world: str = "world", **kw):
        return self.session.call("world.displays", world=world, **kw)

    def region_blocks(self, min_xyz: tuple[int, int, int], max_xyz: tuple[int, int, int], world: str = "world"):
        return self.session.call(
            "world.region.blocks",
            world=world,
            minX=min_xyz[0], minY=min_xyz[1], minZ=min_xyz[2],
            maxX=max_xyz[0], maxY=max_xyz[1], maxZ=max_xyz[2],
        )

    def call(self, method: str, **params):
        return self.session.call(method, **params)

    def object(self, root: str, name: str | None = None):
        return self.session.object(root, name)


def _format_coord(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


class RealClientContext:
    """Playwright-style handle to a real Minecraft client, backed by a `RealClientRig`.

    `rig` is normally a `RealClientRig` (started via `EnsWright.client`); a bare
    client session (anything with ``call``/``wait_for``) is also accepted, in which
    case rig-level helpers such as console commands and `capture` fall back to
    direct session calls. Methods route to the client bridge (`rig.client`),
    except `command` (server console, via the rig) and `screenshot` (rig capture).
    """

    def __init__(self, rig, bus: StudioBus | None = None):
        self.rig = rig
        self.bus = bus
        self._closed = False

    @property
    def client(self):
        rig_client = getattr(self.rig, "client", None) if self.rig is not None else None
        if rig_client is not None:
            return rig_client
        if self.rig is not None and callable(getattr(self.rig, "call", None)):
            return self.rig
        return None

    @property
    def session(self):
        return self.client

    def _require_client(self):
        client = self.client
        if client is None:
            raise LabError("RIG_NOT_STARTED", "Real client session is not available; start the rig first")
        return client

    def call(self, method: str, **params):
        """Passthrough to the client session (e.g. ``client.mouse``, ``client.key``)."""
        return self._require_client().call(method, **params)

    def command(self, cmd: str, expect=None, timeout: int = 30):
        """Run a server console command via the rig (`rig.command`)."""
        rig_command = getattr(self.rig, "command", None) if self.rig is not None else None
        if callable(rig_command):
            if expect is None and timeout == 30:
                return rig_command(cmd)
            return rig_command(cmd, expect, timeout)
        return self._require_client().call("console.command", command=str(cmd).lstrip("/"))

    def player_command(self, cmd: str, timeout: int = 30):
        """Run a command as the player (chat command) via the rig/client."""
        rig_player_command = getattr(self.rig, "player_command", None) if self.rig is not None else None
        # A bare session passed as `rig` has no player_command; only delegate to a real rig.
        if callable(rig_player_command) and rig_player_command is not getattr(self.rig, "call", None):
            try:
                return rig_player_command(str(cmd).lstrip("/"), timeout=timeout)
            except TypeError:
                return rig_player_command(str(cmd).lstrip("/"))
        return self.call("player.command", command=str(cmd).lstrip("/"))

    def chat(self, text: str):
        """Send a chat message. Bridges without `player.chat` raise CLIENT_CHAT_UNSUPPORTED."""
        try:
            return self.call("player.chat", text=text)
        except LabError as exc:
            if exc.code in _UNSUPPORTED_CODES or "unsupported" in str(exc).lower():
                raise LabError(
                    "CLIENT_CHAT_UNSUPPORTED",
                    "This client bridge does not support player.chat; "
                    "use player_command()/command() (e.g. 'say ...') instead",
                    {"text": text, "bridge_code": exc.code},
                ) from exc
            raise

    def look(self, yaw: float = 0, pitch: float = 0):
        return self.call("player.look", yaw=yaw, pitch=pitch)

    def teleport(self, x, y, z, yaw=None, pitch=None):
        """Teleport the player. Uses `player.teleport` when the bridge supports it,
        otherwise falls back to a player ``tp`` command (plus `player.look` when a
        yaw/pitch is given)."""
        params = {"x": x, "y": y, "z": z}
        if yaw is not None:
            params["yaw"] = yaw
        if pitch is not None:
            params["pitch"] = pitch
        try:
            return self.call("player.teleport", **params)
        except LabError as exc:
            if exc.code not in _UNSUPPORTED_CODES and "unsupported" not in str(exc).lower():
                raise
        result = self.player_command(f"tp @s {_format_coord(x)} {_format_coord(y)} {_format_coord(z)}")
        if yaw is not None or pitch is not None:
            self.look(0 if yaw is None else yaw, 0 if pitch is None else pitch)
        return result

    def move(self, direction: str, ticks: int = 20):
        return self.call("player.move", direction=direction, ticks=ticks)

    def inventory(self):
        return self.call("inventory.snapshot")

    def click(self, slot: int, button: int = 0, action: str = "PICKUP"):
        return self.call("inventory.click", slot=slot, button=button, action=action)

    def close_inventory(self):
        return self.call("inventory.close")

    def messages(self):
        return self.call("player.messages")

    def screen(self):
        return self.call("client.screen")

    def state(self):
        return self.call("client.state")

    def _emit_live(self, info, path):
        if self.bus is None:
            return
        try:
            import time as _time
            payload = {"path": str(path), "name": Path(path).name, "ts": _time.time()}
            if isinstance(info, dict):
                payload.update({k: info.get(k) for k in ("bytes", "width", "height", "renderedFrames") if info.get(k) is not None})
            self.bus.emit("live.frame", payload)
        except Exception:
            pass

    def screenshot(self, path):
        """Capture a screenshot to `path`. Uses `rig.capture` when a rig is
        present; otherwise asks the session for `client.screenshot` and copies
        the reported file to `path`. Also emits a `live.frame` Studio event."""
        destination = Path(path)
        rig_capture = getattr(self.rig, "capture", None) if self.rig is not None else None
        if callable(rig_capture):
            info = rig_capture(destination)
            self._emit_live(info, destination)
            return info
        destination.parent.mkdir(parents=True, exist_ok=True)
        shot = self._require_client().call("client.screenshot", filename=destination.name)
        source = Path(shot["path"]) if isinstance(shot, dict) else Path(str(shot))
        if not source.is_file():
            raise LabError("SCREENSHOT_MISSING", f"Client reported a screenshot that does not exist: {source}")
        shutil.copy2(source, destination)
        info = dict(shot) if isinstance(shot, dict) else {}
        info.update(path=str(destination), source=str(source))
        self._emit_live(info, destination)
        return info

    def wait_for_frames(self, count: int = 3, timeout: int = 60):
        rig_wait = getattr(self.rig, "wait_for_frames", None) if self.rig is not None else None
        if callable(rig_wait):
            return rig_wait(count, timeout=timeout)
        client = self._require_client()
        state = client.call("client.state")
        target = int(state.get("renderedFrames", 0)) + count
        if count == 0:
            return state
        return client.wait_for(
            "client.state",
            lambda s: s.get("overlay", "") == "" and int(s.get("renderedFrames", 0)) >= target,
            timeout=timeout,
        )

    def wait_for(self, method: str, predicate, timeout: int = 30, interval: float = 0.1, **params):
        rig_wait = getattr(self.rig, "wait_for", None) if self.rig is not None else None
        if callable(rig_wait) and self.rig is not self.client:
            if interval == 0.1:
                return rig_wait(method, predicate, timeout=timeout, **params)
            return rig_wait(method, predicate, timeout=timeout, interval=interval, **params)
        if interval == 0.1:
            return self._require_client().wait_for(method, predicate, timeout=timeout, **params)
        return self._require_client().wait_for(method, predicate, timeout=timeout, interval=interval, **params)

    def close(self):
        if self._closed:
            return
        self._closed = True
        rig_close = getattr(self.rig, "close", None) if self.rig is not None else None
        if callable(rig_close):
            rig_close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class EnsWright:
    """High-level Playwright-style entry points for Minecraft testing, previewing, and auditing."""

    @staticmethod
    def explore(paths, output=None, **options) -> dict:
        """Let bots search a server folder, plugin, mod, data pack or script; see `explorer.run.run` for the options."""
        from .explorer.run import run
        return run(paths, output, **options)

    @staticmethod
    @contextmanager
    def mock(plugins=(), *, runtime_jar=None, root=".enswright", java=None):
        rjar = Path(runtime_jar).resolve() if runtime_jar else default_dist_jar("EnsWright-MockRuntime.jar")
        if not rjar.is_file():
            raise FileNotFoundError(f"MockRuntime JAR not found: {rjar}")
        lab = Lab(root, java or default_java())
        bus = StudioBus(root)
        try:
            with lab.mock(rjar, plugins) as session:
                bus.emit("session.mock.started", {"session": session.id, "plugins": [str(p) for p in plugins]}, run_id=session.id)
                yield MockContext(lab, session, bus)
        finally:
            lab.close()

    @staticmethod
    @contextmanager
    def client(
        plugins=(),
        *,
        family: str = "paper",
        version: str = "1.21.4",
        accept_eula: bool = False,
        fast: bool = True,
        cache=None,
        root=".enswright",
        run_dir=None,
        memory: str = "2G",
        width: int = 1280,
        height: int = 720,
        username: str = "EnsWrightTest",
        bridge_jar=None,
        fabric_api=None,
        assets="visual",
        mods=(),
        java=None,
        ready_timeout: int = 240,
        launch_timeout: int = 180,
        connect_timeout: int = 120,
        server_options=None,
    ):
        """Run a real server + real Fabric client and yield a `RealClientContext`.

        `root` is the StudioBus root (telemetry); `run_dir` is the rig working
        directory (the rig generates a timestamped one under ``.enswright/``
        when omitted). The rig is always closed on exit, even when the body raises.
        """
        # Resolve the class at call time so tests can patch either
        # `enswright.api.RealClientRig` or `enswright.shot.RealClientRig`.
        from . import shot as _shot

        rig_cls = RealClientRig if RealClientRig is not _ORIGINAL_REAL_CLIENT_RIG else _shot.RealClientRig
        bus = StudioBus(root)
        rig = rig_cls(
            plugins, mods=mods, family=family, version=version, cache=cache, run_dir=run_dir,
            accept_eula=accept_eula, fast=fast, memory=memory, width=width, height=height,
            username=username, java=java, bridge_jar=bridge_jar, fabric_api=fabric_api,
            assets=assets, ready_timeout=ready_timeout, launch_timeout=launch_timeout,
            connect_timeout=connect_timeout, server_options=server_options,
        )
        try:
            rig.prepare()
            bus.emit(
                "session.client.prepared",
                {"family": family, "version": str(version), "plugins": [str(p) for p in plugins],
                 "run_dir": str(run_dir) if run_dir else None},
            )
            rig.start()
            bus.emit(
                "session.client.started",
                {"family": family, "version": str(version), "username": username,
                 "width": width, "height": height},
            )
            yield RealClientContext(rig, bus=bus)
        finally:
            rig.close()

    @staticmethod
    @contextmanager
    def server(
        family: str = "paper",
        version: str = "1.21.4",
        plugins=(),
        *,
        accept_eula: bool = False,
        fast: bool = True,
        cache=None,
        root=".enswright",
        memory: str = "2G",
        bridge_jar=None,
    ):
        from . import jdks
        from .runtimes import prepare, start, canonical_family, java_policy
        cache_dir = default_cache(cache)
        family = canonical_family(family)
        needed = java_policy(family, version)
        runtimes_map = jdks.runtimes(cache_dir)
        java = runtimes_map.get(str(needed)) or default_java(cache_dir, needed)
        lab = Lab(root, java)
        run_dir = lab._directory() / "server"
        bjar = Path(bridge_jar).resolve() if bridge_jar else default_dist_jar("EnsWright-PaperBridge.jar")
        prepared = prepare(family, version, cache_dir, run_dir, accept_eula=accept_eula, plugins=plugins, memory=memory, fast=fast)
        launched = start(
            lab,
            prepared["manifest"],
            bridge=bjar if bjar.is_file() else None,
            java=java,
            java_runtimes=runtimes_map,
            ready_timeout=180,
            fast=fast,
        )
        session = lab.sessions[launched["session"]] if launched.get("session") else None
        try:
            yield {"lab": lab, "session": session, "launched": launched, "prepared": prepared}
        finally:
            lab.close()

    @staticmethod
    def smoke(**kwargs):
        from .content_runtime import smoke
        return smoke(**kwargs)

    @staticmethod
    def matrix(**kwargs):
        from .content_runtime import matrix_smoke
        return matrix_smoke(**kwargs)

    @staticmethod
    def lint(path, *, version=None, family=None, cache=None):
        from .content import lint, version_facts
        c = default_cache(cache)
        facts = None
        if version and c.exists():
            try:
                facts = version_facts(version, c)
            except Exception:
                facts = None
        return lint(path, version=version, family=family, facts=facts)

    @staticmethod
    def preview3d(source, *, out=".enswright/preview3d", render_png: bool = True, studio_root=".enswright"):
        from .preview3d import render_preview
        return render_preview(source, out=out, render_png=render_png, studio_root=studio_root)

    @staticmethod
    def audit(artifact, **kwargs):
        from .audit import audit_artifact
        return audit_artifact(artifact, **kwargs)
