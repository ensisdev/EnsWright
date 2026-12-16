import os
from pathlib import Path
import tempfile
import unittest
from enswright.fastboot import (
    apply_world_template,
    default_cache,
    fast_jvm_args,
    fast_server_options,
    link_or_copy,
    save_world_template,
)


class FastbootTests(unittest.TestCase):
    def test_fast_server_options_respects_legacy_and_modern_versions(self):
        legacy = fast_server_options("1.8.8")
        modern = fast_server_options("1.21.4")
        self.assertEqual(legacy["level-type"], "FLAT")
        self.assertEqual(modern["level-type"], "minecraft\\:flat")
        self.assertFalse(modern["generate-structures"])
        self.assertEqual(modern["max-tick-time"], -1)
        self.assertIn("-XX:TieredStopAtLevel=1", fast_jvm_args())

    def test_world_template_roundtrip_and_link_or_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "plugin.jar"
            src.write_bytes(b"jar-bytes")
            dst = root / "copy" / "plugin.jar"
            link_or_copy(src, dst)
            self.assertEqual(dst.read_bytes(), b"jar-bytes")

            cache = root / "cache"
            srv1 = root / "srv1"
            (srv1 / "world" / "region").mkdir(parents=True)
            (srv1 / "world" / "level.dat").write_bytes(b"level")
            self.assertTrue(save_world_template(cache, "paper", "1.21.4", srv1))

            srv2 = root / "srv2"
            srv2.mkdir()
            self.assertTrue(apply_world_template(cache, "paper", "1.21.4", srv2))
            self.assertEqual((srv2 / "world" / "level.dat").read_bytes(), b"level")

    def test_default_cache_finds_existing_downloads(self):
        self.assertTrue(default_cache().name in (".enswright-cache", ".enslab-downloads") or os.environ.get("ENSWRIGHT_CACHE"))
