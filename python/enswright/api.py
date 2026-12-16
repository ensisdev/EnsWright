"""Playwright-style ergonomic Python SDK (`EnsWright`, `expect`) for Minecraft testing."""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
import re
from .fastboot import default_cache, default_dist_jar, default_java
from .lab import Lab
from .telemetry_bus import StudioBus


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


class EnsWright:
    """High-level Playwright-style entry points for Minecraft testing, previewing, and auditing."""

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
