from enswright import Lab
from pathlib import Path

project = Path(__file__).resolve().parents[1]
lab = Lab(project / ".enswright")
with lab.mock(project / "dist/EnsWright-MockRuntime.jar", [project / "dist/EnsWright-Fixture.jar"]) as env:
    player = env.player("EnsisDev", create=True)
    player.command("labmenu")
    print(player.inventory())
    player.preview(env.directory / "menu.html")
    player.click(13)
    player.close_inventory()
    print(player.messages())
    print("Evidence:", env.directory)
