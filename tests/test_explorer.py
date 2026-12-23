import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import explorer_fixtures as fx
from enswright.explorer import Action, Finding, Hints, KnownEvents, explore
from enswright.explorer.actions import ActionGenerator, load_sequence
from enswright.explorer.detectors import Baseline, growth_verdict
from enswright.explorer.engine import Monitor, Settings
from enswright.explorer.observation import error_signature, split_errors, template
from enswright.explorer.simulation import SimulatedTarget


def run(plugin, seed=1, **options):
    hints = Hints()
    for place in plugin.places:
        hints.place(*place, "config")
    return explore(SimulatedTarget([plugin]), hints, seed=seed, max_steps=400, **options)


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("plugin", fx.FAULTY, ids=lambda p: p.__name__)
def test_faults_are_found_and_confirmed(plugin, seed):
    report = run(plugin, seed)
    hits = [f for f in report["findings"] if f["kind"] == fx.FAULTY[plugin] and f["tier"] == "bug"]
    assert hits and hits[0]["status"] == "confirmed"


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("plugin", fx.HARMLESS, ids=lambda p: p.__name__)
def test_harmless_events_are_not_called_bugs(plugin, seed):
    assert run(plugin, seed)["summary"]["bugs"] == 0


def test_harmless_and_faulty_together():
    report = explore(SimulatedTarget([fx.TimedInvasion, fx.BreedingMob, fx.Salary, fx.HonestShop]), seed=3, max_steps=600)
    bugs = [f for f in report["findings"] if f["tier"] == "bug"]
    assert {f["subject"] for f in bugs if f["kind"] == "growth"} == {"SLIME"}
    assert not [f for f in bugs if f["kind"] == "gain"]


def test_steps_are_minimal_and_replayable(tmp_path):
    report = run(fx.RelogDupe, output=tmp_path)
    finding = report["findings"][0]
    assert [s["kind"] for s in finding["steps"]] == ["command", "command", "relog"]
    steps = load_sequence(report["files"]["replays"][0])
    monitor = Monitor(SimulatedTarget([fx.RelogDupe]), Settings())
    monitor.calibrate()
    assert finding["id"] in [f.id for f in monitor.replay(steps)]
    for index in range(len(steps)):
        assert finding["id"] not in [f.id for f in monitor.replay(steps[:index] + steps[index + 1:])]


def test_same_seed_same_run():
    first, second = run(fx.ProfitLoop, 7), run(fx.ProfitLoop, 7)
    for report in (first, second):
        report["coverage"].pop("seconds"), report["coverage"].pop("search_seconds")
    assert first == second


def test_known_events_are_listed_not_hidden():
    known = KnownEvents([{"kind": "gain", "command": "/kit", "reason": "Lobby kit is free on purpose"}])
    report = run(fx.FreeKit, known=known)
    assert not report["findings"]
    assert report["known_events"][0]["known"] == "Lobby kit is free on purpose"


@pytest.mark.parametrize("entry", [{"kind": "gain"}, {"reason": "x"}, {"kind": "crash", "reason": "x"}, {"kind": "gain", "reason": "x", "typo": 1}])
def test_known_events_reject_vague_entries(entry):
    with pytest.raises(ValueError):
        KnownEvents([entry])


def test_known_event_cannot_swallow_a_crash_by_subject():
    crash = Finding("crash", "x", "t")
    assert KnownEvents([{"subject": ".*", "reason": "all"}]).match(crash) is None
    assert KnownEvents([{"id": crash.id, "reason": "seen"}]).match(crash) == "seen"


def test_growth_verdicts():
    base = Baseline()
    assert growth_verdict([(0, 80), (40, 80), (80, 0)], 0, base)[0] == "recovered"
    assert growth_verdict([(t, 60) for t in range(0, 400, 40)], 0, base)[0] == "residue"
    assert growth_verdict([(t, 30 + t) for t in range(0, 400, 40)], 0, base)[0] == "runaway"
    # A server that spawns this much on its own is not running away.
    assert growth_verdict([(t, 30 + t) for t in range(0, 400, 40)], 0, Baseline(growth_per_tick=1.0))[0] == "residue"


def test_stack_traces_become_one_problem_named_by_plugin_frame():
    lines = ["[12:00:01 INFO]: Alex joined", "[12:00:02 ERROR]: Could not pass event PlayerQuitEvent to Shop v1.2",
             "org.bukkit.event.EventException: null", "\tat org.bukkit.plugin.java.JavaPluginLoader$1.execute(JavaPluginLoader.java:310)",
             "Caused by: java.lang.NullPointerException: x", "\tat java.base/java.util.Objects.requireNonNull(Objects.java:1)",
             "\tat com.shop.Quit.onQuit(Quit.java:20)", "\t... 12 more", "[12:00:03 INFO]: ok"]
    problems = split_errors(lines)
    assert len(problems) == 1
    key, title, exception = error_signature(problems[0])
    assert key == "java.lang.NullPointerException@com.shop.Quit.onQuit" and exception and "NullPointerException" in title


def test_messages_are_compared_without_their_numbers():
    assert template("§aAlex has 1,250.50 coins", ["Alex"]) == template("Alex has 7 coins", ["Alex"])


def test_usage_text_teaches_argument_order():
    hints = Hints()
    hints.command("pay", "eco")
    assert hints.usage("Usage: /pay <player> <amount>") == [("pay", ("@player", "@number"))]
    assert hints.usage("Usage: /pay <player> <amount>") == [] and hints.usage("/unknown <x>") == []


def test_generator_never_uses_server_control_commands():
    hints = Hints()
    for name in ("stop", "minecraft:op", "reload", "shop"):
        hints.command(name, "x")
    assert list(hints.commands) == ["shop"]
    generator = ActionGenerator(hints, ["Alex"], seed=1)
    assert all(a.get("text").startswith("shop") for a in (generator.next() for _ in range(300)) if a.kind == "command")


def test_action_round_trip():
    action = Action.of("command", "Alex", text="pay Blair -5")
    assert Action.from_dict(json.loads(json.dumps(action.as_dict()))) == action
    assert action.nonsense and [a.get("text") for a in action.sane()] == ["pay Blair 1", "pay Blair"]
    with pytest.raises(ValueError):
        Action.of("explode", "Alex")


def test_html_report_escapes_server_text(tmp_path):
    class Nasty(fx.SimulatedPlugin):
        commands = {"x": ()}

        def command(self, server, player, name, args):
            raise ValueError("<script>alert(1)</script>")
    report = explore(SimulatedTarget([Nasty]), seed=1, max_steps=60, output=tmp_path)
    page = Path(report["files"]["html"]).read_text(encoding="utf-8")
    assert report["findings"] and "<script>" not in page and "&lt;script&gt;" in page
