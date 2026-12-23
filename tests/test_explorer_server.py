"""The server backend over the real network protocol, against a fixture that contains no Minecraft code."""
from pathlib import Path
import shutil
import sys
import pytest
from enswright.errors import LabError
from enswright.explorer import Hints, explore
from enswright.explorer.actions import Action
from enswright.explorer.launch import RunningServer, ServerLauncher
from enswright.explorer.targets import ServerTarget
from enswright.lab import Lab, unused_port

ROOT = Path(__file__).resolve().parents[1]
BOTS, FIXTURE = ROOT / "bot-runtime", ROOT / "tests/fixtures/protocol_server.mjs"
needs_bots = pytest.mark.skipif(not shutil.which("node") or not (BOTS / "node_modules/mineflayer").is_dir(), reason="run npm ci in bot-runtime first")


def target(tmp_path, count=[0]):
    lab = Lab(tmp_path / "lab")

    def launch():
        count[0] += 1
        folder, port = tmp_path / f"run-{count[0]}", unused_port()
        folder.mkdir()
        return RunningServer(["node", str(FIXTURE), str(port), str(BOTS)], folder, port, timeout=20)
    return ServerTarget(launch, lambda: lab.bots(BOTS / "index.mjs"), version="1.16.5")


def search(tmp_path, *commands, **options):
    hints = Hints()
    for command in commands:
        hints.command(command, "test", ("start", "status"))
    chosen = target(tmp_path)
    chosen.discover = lambda: {}
    chosen_options = {"seed": 1, "max_steps": 14, "max_seconds": 15, "episode_steps": 14, "verify_seconds": 25, "settle_ticks": 120,
                      "confirmations": 1, "replay_budget": 3, **options}
    return explore(chosen, hints, **chosen_options)


@needs_bots
def test_bots_see_commands_errors_entities_and_a_dead_server(tmp_path):
    play = target(tmp_path)
    try:
        assert play.fresh().alive
        assert {c["name"] for c in play.discover()["commands"]} == {"swarm", "party", "ledger", "halt"}
        play.perform(Action.of("command", "Alex", text="ledger"))
        seen = play.observe()
        assert len(seen.errors) == 1 and "demo.ledger.Book" in seen.errors[0] and seen.messages["Alex"] == ["Saved"]
        play.perform(Action.of("teleport", "Blair", x=5, y=64, z=5))
        assert play.observe().players["Blair"].position[0] == 5
        play.perform(Action.of("command", "Alex", text="party"))
        assert play.observe().entities == {"BAT": 60}
        assert play.idle(40).entities == {}
        assert play.perform(Action.of("relog", "Blair"))["ok"]
        play.perform(Action.of("command", "Alex", text="halt"))
        dead = play.observe()
        assert not dead.alive and "out of storage" in dead.detail
        assert any("No bridge" in n for n in play.notes)
    finally:
        play.close()


@needs_bots
def test_search_over_the_protocol_finds_a_runaway(tmp_path):
    report = search(tmp_path, "swarm")
    assert [(f["kind"], f["subject"]) for f in report["findings"] if f["tier"] == "bug" and f["status"] == "confirmed"] == [("growth", "BAT")]


@needs_bots
def test_search_over_the_protocol_leaves_a_party_alone(tmp_path):
    report = search(tmp_path, "party")
    assert report["findings"] == [] and any(o["kind"] == "growth" for o in report["observations"])


def folder(tmp_path):
    root = tmp_path / "server"
    root.mkdir()
    (root / "paper-1.21.4.jar").write_bytes(b"PK\x05\x06" + bytes(18))
    (root / "server.properties").write_text("server-port=25565\n")
    (root / "world").mkdir()
    (root / "world/level.dat").write_text("pristine")
    return root


def test_a_server_needs_the_eula_to_be_accepted(tmp_path):
    with pytest.raises(LabError) as error:
        ServerLauncher(folder(tmp_path))
    assert error.value.code == "EULA_REQUIRED"


def test_every_start_gets_an_untouched_copy_and_a_loopback_port(tmp_path):
    root = folder(tmp_path)
    script = "import sys,pathlib; w=pathlib.Path('world/level.dat'); print('seen', w.read_text()); w.write_text('broken'); print('Done (1s)!', flush=True); sys.stdin.readline()"
    launcher = ServerLauncher(root, argv=[sys.executable, "-c", script])
    for _ in range(2):
        server = launcher()
        assert "seen pristine" in server.boot_log
        assert f"server-port={server.port}" in (server.folder / "server.properties").read_text()
        server.close()
        assert not server.alive
    assert (root / "world/level.dat").read_text() == "pristine" and not (root / "eula.txt").exists()
    launcher.discard()


def test_a_server_that_dies_while_starting_shows_its_log(tmp_path):
    with pytest.raises(LabError) as error:
        ServerLauncher(folder(tmp_path), argv=[sys.executable, "-c", "print('bad config'); raise SystemExit(1)"])()
    assert error.value.code == "SERVER_START_FAILED" and "bad config" in error.value.details["log"]


def test_the_bridge_is_refused_with_a_reason(tmp_path):
    launcher = ServerLauncher(folder(tmp_path), accept_eula=True, bridge_jar=tmp_path / "missing.jar")
    assert launcher.bridge_jar is None and "not found" in launcher.notes[0]
    assert launcher.command[-3:] == ["-jar", "paper-1.21.4.jar", "nogui"]


BRIDGE = """
import http.server, json, os, sys, threading
class Rpc(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        ask = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        good = self.headers['Authorization'] == 'Bearer ' + os.environ['ENSWRIGHT_TOKEN']
        body = json.dumps({'id': ask['id'], 'ok': good, 'result': {'said': ask['method']}}).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
if sys.argv[1] == 'yes':
    threading.Thread(target=http.server.HTTPServer(('127.0.0.1', int(os.environ['ENSWRIGHT_PORT'])), Rpc).serve_forever, daemon=True).start()
print('Done (1s)!', flush=True); sys.stdin.readline()
"""


@pytest.mark.parametrize("answers", ["yes", "no"])
def test_the_bridge_is_used_when_it_answers_and_given_up_when_it_does_not(tmp_path, answers, monkeypatch):
    monkeypatch.setattr("enswright.explorer.launch.BRIDGE_SECONDS", 2 if answers == "no" else 15)
    jar = tmp_path / "bridge.jar"
    jar.write_bytes(b"x")
    launcher = ServerLauncher(folder(tmp_path), argv=[sys.executable, "-c", BRIDGE, answers], bridge_jar=jar)
    server = launcher()
    try:
        assert (server.folder / "plugins/000-EnsWright-PaperBridge.jar").is_file()
        if answers == "yes":
            assert server.bridge.call("explore.observe") == {"said": "explore.observe"} and not launcher.notes
        else:
            assert server.bridge is None and "did not answer" in launcher.notes[0] and launcher.bridge_jar is None
    finally:
        server.close()
