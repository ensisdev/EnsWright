"""Choosing a backend, the command line, MCP, the Python entry and replays."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import pytest
from enswright import EnsWright, expect
from enswright.errors import LabError
from enswright.explorer.run import choose_backend, classify, run
from test_explorer_datapack import ENABLE, TRIGGER, pack

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def shop(tmp_path):
    return pack(tmp_path, TRIGGER.format("sell"), ENABLE.format("sell") + "execute as @a[scores={sell=..-1}] run function demo:pay\n"
                "scoreboard players reset @a[scores={sell=1..}] sell\n", pay="give @s emerald 1\nscoreboard players reset @s sell\n")


def jar(path, name):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(name, "name: X\nmain: x.X\nversion: 1\n" if name.endswith("yml") else "{}")
    return path


def test_content_is_sorted_by_what_it_contains(tmp_path, shop):
    (tmp_path / "s").mkdir()
    (tmp_path / "a.sk").write_text("on join:\n")
    found = classify([jar(tmp_path / "p.jar", "plugin.yml"), jar(tmp_path / "m.jar", "fabric.mod.json"), shop, tmp_path / "a.sk", tmp_path / "s"])
    assert [found["plugins"][0].name, found["mods"][0].name, found["datapacks"][0], found["scripts"][0].name, found["folder"].name] == ["p.jar", "m.jar", shop, "a.sk", "s"]
    with pytest.raises(LabError, match="Neither"):
        classify([jar(tmp_path / "x.jar", "readme.json")])


def test_backend_choice_never_starts_a_server_without_the_eula():
    empty = {"folder": None, "plugins": [], "mods": [], "datapacks": [], "scripts": []}
    assert choose_backend({**empty, "plugins": [1]}, "auto", False) == "mock"
    assert choose_backend({**empty, "datapacks": [1]}, "auto", False) == "datapack"
    assert choose_backend({**empty, "plugins": [1]}, "auto", True) == "server"
    assert choose_backend({**empty, "folder": 1}, "auto", False) == "server"


@pytest.mark.parametrize("name", ["fabric.mod.json", "plugin.yml"])
def test_a_real_server_needs_the_eula(tmp_path, name):
    with pytest.raises(LabError) as error:
        run(jar(tmp_path / "c.jar", name), tmp_path / "out", backend="server")
    assert error.value.code == "EULA_REQUIRED"


def test_command_line_reports_and_replays(tmp_path, shop):
    def cli(*extra):
        return subprocess.run([sys.executable, "-m", "enswright.cli", "explore", str(shop), *extra], capture_output=True, text=True, encoding="utf-8",
                              cwd=ROOT, timeout=100)
    out = tmp_path / "out"
    first = cli("--steps", "200", "--output", str(out))
    assert first.returncode == 1, first.stderr
    assert "EMERALD from nothing" in first.stdout and "Not simulated" not in first.stdout
    report = json.loads((out / "explore-report.json").read_text(encoding="utf-8"))
    replay = next((out / "replays").glob("gain-*.json"))
    assert report["findings"] and (out / "explore-report.html").is_file()
    again = cli("--replay", str(replay), "--output", str(tmp_path / "again"))
    assert again.returncode == 1 and again.stdout.startswith("Happened again")
    (shop / "data/demo/function/pay.mcfunction").write_text("scoreboard players reset @s sell\n")
    fixed = cli("--replay", str(replay), "--output", str(tmp_path / "fixed"))
    assert fixed.returncode == 0 and fixed.stdout.startswith("Did not happen")


def test_known_events_and_python_entry(tmp_path, shop):
    known = tmp_path / "known.json"
    known.write_text(json.dumps([{"kind": "gain", "subject": "EMERALD", "command": "trigger sell", "reason": "daily gift"}]))
    report = EnsWright.explore(shop, tmp_path / "a", settings={"max_steps": 200})
    with pytest.raises(AssertionError, match="trigger sell"):
        expect(report).to_have_no_confirmed_bugs()
    report = EnsWright.explore(shop, tmp_path / "b", settings={"max_steps": 200}, known=known)
    expect(report).to_have_no_confirmed_bugs()
    assert report["known_events"][0]["known"] == "daily gift"
    with pytest.raises(LabError, match="empty output"):
        EnsWright.explore(shop, tmp_path / "b")


def test_mcp_offers_the_explorer(tmp_path, shop):
    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "enswright_explore_server", "arguments": {
        "paths": [str(shop)], "output": str(tmp_path / "mcp"), "settings": {"max_steps": 200}}}}
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}, request]
    done = subprocess.run([sys.executable, "-m", "enswright.cli", "mcp"], input="".join(json.dumps(line) + "\n" for line in lines), capture_output=True, text=True, encoding="utf-8",
                          cwd=tmp_path, timeout=100)
    answers = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    assert "EMERALD" in json.dumps(next(a for a in answers if a.get("id") == 2)["result"])


BOTS = ROOT / "bot-runtime"


@pytest.mark.skipif(not shutil.which("node") or not (BOTS / "node_modules/mineflayer").is_dir(), reason="run npm ci in bot-runtime first")
def test_a_server_folder_is_copied_started_and_explored(tmp_path, monkeypatch):
    """The whole path over the real protocol, with a fixture server instead of Minecraft."""
    monkeypatch.setattr("enswright.explorer.launch.BRIDGE_SECONDS", 2)
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "server.properties").write_text("server-port=25565\n")
    (folder / "bukkit.yml").write_text("settings:\n")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    report = run(folder, tmp_path / "out", version="1.16.5", start=["node", str(ROOT / "tests/fixtures/protocol_server.mjs"), "{port}", str(BOTS)],
                 settings={"max_steps": 30, "max_seconds": 25, "verify_seconds": 25, "confirmations": 1, "replay_budget": 3, "settle_ticks": 100})
    crashes = [f for f in report["findings"] if f["kind"] == "crash"]
    assert len(crashes) == 1 and crashes[0]["steps_text"][-1].endswith("/halt"), report["findings"]
    assert report["coverage"]["commands_known"] == 4
    assert any(n.startswith("The bridge is not used") for n in report["notes"])
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
