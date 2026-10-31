from enslab import Lab
from pathlib import Path

project = Path(__file__).resolve().parents[1]
lab = Lab(project / ".enslab")
with lab.mock(project / "dist/EnsLab-MockRuntime.jar", [project / "dist/EnsLab-Fixture.jar"]) as env:
    player = env.player("EnsisDev", create=True)
    player.command("labmenu")
    print(player.inventory())
    player.preview(env.directory / "menu.html")
    player.click(13)
    player.close_inventory()
    print(player.messages())
    print("Evidence:", env.directory)
