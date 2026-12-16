"""EnsWright Demo: Playwright-tarzi Minecraft plugin testi (`enswright run examples/demo_enswright.py`)."""
from pathlib import Path
from enswright import EnsWright, expect

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "dist" / "EnsWright-Reference.jar"

with EnsWright.mock([PLUGIN], root=ROOT / ".enswright") as mc:
    alex = mc.player("Alex")

    # 1. Menu acilisi ve envanter dogrulamasi
    alex.command("rtref menu")
    inv = alex.inventory()
    expect(inv).to_have_title("EnsWright Reference")
    expect(inv).to_have_slot(13, material="DIAMOND_SWORD")

    # 2. Satin alma tiklamasi ve bakiye dususu
    alex.click(13)
    expect(alex.messages()).to_contain("balance:90")
    alex.close_inventory()
    expect(alex.messages()).to_contain("menu-closed")

    # 3. Yetki guvenlik kontrolu (Alex admin degil)
    alex.command("rtref restricted")
    expect(alex.messages()).to_contain("denied")

    # 4. Gecikmeli gorev (scheduler) ilerletme
    alex.command("rtref task")
    mc.tick(5)
    expect(alex.messages()).to_contain("task-complete")

print("EnsWright Demo: 4/4 senaryo basariyla gecti!")
