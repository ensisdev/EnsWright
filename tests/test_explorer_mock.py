"""The explorer on real plugin JARs in the mock JVM. Needs `python scripts/build.py`."""
from pathlib import Path
import pytest
from enswright.explorer import collect_hints, explore
from enswright.explorer.actions import Action
from enswright.explorer.targets import MockTarget

DIST = Path(__file__).resolve().parents[1] / "dist"
FIXTURES = DIST / "explorer-fixtures"
pytestmark = pytest.mark.skipif(not (DIST / "EnsWright-MockRuntime.jar").is_file() or not FIXTURES.is_dir(), reason="explorer fixtures are not built")


def run(name, tmp_path, **settings):
    jar = FIXTURES / f"{name}.jar"
    options = {"seed": 1, "max_steps": 200, "max_seconds": 15, "verify_seconds": 30, "slow_seconds": 1, "entity_cap": 500, "replay_budget": 25, **settings}
    return explore(MockTarget([jar], root=tmp_path, spares=1), collect_hints(plugins=[jar]), **options)


@pytest.mark.parametrize("name,kinds", [("BrokenAltar", {"growth"}), ("RefundTrade", {"gain"}), ("OpenBank", {"gain", "balance"}),
                                        ("LeakyMenu", {"gain", "error"}), ("HeavyScan", {"lag"})])
def test_finds_and_replays_the_fault(name, kinds, tmp_path):
    report = run(name, tmp_path)
    hits = [f for f in report["findings"] if f["tier"] == "bug" and f["status"] == "confirmed"]
    assert {f["kind"] for f in hits} & kinds, report["findings"]
    assert min(len(f["steps"]) for f in hits) <= 4


@pytest.mark.parametrize("name", ["MobInvasion", "FairMarket"])
def test_leaves_planned_events_and_fair_trades_alone(name, tmp_path):
    assert run(name, tmp_path)["findings"] == []


def test_a_held_item_survives_closing_the_menu(tmp_path):
    target = MockTarget([FIXTURES / "LeakyMenu.jar"], root=tmp_path, spares=1)
    try:
        target.fresh()
        for action in (Action.of("command", "Alex", text="profile"), Action.of("click", "Alex", slot=6)):
            result = target.perform(action)
        assert result["taken"]
        target.perform(Action.of("close", "Alex"))
        assert target.observe().players["Alex"].items == {"NETHERITE_INGOT": 1}
        assert target.perform(Action.of("drop", "Alex", all=True))["ok"]
        seen = target.observe()
        assert seen.players["Alex"].items == {} and seen.entities.get("ITEM") == 1 and not target.errors and len(target.notes) == 1
        assert target.discover()["commands"]
    finally:
        target.close()
