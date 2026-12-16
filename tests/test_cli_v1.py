import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from enswright import EnsWright, expect, StudioBus
from enswright.cli import guide_payload
from enswright.runner import run_target

PROJECT = Path(__file__).resolve().parents[1]
DIST = PROJECT / "dist"


class CliAndApiTests(unittest.TestCase):
    def test_guide_payload_covers_families_and_commands(self):
        info = guide_payload()
        self.assertEqual(info["name"], "EnsWright")
        for fam in ("paper", "folia", "purpur", "spigot", "craftbukkit", "fabric", "forge", "neoforge", "velocity"):
            self.assertIn(fam, info["server_families"])
        self.assertIn("enswright_preview3d", info["mcp_tools"])
        self.assertIn("enswright_audit", info["mcp_tools"])

    def test_expect_assertions(self):
        expect({"title": "Shop Menu", "items": [{"slot": 13, "material": "DIAMOND_SWORD", "name": "Blade"}]}).to_have_title("Shop").to_have_slot(13, material="DIAMOND_SWORD")
        expect(["hello", "world"]).to_contain("world").to_have_length(2)
        with self.assertRaises(AssertionError):
            expect({"title": "Wrong"}).to_have_title("Market")

    @unittest.skipUnless((DIST / "EnsWright-MockRuntime.jar").is_file(), "Build dist first")
    def test_playwright_style_mock_and_runner(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            with EnsWright.mock([DIST / "EnsWright-Reference.jar"], root=root / "lab") as mc:
                alex = mc.player("Alex")
                alex.command("rtref menu")
                expect(alex.inventory()).to_have_title("EnsWright Reference").to_have_slot(13, material="DIAMOND_SWORD")
                alex.click(13)
                expect(alex.messages()).to_contain("balance:90")
                alex.close_inventory()
                expect(alex.messages()).to_contain("menu-closed")
                # Also verify 3D RPC on mock world (no displays yet, empty list)
                self.assertEqual(mc.displays("world"), [])

            script = root / "sample_test.py"
            script.write_text(
                "from enswright import EnsWright, expect\n"
                f"with EnsWright.mock([{repr(str(DIST / 'EnsWright-Reference.jar'))}], root={repr(str(root / 'run_lab'))}) as mc:\n"
                "    p = mc.player('BotTest')\n"
                "    p.command('rtref balance')\n"
                "    expect(p.messages()).to_contain('balance:100')\n",
                encoding="utf-8",
            )
            res = run_target(script, root=root / "studio_root")
            self.assertTrue(res["passed"], res)
            runs = StudioBus(root / "studio_root").list_runs()
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "passed")
