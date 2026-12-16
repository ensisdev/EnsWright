import json
from pathlib import Path
import tempfile
import unittest
from enswright.preview3d import analyze_scene, load_scene, render_preview


class Preview3DTests(unittest.TestCase):
    def test_parses_mcfunction_block_display_and_detects_anomalies(self):
        mcfn = (
            '# Sword pedestal\n'
            'summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:deepslate_bricks"},transformation:{translation:[0f,0f,0f],scale:[2f,0.4f,2f]}}\n'
            '/summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:diamond_block"},transformation:{translation:[0.5f,0.4f,0.5f],scale:[1f,1.2f,1f]}}\n'
            'summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:gold_block"},transformation:{translation:[0.5f,0.4f,0.5f],scale:[-1f,0.2f,1f]}}\n'
        )
        scene = load_scene(mcfn, title="Sword Pedestal")
        self.assertEqual(len(scene["parts"]), 3)
        analysis = analyze_scene(scene)
        self.assertEqual(analysis["part_count"], 3)
        codes = {a["code"] for a in analysis["anomalies"]}
        self.assertIn("NEGATIVE_SCALE", codes)

    def test_parses_resource_pack_model_and_bbmodel_and_renders_png_sheet(self):
        rp_model = {
            "textures": {"0": "minecraft:block/emerald_block"},
            "elements": [
                {"from": [0, 0, 0], "to": [16, 8, 16]},
                {"from": [4, 8, 4], "to": [12, 16, 12], "rotation": {"angle": 45, "axis": "y", "origin": [8, 8, 8]}},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model_file = root / "trophy.json"
            model_file.write_text(json.dumps(rp_model), encoding="utf-8")
            out = root / "out"
            res = render_preview(model_file, out=out, render_png=True, studio_root=root / "studio_root")
            self.assertEqual(res["part_count"], 2)
            for name in ("front", "side", "top", "iso"):
                p = Path(res["views"][name])
                self.assertTrue(p.is_file())
                self.assertEqual(p.read_bytes()[:4], b"\x89PNG")
            sheet = Path(res["sheet"])
            self.assertTrue(sheet.is_file())
            self.assertEqual(sheet.read_bytes()[:4], b"\x89PNG")
            self.assertIn("<canvas", Path(res["html"]).read_text(encoding="utf-8"))
