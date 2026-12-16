import json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
from enswright import content_runtime
from enswright.content_runtime import skript_jar, _plugin_name, _mod_id


class ContentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def jar(self, name, files):
        path = self.dir / name
        with zipfile.ZipFile(path, "w") as z:
            for entry, data in files.items():
                z.writestr(entry, data)
        return path

    def test_skript_release_follows_published_support_ranges(self):
        seen = []
        release = {"assets": [{"name": "Skript-x.jar", "browser_download_url": "https://github.com/SkriptLang/Skript/releases/x/Skript-x.jar", "digest": "sha256:" + "a" * 64}]}

        def fake_json(url):
            seen.append(url.rsplit("/", 1)[1])
            return release
        with patch("enswright.provision.get_json", side_effect=fake_json), patch("enswright.provision.fetch", return_value=self.dir / "Skript-x.jar"):
            for game, expected in (("1.19.4", "2.11.2"), ("1.20.4", "2.13.2"), ("1.21.4", "2.14.3"), ("1.21.5", "2.17.1"), ("26.3", "2.17.1")):
                self.assertEqual(skript_jar(game, self.dir)[1], expected, game)
            self.assertEqual(skript_jar("1.16.5", self.dir, version="2.6.4")[1], "2.6.4")
        with self.assertRaisesRegex(ValueError, "skript_version"):
            skript_jar("1.16.5", self.dir)

    def test_plugin_and_mod_identity_extraction(self):
        self.assertEqual(_plugin_name(self.jar("p.jar", {"plugin.yml": "name: 'Chunky'\nversion: 1\n"})), "Chunky")
        self.assertEqual(_plugin_name(self.jar("pp.jar", {"paper-plugin.yml": "name: Demo # comment\n"})), "Demo")
        self.assertEqual(_mod_id(self.jar("f.jar", {"fabric.mod.json": json.dumps({"id": "ferritecore"})})), "ferritecore")
        self.assertEqual(_mod_id(self.jar("n.jar", {"META-INF/neoforge.mods.toml": '[[mods]]\nmodId="lithium"\n'})), "lithium")
        self.assertEqual(_mod_id(self.jar("l.jar", {"mcmod.info": json.dumps({"modList": [{"modid": "legacy"}]})})), "legacy")
        self.assertIsNone(_mod_id(self.jar("x.jar", {"readme.txt": "x"})))

    def test_problem_filter_ignores_routine_server_noise(self):
        self.assertTrue(content_runtime.PROBLEM.search("[ERROR]: Could not load 'plugins/x.jar'"))
        self.assertTrue(content_runtime.NOISE.search("Can't keep up! Is the server overloaded?"))


if __name__ == "__main__":
    unittest.main()
