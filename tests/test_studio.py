import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request
from enswright.studio import StudioServer
from enswright.telemetry_bus import StudioBus

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class StudioTests(unittest.TestCase):
    def test_studio_api_sse_and_path_traversal_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bus = StudioBus(root)
            bus.emit("demo.step", {"msg": "ok"}, run_id="r1")
            bus.save_run("r1", {"kind": "pytest", "title": "Demo Run", "status": "passed", "duration_ms": 12.5})

            with StudioServer(root=root, port=0) as srv:
                with OPENER.open(srv.url) as resp:
                    html = resp.read().decode("utf-8")
                    self.assertIn("EnsWright", html)
                with OPENER.open(srv.url + "api/overview") as resp:
                    ov = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(ov["counts"]["runs"], 1)
                    self.assertIn("folia", ov["families"])
                with OPENER.open(srv.url + "api/runs/r1") as resp:
                    run = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(run["title"], "Demo Run")
                with OPENER.open(srv.url + "api/events/stream?after=0&once=1") as resp:
                    sse = resp.read().decode("utf-8")
                    self.assertIn("data:", sse)
                    self.assertIn("demo.step", sse)

                # Action: live 3D preview via Studio POST
                req = urllib.request.Request(
                    srv.url + "api/actions/preview3d",
                    data=json.dumps({
                        "title": "Pedestal",
                        "source": '/summon minecraft:block_display 0 0 0 {block_state:{Name:"minecraft:diamond_block"},transformation:{scale:[1f,1f,1f]}}',
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with OPENER.open(req) as resp:
                    p3 = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(p3["part_count"], 1)

                # Traversal protection
                with self.assertRaises(urllib.error.HTTPError) as err:
                    OPENER.open(srv.url + "api/artifacts/../../pyproject.toml")
                self.assertIn(err.exception.code, (400, 404))
