import io
import json
from pathlib import Path
import zipfile
import pytest
from enswright.errors import LabError
from enswright.explorer.hints import collect_hints
from enswright.explorer.workspace import external_services, fingerprint, inspect_server, prepare_workspace, read_settings


def jar(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "Sunucu şöyle"
    jar(root / "paper-1.21.4-232.jar", {"META-INF/MANIFEST.MF": "Main-Class: io.papermc.paperclip.Main\n",
                                        "version.json": json.dumps({"id": "1.21.4", "java_version": 21})})
    jar(root / "plugins/Shop.jar", {"plugin.yml": "name: Shop\nversion: '1.2'\nmain: com.shop.Shop\ncommands:\n  shop:\n    usage: /<command> [buy|sell] <amount>\n  bank:\n"})
    (root / "plugins/Shop").mkdir()
    (root / "plugins/Shop/config.yml").write_text("arena:\n  world: world\n  x: 120\n  y: 70\n  z: -45\nreward-item: DIAMOND\ncooldown-seconds: 30\nspawn: 'world,10,64,-10'\n", encoding="utf-8")
    (root / "world/region").mkdir(parents=True)
    (root / "world/level.dat").write_bytes(b"level")
    (root / "world/session.lock").write_bytes(b"x")
    (root / "logs").mkdir()
    (root / "logs/latest.log").write_text("old")
    (root / "server.properties").write_text("#Minecraft\nserver-port=25565\nonline-mode=true\nserver-ip=\nmotd=Hello\nwhite-list=true\nenable-rcon=true\n")
    (root / "config").mkdir()
    (root / "config/paper-global.yml").write_text("proxies:\n  bungee-cord:\n    online-mode: true\n  velocity:\n    enabled: true # proxy\n    secret: abc\n")
    (root / "spigot.yml").write_text("settings:\n  bungeecord: true\n")
    return root


def settings(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return external_services(read_settings(path), name)


def test_inspect_recognises_the_folder(server):
    info = inspect_server(server)
    assert (info["family"], info["version"], info["launcher"]) == ("paper", "1.21.4", "paper-1.21.4-232.jar")
    assert info["plugins"] == [{"file": "plugins/Shop.jar", "kind": "plugin", "name": "Shop", "version": "1.2"}]
    assert info["worlds"] == ["world"] and not info["external_services"]


def test_copy_is_isolated_and_original_untouched(server, tmp_path):
    before = fingerprint(server)
    report = prepare_workspace(server, tmp_path / "copy")
    copy = tmp_path / "copy"
    assert report["source_unchanged"] and fingerprint(server) == before
    text = (copy / "server.properties").read_text()
    assert "server-ip=127.0.0.1" in text and "online-mode=false" in text and "enable-rcon=false" in text and "motd=Hello" in text
    assert text.count("server-port=") == 1
    assert "enabled: false" in (copy / "config/paper-global.yml").read_text() and "secret: abc" in (copy / "config/paper-global.yml").read_text()
    assert "bungeecord: false" in (copy / "spigot.yml").read_text()
    assert not (copy / "logs").exists() and not (copy / "world/session.lock").exists()
    (copy / "world/level.dat").write_bytes(b"changed")
    assert (server / "world/level.dat").read_bytes() == b"level"


def test_links_are_copied_not_kept(server, tmp_path):
    outside = tmp_path / "shared"
    outside.mkdir()
    (outside / "data.yml").write_text("a: 1")
    try:
        (server / "plugins/Linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("links need extra rights here")
    prepare_workspace(server, tmp_path / "copy")
    copied = tmp_path / "copy/plugins/Linked"
    assert not copied.is_symlink() and (copied / "data.yml").read_text() == "a: 1"


def test_refuses_external_database_until_allowed(server, tmp_path):
    (server / "plugins/Shop/database.yml").write_text("storage:\n  type: mysql\n  host: localhost\n  username: root\n  password: x\n  database: eco\n")
    with pytest.raises(LabError) as error:
        prepare_workspace(server, tmp_path / "copy")
    assert error.value.code == "EXTERNAL_SERVICES" and not (tmp_path / "copy").exists()
    assert "password" not in json.dumps(error.value.as_dict())
    assert prepare_workspace(server, tmp_path / "copy2", allow_external=True)["external_allowed"]
    report = prepare_workspace(server, tmp_path / "copy3", exclude_plugins=["shop"])
    assert report["excluded_plugins"] == ["Shop"] and not (tmp_path / "copy3/plugins/Shop.jar").exists()


@pytest.mark.parametrize("name,text", [
    ("a.yml", "storage-method: mariadb\ndata:\n  address: 10.0.0.4:3306\n"),
    ("b.yml", "url: jdbc:mysql://db.example.net:3306/eco\n"),
    ("c.properties", "db.url=jdbc\\:postgresql\\://127.0.0.1/eco\n"),
    ("d.json", '{"redis": {"host": "127.0.0.1", "port": 6379}}'),
    ("e.toml", '[database]\ntype = "MongoDB"\nuri = "mongodb://localhost"\n'),
    ("f.conf", 'connection {\n  type = "MYSQL"\n  host = "x"\n}\n'),
    ("g.yml", "mysql:\n  enabled: true\n  host: localhost\n"),
    ("h.yml", "BotToken: 'x'\nwebhook: https://discord.com/api/webhooks/123456/abc\n"),
])
def test_finds_active_external_services(tmp_path, name, text):
    assert settings(tmp_path, name, text)


@pytest.mark.parametrize("name,text", [
    ("luckperms.yml", "storage-method: h2\ndata:\n  address: localhost\n  database: minecraft\n  username: root\n  password: ''\nmessaging-service: auto\n"),
    ("a.yml", "mysql:\n  enabled: false\n  host: localhost\n  username: root\n  database: x\n"),
    ("b.yml", "use-mysql: false\nmysql:\n  host: localhost\n  database: x\n  user: y\n"),
    ("c.yml", "# url: jdbc:mysql://localhost/x\nstorage: sqlite\n"),
    ("d.yml", "url: jdbc:sqlite:data.db\n"),
    ("e.yml", "messages:\n  storage: 'Your storage is full'\n  type: 'chest'\n"),
])
def test_ignores_local_or_disabled_storage(tmp_path, name, text):
    assert settings(tmp_path, name, text) == []


def test_unrelated_disabled_switch_does_not_hide_a_database(tmp_path):
    assert settings(tmp_path, "x.yml", "enabled: false\nstorage:\n  type: mysql\n  host: db\n")


def test_refuses_world_outside_folder(server, tmp_path):
    (server / "bukkit.yml").write_text("settings:\n  world-container: ../worlds\n")
    with pytest.raises(LabError) as error:
        prepare_workspace(server, tmp_path / "copy")
    assert error.value.code == "WORLD_OUTSIDE_FOLDER"


def test_refuses_overlap_and_nonempty_destination(server, tmp_path):
    for target in (server, server / "copy", server.parent):
        with pytest.raises(LabError):
            prepare_workspace(server, target)
    (tmp_path / "full").mkdir()
    (tmp_path / "full/keep.txt").write_text("mine")
    with pytest.raises(LabError):
        prepare_workspace(server, tmp_path / "full")
    assert (tmp_path / "full/keep.txt").read_text() == "mine"


def test_plain_folder_is_not_a_server(tmp_path):
    (tmp_path / "x").mkdir()
    with pytest.raises(LabError):
        inspect_server(tmp_path / "x")


def test_hints_from_settings_and_descriptor(server):
    hints = collect_hints(server)
    assert {"shop", "bank"} <= set(hints.commands)
    assert ("=buy|sell", "@number") in hints.commands["shop"]["shapes"]
    assert {(p["x"], p["y"], p["z"]) for p in hints.places} == {(120.0, 70.0, -45.0), (10.0, 64.0, -10.0)}
    assert "DIAMOND" in hints.materials and 600 in hints.ticks


def test_hints_from_datapack_skript_and_mod(tmp_path):
    pack = tmp_path / "pack"
    (pack / "data/boss/function").mkdir(parents=True)
    (pack / "pack.mcmeta").write_text("{}")
    (pack / "data/boss/function/start.mcfunction").write_text("scoreboard objectives add menu trigger\nsummon minecraft:wither 100 70 -200\n")
    script = tmp_path / "s.sk"
    script.write_text("command /heal <player> <number>:\n\ttrigger:\n\t\twait 5 seconds\n\ton_x\non break of stone:\n\tset {_l} to location(5, 60, 7, world \"world\")\n")
    mod = tmp_path / "m.jar"
    jar(mod, {"fabric.mod.json": '{"id":"m"}', "assets/m/lang/en_us.json": '{"item.m.ruby":"Ruby","block.m.ore":"Ore","entity.m.golem":"G"}'})
    hints = collect_hints(datapacks=[pack], scripts=[script], mods=[mod])
    assert hints.commands["function"]["words"] == ["boss:start"] and hints.commands["trigger"]["words"] == ["menu"]
    assert hints.commands["heal"]["shapes"] == [("@player", "@number")]
    assert {(p["x"], p["z"]) for p in hints.places} == {(100.0, -200.0), (5.0, 7.0)}
    assert "WITHER" in hints.entities and {"m:ruby", "m:ore"} <= set(hints.materials) and 100 in hints.ticks and hints.actions["break"]
