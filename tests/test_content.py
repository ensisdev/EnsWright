import json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
from enswright import content
from enswright.content import lint, fabric_matches, maven_matches, version_facts


def codes(result, severity=None):
    return {f["code"] for f in result["findings"] if severity is None or f["severity"] == severity}


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def jar(self, name, files):
        path = self.dir / name
        with zipfile.ZipFile(path, "w") as z:
            for entry, data in files.items():
                z.writestr(entry, data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    CLASS = b"\xca\xfe\xba\xbe\x00\x00\x00\x41" + b"\x00" * 8

    def test_valid_bukkit_plugin_passes_and_reports_summary(self):
        path = self.jar("ok.jar", {"plugin.yml": "name: Demo\nversion: 1.0\nmain: dev.demo.Main\napi-version: '1.21'\ncommands:\n  demo:\n    description: x\n",
                                   "dev/demo/Main.class": self.CLASS})
        result = lint(path, version="1.21.4")
        self.assertTrue(result["passed"], result["findings"])
        self.assertEqual(result["facts"]["summary"]["bukkit"]["main"], "dev.demo.Main")
        self.assertIn("bukkit-plugin", result["kinds"])

    def test_bukkit_errors_are_specific(self):
        path = self.jar("bad.jar", {"plugin.yml": "name: Demo\nversion: 1\nmain: dev.demo.Missing\napi-version: '1.21'\ndepend: [Demo]\ncomand:\n  x: {}\n"})
        result = lint(path, version="1.20.4")
        self.assertEqual({"MAIN_CLASS_MISSING", "API_VERSION_TOO_NEW", "SELF_DEPENDENCY"}, codes(result, "error"))
        unknown = next(f for f in result["findings"] if f["code"] == "UNKNOWN_KEY")
        self.assertIn("did you mean 'commands'", unknown["message"])

    def test_legacy_servers_ignore_api_version(self):
        path = self.jar("multi.jar", {"plugin.yml": "name: Multi\nversion: 1\nmain: a.Main\napi-version: '1.13'\n", "a/Main.class": self.CLASS})
        result = lint(path, version="1.8.8")
        self.assertNotIn("API_VERSION_TOO_NEW", codes(result))
        self.assertIn("API_VERSION_IGNORED", codes(result, "info"))

    def test_yaml_duplicate_keys_tabs_and_corruption(self):
        dup = self.dir / "config.yml"
        dup.write_text("a: 1\nb: 2\na: 3\n", encoding="utf-8")
        result = lint(dup)
        finding = next(f for f in result["findings"] if f["code"] == "YAML_DUPLICATE_KEY")
        self.assertEqual(finding["line"], 3)
        tab = self.dir / "tab.yml"
        tab.write_text("a:\n\tb: 1\n", encoding="utf-8")
        self.assertIn("YAML_TAB_INDENT", codes(lint(tab)))
        broken = self.dir / "broken.yml"
        broken.write_text("message: 'Y\ufffdnetim'\n", encoding="utf-8")
        self.assertIn("REPLACEMENT_CHARACTER", codes(lint(broken)))
        latin = self.dir / "latin.yml"
        latin.write_bytes("name: İşlem\n".encode("cp1254"))
        self.assertIn("NOT_UTF8", codes(lint(latin)))

    def test_paper_plugin_rules(self):
        path = self.jar("paper.jar", {"paper-plugin.yml": "name: P\nversion: 1\nmain: a.Main\ncommands:\n  x: {}\ndependencies:\n  server:\n    Vault:\n      load: LATER\n",
                                      "a/Main.class": self.CLASS})
        self.assertEqual({"DESCRIPTOR_REQUIRED", "PAPER_COMMANDS", "PAPER_DEPENDENCY_LOAD"}, codes(lint(path), "error"))

    def test_velocity_and_bungee_descriptors(self):
        velocity = self.jar("v.jar", {"velocity-plugin.json": json.dumps({"id": "Bad Id", "main": "a.Main"}), "a/Main.class": self.CLASS})
        self.assertEqual({"VELOCITY_ID"}, codes(lint(velocity), "error"))
        bungee = self.jar("b.jar", {"bungee.yml": "name: B\n"})
        self.assertIn("DESCRIPTOR_REQUIRED", codes(lint(bungee), "error"))

    def test_fabric_mod_version_and_mixins(self):
        meta = {"schemaVersion": 1, "id": "freecam", "version": "1.0", "environment": "client", "mixins": ["freecam.mixins.json"],
                "depends": {"minecraft": "~1.20.1"}}
        path = self.jar("mod.jar", {"fabric.mod.json": json.dumps(meta)})
        result = lint(path, version="1.21.4")
        self.assertEqual({"MIXIN_CONFIG_MISSING", "MOD_GAME_VERSION"}, codes(result, "error"))
        self.assertIn("CLIENT_ONLY_MOD", codes(result, "warning"))
        meta["depends"]["minecraft"] = ">=1.20.1 <1.22"
        meta["mixins"] = []
        self.assertTrue(lint(self.jar("mod2.jar", {"fabric.mod.json": json.dumps(meta)}), version="1.21.4")["passed"])

    def test_mods_toml_ranges(self):
        toml = ('modLoader="javafml"\nloaderVersion="[47,)"\nlicense="MIT"\n[[mods]]\nmodId="demo"\nversion="1"\n'
                '[[dependencies.demo]]\nmodId="minecraft"\nmandatory=true\nversionRange="[1.20.1,1.21)"\n')
        path = self.jar("forge.jar", {"META-INF/mods.toml": toml})
        self.assertIn("MOD_GAME_VERSION", codes(lint(path, version="1.21.4"), "error"))
        self.assertTrue(lint(path, version="1.20.4")["passed"])
        neo = self.jar("neo.jar", {"META-INF/neoforge.mods.toml": toml})
        self.assertIn("NEOFORGE_MANDATORY", codes(lint(neo, version="1.20.4"), "warning"))

    def test_version_range_matchers(self):
        v = (1, 21, 4)
        for spec, expected in [("*", True), ("1.21.4", True), (">=1.21", True), ("<1.21", False), ("~1.21.2", True), ("~1.20", False),
                               ("1.21.x", True), ("1.20.x", False), ([">=1.22", "1.21.4"], True), (">=1.20 <1.21.4", False),
                               (">1.21.4-", True), (">=1.21.4-", True), ("<1.21.4-", False), (">1.21.5-", False), ("<1.21.5-", True),
                               ("1.21.4-alpha.1", False)]:
            self.assertEqual(fabric_matches(spec, v), expected, spec)
        for spec, expected in [("[1.21,1.22)", True), ("[1.20.1,1.21)", False), ("[1.21.4]", True), ("[1.21.5,)", False),
                               ("(,1.21.4]", True), ("[1.19,1.20),[1.21,)", True), ("1.21.4", None)]:
            self.assertEqual(maven_matches(spec, v), expected, spec)

    def test_datapack_folder_renames_and_functions(self):
        files = {"pack.mcmeta": json.dumps({"pack": {"pack_format": 48, "description": "x"}}),
                 "data/demo/functions/load.mcfunction": "/say hi\nsay ok\nfrobnicate x\n",
                 "data/demo/tags/functions/load.json": "{\"values\": [\"demo:load\"]}"}
        pack = self.jar("pack.zip", files)
        result = lint(pack, version="1.21.4", facts={"data_pack": 61})
        self.assertIn("DATAPACK_FOLDER_RENAMED", codes(result, "error"))
        self.assertIn("FUNCTION_LEADING_SLASH", codes(result, "error"))
        self.assertIn("PACK_FORMAT_MISMATCH", codes(result, "warning"))
        self.assertIn("FUNCTION_UNKNOWN_COMMAND", codes(result, "info"))
        old = lint(pack, version="1.20.4", facts={"data_pack": 26})
        self.assertNotIn("DATAPACK_FOLDER_RENAMED", codes(old))
        singular = self.jar("new.zip", {"pack.mcmeta": files["pack.mcmeta"], "data/demo/function/load.mcfunction": "say hi\n"})
        self.assertIn("DATAPACK_FOLDER_TOO_NEW", codes(lint(singular, version="1.20.4"), "error"))
        self.assertTrue(lint(singular, version="1.21.4", facts={"data_pack": 48})["passed"])

    def test_resource_pack_paths_and_images(self):
        pack = self.jar("rp.zip", {"pack.mcmeta": json.dumps({"pack": {"pack_format": 46, "description": "x"}}),
                                   "assets/demo/textures/Item/Icon.png": b"not a png", "assets/demo/models/item/x.json": "{bad"})
        result = lint(pack, version="1.21.4", facts={"resource_pack": 46})
        self.assertEqual({"PNG_INVALID", "JSON_SYNTAX"}, codes(result, "error"))
        self.assertIn("RESOURCE_PATH", codes(result, "warning"))

    def test_mod_jar_assets_are_not_linted_as_a_resource_pack(self):
        path = self.jar("mod.jar", {"fabric.mod.json": json.dumps({"schemaVersion": 1, "id": "demo", "version": "1"}),
                                    "assets/demo/lang/en_us.json": "{}", "data/demo/recipes/x.json": "{}"})
        result = lint(path, version="1.21.4")
        self.assertTrue(result["passed"], result["findings"])
        self.assertEqual(["fabric-mod"], result["kinds"])

    def test_skript_structure(self):
        good = self.dir / "good.sk"
        good.write_text('options:\n\tprefix: "&a[Demo]"\n\ncommand /demo:\n\ttrigger:\n\t\tsend "{@prefix} hi %player%" to player\n\n'
                        'on join:\n\tset {joins::%uuid of player%} to now\n', encoding="utf-8")
        self.assertTrue(lint(good)["passed"], lint(good)["findings"])
        bad = self.dir / "bad.sk"
        bad.write_text('command /x:\n\tdescription: no trigger\non join:\n    send "unclosed\n\tsend "100% done"\nset x to 1\non quit:\n', encoding="utf-8")
        found = codes(lint(bad))
        for code in ("SKRIPT_COMMAND_TRIGGER", "SKRIPT_MIXED_INDENT", "SKRIPT_UNCLOSED_STRING", "SKRIPT_TOP_LEVEL", "SKRIPT_EMPTY_SECTION", "SKRIPT_PERCENT"):
            self.assertIn(code, found)

    def test_version_facts_reads_the_official_version_json(self):
        server = self.jar("server.jar", {"version.json": json.dumps({"protocol_version": 769, "java_version": 21, "world_version": 4189,
                                                                      "pack_version": {"resource": 46, "data": 61}})})
        with patch("enswright.runtimes.resolve", return_value={"server_jar": str(server)}):
            facts = version_facts("1.21.4", self.dir)
        self.assertEqual((facts["protocol"], facts["resource_pack"], facts["data_pack"], facts["java"]), (769, 46, 61, 21))
        newer = self.jar("new.jar", {"version.json": json.dumps({"pack_version": {"resource_major": 80, "resource_minor": 1, "data_major": 95, "data_minor": 0}})})
        with patch("enswright.runtimes.resolve", return_value={"server_jar": str(newer)}):
            self.assertEqual(version_facts("26.3", self.dir)["data_pack"], 95)
        self.assertEqual(version_facts("1.8.8", self.dir)["resource_pack"], 1)

    def test_multi_loader_jars_bind_only_the_target_loader(self):
        fabric = json.dumps({"schemaVersion": 1, "id": "iris", "version": "1", "mixins": ["mixins.iris.fabric.json"]})
        toml = 'modLoader="javafml"\nloaderVersion="[1,)"\nlicense="LGPL"\n[[mods]]\nmodId="iris"\nversion="1"\n'
        path = self.jar("iris.jar", {"fabric.mod.json": fabric, "META-INF/neoforge.mods.toml": toml, "data/iris/recipes/x.json": "{}"})
        targeted = lint(path, version="1.21.4", family="neoforge")
        self.assertTrue(targeted["passed"], targeted["findings"])
        self.assertIn("METADATA_NOT_READ", codes(targeted, "info"))
        untargeted = lint(path, version="1.21.4")
        self.assertTrue(untargeted["passed"])
        self.assertIn("MIXIN_CONFIG_MISSING", codes(untargeted, "warning"))
        self.assertIn("NO_METADATA_FOR_TARGET", codes(lint(path, version="1.21.4", family="forge"), "error"))

    def test_legacy_forge_reads_mcmod_info_not_mods_toml(self):
        toml = ('modLoader="javafml"\nloaderVersion="[1,)"\nlicense="MIT"\n[[mods]]\nmodId="culling"\nversion="1"\n'
                '[[dependencies.culling]]\nmodId="minecraft"\nmandatory=true\nversionRange="[1.17.1,)"\n')
        path = self.jar("culling.jar", {"META-INF/mods.toml": toml, "mcmod.info": '[{"modid": "culling"}]', "data/culling/x.json": "{}"})
        result = lint(path, version="1.12.2", family="forge")
        self.assertTrue(result["passed"], result["findings"])
        self.assertIn("legacy-forge-mod", result["kinds"])

    def test_version_aware_pack_rules(self):
        old = self.jar("old.zip", {"pack.mcmeta": json.dumps({"pack": {"pack_format": 1, "description": "x"}}), "assets/minecraft/lang/af_ZA.lang": "a=b"})
        self.assertEqual([], [f for f in lint(old, version="1.8.9", facts={"resource_pack": 1})["findings"] if f["severity"] != "info"])
        self.assertIn("RESOURCE_PATH", codes(lint(old, version="1.21.4", facts={"resource_pack": 46}), "warning"))
        datapack = self.jar("dp.zip", {"pack.mcmeta": json.dumps({"pack": {"pack_format": 48, "description": "x"}}),
                                       "data/a/recipe/x.json": "{}", "data/a/loot_table/y.json": "{}"})
        result = lint(datapack, version="1.12.2")
        self.assertEqual(["DATAPACK_UNSUPPORTED_VERSION"], [f["code"] for f in result["findings"] if f["severity"] == "error"])

    def test_lenient_json_matches_minecraft_and_large_png_header_is_read(self):
        pack = self.jar("lenient.zip", {"pack.mcmeta": json.dumps({"pack": {"pack_format": 61, "description": "x"}}),
                                        "data/a/loot_table/k.json": "{\n  // key\n  components: {floats: [713.0],},\n  'name': 'x',\n}",
                                        "data/a/loot_table/tab.json": '{"text": "a\tb"}',
                                        "data/a/loot_table/broken.json": "{\"a\": [1, 2"})
        result = lint(pack, version="1.21.4", facts={"data_pack": 61})
        self.assertEqual({"JSON_SYNTAX"}, codes(result, "error"))
        self.assertEqual(2, sum(1 for f in result["findings"] if f["code"] == "JSON_NONSTANDARD"))
        big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (content.MAX_FILE + 10)
        rp = self.jar("big.zip", {"pack.mcmeta": json.dumps({"pack": {"pack_format": 46, "description": "x"}}), "assets/a/textures/moon.png": big})
        self.assertTrue(lint(rp, version="1.21.4", facts={"resource_pack": 46})["passed"])

    def test_unsafe_archive_paths_are_rejected(self):
        path = self.jar("evil.zip", {"../escape.txt": "x"})
        with self.assertRaises(ValueError):
            lint(path)


if __name__ == "__main__":
    unittest.main()
