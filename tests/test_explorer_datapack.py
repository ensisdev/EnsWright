"""Data packs explored in the command model. Faults and planned events side by side."""
import json
import pytest
from enswright.explorer import collect_hints, explore
from enswright.explorer.datapack import DatapackTarget, DatapackWorld


def pack(root, load, tick, **functions):
    base = root / "demo"
    (base / "data/demo/function").mkdir(parents=True)
    (base / "data/minecraft/tags/function").mkdir(parents=True)
    (base / "pack.mcmeta").write_text('{"pack":{"pack_format":61,"description":"x"}}')
    for name, text in {"load": load, "tick": tick, **functions}.items():
        (base / f"data/demo/function/{name}.mcfunction").write_text(text)
    for tag in ("load", "tick"):
        (base / f"data/minecraft/tags/function/{tag}.json").write_text(json.dumps({"values": [f"demo:{tag}"]}))
    return base


TRIGGER = "scoreboard objectives add {0} trigger\n"
ENABLE = "scoreboard players enable @a {0}\n"


def search(folder, seed, **options):
    return explore(DatapackTarget([folder]), collect_hints(datapacks=[folder]), seed=seed, max_steps=200, **options)


def bugs(report):
    return {(f["kind"], f["subject"]) for f in report["findings"] if f["tier"] == "bug" and f["status"] == "confirmed"}


@pytest.mark.parametrize("seed", range(3))
def test_finds_a_boss_that_keeps_splitting(tmp_path, seed):
    folder = pack(tmp_path, TRIGGER.format("boss"), ENABLE.format("boss") + "execute as @a[scores={boss=1..}] at @s run function demo:start\n"
                  "execute as @e[type=slime,tag=split] at @s if score #t t matches 0.. run summon slime ~1 ~ ~ {Tags:[\"small\"]}\n",
                  start="summon minecraft:slime ~ ~ ~ {Tags:[\"split\"]}\nscoreboard objectives add t dummy\nscoreboard players set #t t 1\nscoreboard players reset @s boss\n")
    report = search(folder, seed)
    assert ("growth", "SLIME") in bugs(report)
    assert any(f["steps_text"][-1].endswith("trigger boss") and len(f["steps"]) == 1 for f in report["findings"])


@pytest.mark.parametrize("seed", range(3))
def test_leaves_a_timed_wave_alone(tmp_path, seed):
    folder = pack(tmp_path, TRIGGER.format("wave") + "scoreboard objectives add clock dummy\n", ENABLE.format("wave") +
                  "execute as @a[scores={wave=1..}] if score #c clock matches 1.. run scoreboard players reset @s wave\n"
                  "execute as @a[scores={wave=1..}] run function demo:start\n"
                  "execute if score #c clock matches 1.. run scoreboard players remove #c clock 1\n"
                  "execute if score #c clock matches 100.. run summon zombie ~ ~ ~ {Tags:[wave]}\n",
                  start="scoreboard players set #c clock 200\nscoreboard players reset @s wave\nschedule function demo:stop 200t\n",
                  stop="kill @e[type=zombie,tag=wave]\n")
    report = search(folder, seed)
    assert report["findings"] == [] and any(o["kind"] == "growth" for o in report["observations"])


@pytest.mark.parametrize("seed", range(3))
def test_finds_a_shop_that_pays_for_negative_amounts(tmp_path, seed):
    folder = pack(tmp_path, TRIGGER.format("sell") + "scoreboard objectives add have dummy\n", ENABLE.format("sell") +
                  "execute as @a[scores={sell=..-1}] run function demo:pay\nscoreboard players reset @a[scores={sell=1..}] sell\n",
                  pay="give @s emerald 1\nscoreboard players reset @s sell\n")
    report = search(folder, seed)
    assert ("gain", "EMERALD") in bugs(report)


def test_reports_endless_recursion_and_unknown_functions(tmp_path):
    folder = pack(tmp_path, TRIGGER.format("go"), ENABLE.format("go") + "execute as @a[scores={go=1..}] run function demo:loop\n",
                  loop="scoreboard players reset @s go\nfunction demo:loop\nfunction demo:missing\n")
    report = search(folder, 1)
    assert {f["kind"] for f in report["findings"]} >= {"error"}
    assert any("without an end" in f["title"] or "without an end" in str(f["evidence"]) for f in report["findings"])


def test_command_model_basics(tmp_path):
    folder = pack(tmp_path, "scoreboard objectives add a dummy\nscoreboard players set x a 7\nscoreboard players operation y a = x a\nscoreboard players operation y a %= x a\n"
                  "give @a diamond 5\nexecute as Alex store result score got a run clear @s diamond 2\nexecute store result score seen a run execute if entity @a\n"
                  "summon pig 10 64 0 {Tags:[near]}\nexecute positioned 9 64 0 run tag @e[type=pig,distance=..2] add found\n"
                  "data modify storage demo:x y set value 1\nexecute if data storage demo:x y run give @a emerald\n", "")
    world = DatapackWorld([folder], ["Alex", "Blair"])
    assert world.scores["a"] == {"x": 7, "y": 0, "got": 2, "seen": 1}
    assert [p.items for p in world.players] == [{"DIAMOND": 3}, {"DIAMOND": 5}]
    assert world.entities[0].tags == {"near", "found"}
    assert set(world.gaps) == {"data", "execute if data"}


def test_gaps_are_named_in_the_report(tmp_path):
    folder = pack(tmp_path, "", "setblock 0 0 0 stone\n")
    assert "Not simulated: setblock" in search(folder, 1, max_seconds=5)["notes"]
