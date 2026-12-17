"""Unit tests for Phase 2 real-client DSL — fake rig/session only, no network or game launch."""
from pathlib import Path

import pytest

from enswright import EnsWright, expect
from enswright.api import RealClientContext
from enswright.errors import LabError


def _png_bytes(tmp_path, name="tiny.png", color=(10, 20, 30), size=(8, 8)):
    Image = pytest.importorskip("PIL.Image")
    path = tmp_path / name
    Image.new("RGB", size, color).save(path)
    return path


class FakeSession:
    """Records calls; mimics the real client bridge (no player.chat / player.teleport)."""

    def __init__(self, *, chat_supported=False, teleport_supported=False, screenshot_source=None):
        self.calls = []
        self.chat_supported = chat_supported
        self.teleport_supported = teleport_supported
        self.screenshot_source = screenshot_source
        self.state_value = {"connected": True, "renderedFrames": 42, "overlay": "", "screen": "GameMenuScreen"}
        self.inventory_value = {"title": "Menu", "items": [{"slot": 13, "material": "DIAMOND_SWORD", "name": "Buy"}]}
        self.messages_value = ["hello", "world"]

    def call(self, method, **params):
        self.calls.append((method, params))
        if method == "player.chat" and not self.chat_supported:
            raise LabError("UNSUPPORTED", "Unknown operation: player.chat")
        if method == "player.teleport" and not self.teleport_supported:
            raise LabError("UNSUPPORTED", "Unknown operation: player.teleport")
        return self._respond(method, params)

    def _respond(self, method, params):
        if method == "client.state":
            return dict(self.state_value)
        if method == "inventory.snapshot":
            return dict(self.inventory_value)
        if method == "player.messages":
            return list(self.messages_value)
        if method == "client.screen":
            return {"title": "", "widgets": []}
        if method == "client.screenshot":
            return {"path": str(self.screenshot_source)}
        return {"ok": True, "method": method, **params}

    def wait_for(self, method, predicate, timeout=30, interval=0.1, **params):
        self.calls.append(("wait_for", {"method": method, "timeout": timeout, "interval": interval, **params}))
        value = self.call(method, **params)
        if predicate(value):
            return value
        raise LabError("WAIT_TIMEOUT", f"Condition not met: {method}", value)


class FakeRig:
    def __init__(self, session=None, **kwargs):
        self.client = session if session is not None else FakeSession()
        self.kwargs = kwargs
        self.commands = []
        self.player_commands = []
        self.captures = []
        self.wait_frames_calls = []
        self.prepared = False
        self.started = False
        self.closed = False

    def prepare(self):
        self.prepared = True
        return {}

    def start(self):
        self.started = True
        return self.client.state_value

    def command(self, command, expect=None, timeout=30):
        self.commands.append((command, expect, timeout))
        return "console-ok"

    def player_command(self, command, timeout=30):
        self.player_commands.append((command, timeout))
        return {"ok": True}

    def capture(self, destination, **kwargs):
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"\x89PNG\r\n\x1a\n-fake")
        self.captures.append(dest)
        return {"path": str(dest), "bytes": dest.stat().st_size}

    def wait_for_frames(self, count=3, timeout=60):
        self.wait_frames_calls.append((count, timeout))
        return dict(self.client.state_value)

    def wait_for(self, method, predicate, timeout=30, interval=0.1, **params):
        return self.client.wait_for(method, predicate, timeout=timeout, interval=interval, **params)

    def close(self):
        self.closed = True


def make_context(**session_kwargs):
    session = FakeSession(**session_kwargs)
    rig = FakeRig(session)
    return RealClientContext(rig), rig, session


# ---------------------------------------------------------------- routing

def test_command_and_player_command_route_to_rig():
    ctx, rig, _session = make_context()
    assert ctx.command("say hi") == "console-ok"
    ctx.command("time set day", expect="Set", timeout=5)
    ctx.player_command("/gamemode survival")
    assert rig.commands == [("say hi", None, 30), ("time set day", "Set", 5)]
    assert rig.player_commands == [("gamemode survival", 30)]


def test_client_methods_route_to_session():
    ctx, _rig, session = make_context()
    ctx.look(90, 10)
    ctx.move("forward", 40)
    assert ctx.state()["connected"] is True
    assert ctx.inventory()["title"] == "Menu"
    ctx.click(13)
    ctx.click(1, button=2, action="QUICK_MOVE")
    ctx.close_inventory()
    assert ctx.messages() == ["hello", "world"]
    assert ctx.screen()["widgets"] == []
    ctx.call("client.mouse", x=1, y=2)
    methods = [m for m, _ in session.calls]
    assert methods == [
        "player.look", "player.move", "client.state", "inventory.snapshot",
        "inventory.click", "inventory.click", "inventory.close",
        "player.messages", "client.screen", "client.mouse",
    ]
    assert session.calls[0][1] == {"yaw": 90, "pitch": 10}
    assert session.calls[1][1] == {"direction": "forward", "ticks": 40}
    assert session.calls[4][1] == {"slot": 13, "button": 0, "action": "PICKUP"}
    assert session.calls[5][1] == {"slot": 1, "button": 2, "action": "QUICK_MOVE"}


def test_chat_supported_passthrough():
    ctx, _rig, session = make_context(chat_supported=True)
    ctx.chat("hello all")
    assert ("player.chat", {"text": "hello all"}) in session.calls


def test_chat_unsupported_raises_client_chat_unsupported():
    ctx, _rig, _session = make_context()
    with pytest.raises(LabError) as excinfo:
        ctx.chat("hello all")
    assert excinfo.value.code == "CLIENT_CHAT_UNSUPPORTED"
    assert "player.chat" in str(excinfo.value)


def test_teleport_supported_uses_player_teleport():
    ctx, rig, session = make_context(teleport_supported=True)
    ctx.teleport(1, 64, -3, yaw=45, pitch=-10)
    assert ("player.teleport", {"x": 1, "y": 64, "z": -3, "yaw": 45, "pitch": -10}) in session.calls
    assert rig.player_commands == []


def test_teleport_falls_back_to_tp_command_and_look():
    ctx, rig, session = make_context()
    ctx.teleport(1.0, 64, -3, yaw=45, pitch=-10)
    assert rig.player_commands == [("tp @s 1 64 -3", 30)]
    assert ("player.look", {"yaw": 45, "pitch": -10}) in session.calls
    # Without yaw/pitch the fallback must not emit a look call.
    session.calls.clear()
    rig.player_commands.clear()
    ctx.teleport(0, 100, 0)
    assert rig.player_commands == [("tp @s 0 100 0", 30)]
    assert all(m != "player.look" for m, _ in session.calls)


def test_wait_for_and_wait_for_frames_delegate_to_rig():
    ctx, rig, _session = make_context()
    assert ctx.wait_for_frames(5)["renderedFrames"] == 42
    assert ctx.wait_for("client.state", lambda s: s["connected"], timeout=10)["connected"] is True
    assert rig.wait_frames_calls == [(5, 60)]


def test_screenshot_uses_rig_capture(tmp_path):
    ctx, rig, _session = make_context()
    dest = tmp_path / "sub" / "shot.png"
    info = ctx.screenshot(dest)
    assert rig.captures == [dest]
    assert info["path"] == str(dest)
    assert dest.is_file()


def test_screenshot_falls_back_to_session_copy(tmp_path):
    source = _png_bytes(tmp_path, "source.png")
    session = FakeSession(screenshot_source=source)
    ctx = RealClientContext(session)  # bare session, no rig.capture
    dest = tmp_path / "out" / "copied.png"
    info = ctx.screenshot(dest)
    assert ("client.screenshot", {"filename": "copied.png"}) in session.calls
    assert info["path"] == str(dest)
    assert dest.read_bytes() == source.read_bytes()


def test_close_and_context_manager():
    ctx, rig, _session = make_context()
    ctx.close()
    ctx.close()  # idempotent on the context side
    assert rig.closed is True
    ctx2, rig2, _s2 = make_context()
    with ctx2 as entered:
        assert entered is ctx2
    assert rig2.closed is True


def test_missing_client_raises_rig_not_started():
    rig = FakeRig()
    rig.client = None
    ctx = RealClientContext(rig)
    with pytest.raises(LabError) as excinfo:
        ctx.state()
    assert excinfo.value.code == "RIG_NOT_STARTED"


# ------------------------------------------------------- to_have_screenshot

def test_to_have_screenshot_passes_for_identical(tmp_path):
    baseline = _png_bytes(tmp_path, "baseline.png")
    actual = _png_bytes(tmp_path, "actual.png")
    expect(actual).to_have_screenshot(baseline)
    expect({"path": str(actual)}).to_have_screenshot(baseline)  # capture-info dict form


def test_to_have_screenshot_fails_with_ratio_message(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    baseline = _png_bytes(tmp_path, "baseline.png", color=(0, 0, 0))
    actual = tmp_path / "actual.png"
    img = Image.new("RGB", (8, 8), (0, 0, 0))
    for x in range(4):  # half the pixels changed >> 2% default allowance
        for y in range(8):
            img.putpixel((x, y), (255, 255, 255))
    img.save(actual)
    with pytest.raises(AssertionError) as excinfo:
        expect(actual).to_have_screenshot(baseline)
    assert "changed_ratio" in str(excinfo.value)


def test_to_have_screenshot_fails_on_dimension_mismatch_and_missing(tmp_path):
    baseline = _png_bytes(tmp_path, "baseline.png", size=(8, 8))
    actual = _png_bytes(tmp_path, "actual.png", size=(4, 4))
    with pytest.raises(AssertionError) as excinfo:
        expect(actual).to_have_screenshot(baseline)
    assert "dimensions" in str(excinfo.value)
    with pytest.raises(AssertionError):
        expect(tmp_path / "nope.png").to_have_screenshot(baseline)


# ------------------------------------------------------------ EnsWright.client

def test_enswright_client_lifecycle_and_params(tmp_path, monkeypatch):
    created = {}

    class RecordingRig(FakeRig):
        def __init__(self, plugins=(), **kwargs):
            super().__init__(**kwargs)
            self.plugins_arg = plugins
            created["rig"] = self
            created["kwargs"] = kwargs

    import enswright.api as api
    monkeypatch.setattr(api, "RealClientRig", RecordingRig)

    with EnsWright.client(
        ["plugin.jar"], family="fabric", version="1.21.4", accept_eula=True,
        cache=tmp_path / "cache", root=tmp_path / "studio", run_dir=tmp_path / "run",
        memory="4G", width=800, height=600, username="Tester",
        bridge_jar="bridge.jar", fabric_api="api.jar", assets="minimal",
    ) as ctx:
        assert isinstance(ctx, RealClientContext)
        assert ctx.rig is created["rig"]
        assert created["rig"].prepared and created["rig"].started
        assert not created["rig"].closed
        # ctx is functional against the fake rig
        assert ctx.state()["connected"] is True

    rig = created["rig"]
    assert rig.closed is True
    kwargs = created["kwargs"]
    assert rig.plugins_arg == ["plugin.jar"]
    assert kwargs["family"] == "fabric" and kwargs["version"] == "1.21.4"
    assert kwargs["accept_eula"] is True and kwargs["memory"] == "4G"
    assert kwargs["width"] == 800 and kwargs["height"] == 600
    assert kwargs["username"] == "Tester"
    assert kwargs["bridge_jar"] == "bridge.jar" and kwargs["fabric_api"] == "api.jar"
    assert kwargs["assets"] == "minimal" and kwargs["fast"] is True
    assert str(kwargs["run_dir"]) == str(tmp_path / "run")

    events = (tmp_path / "studio" / "studio" / "events.jsonl").read_text(encoding="utf-8")
    assert "session.client.prepared" in events
    assert "session.client.started" in events


def test_enswright_client_closes_on_body_exception(tmp_path, monkeypatch):
    created = {}

    class RecordingRig(FakeRig):
        def __init__(self, plugins=(), **kwargs):
            super().__init__(**kwargs)
            created["rig"] = self

    import enswright.api as api
    monkeypatch.setattr(api, "RealClientRig", RecordingRig)

    with pytest.raises(RuntimeError, match="boom"):
        with EnsWright.client(root=tmp_path / "studio"):
            raise RuntimeError("boom")
    assert created["rig"].closed is True
