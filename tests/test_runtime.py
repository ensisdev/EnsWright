import json
import os
from pathlib import Path
import tempfile
import unittest
from enswright import Lab, CapabilityError
from enswright.scenario import execute

PROJECT = Path(__file__).resolve().parents[1]
DIST = PROJECT / "dist"


@unittest.skipUnless((DIST / "EnsWright-MockRuntime.jar").exists(), "Build dist first")
class MockIntegration(unittest.TestCase):
    def test_jfr_recording_is_real_file(self):
        with tempfile.TemporaryDirectory() as root:
            lab = Lab(root, os.environ.get("ENSWRIGHT_JAVA", "java"))
            try:
                with lab.mock(DIST / "EnsWright-MockRuntime.jar") as session:
                    session.jfr_start(duration_seconds=10)
                    session.advance(20)
                    result = session.jfr_stop()
                    self.assertTrue(result["complete"])
                    self.assertEqual(Path(result["path"]).read_bytes()[:4], b"FLR\x00")
            finally: lab.close()

    def test_jar_menu_click_close_and_message(self):
        with tempfile.TemporaryDirectory() as root:
            lab = Lab(root, os.environ.get("ENSWRIGHT_JAVA", "java"))
            try:
                with lab.mock(DIST / "EnsWright-MockRuntime.jar", [DIST / "EnsWright-Fixture.jar"]) as session:
                    result = execute(session, json.loads((PROJECT / "examples/market.json").read_text()))
                    self.assertTrue(result["passed"], result)
                    events = session.call("events")["events"]
                    types = [event["type"] for event in events]
                    self.assertIn("inventory.click", types)
                    self.assertIn("inventory.close", types)
                    self.assertEqual(session.advance(200)["tick"], 200)
                    live_player = session.object("player", "EnsisDev")
                    self.assertEqual(live_player.invoke("getName"), "EnsisDev")
                    inventory = live_player.invoke("getInventory")
                    self.assertGreater(inventory.invoke("getSize"), 0)
                    self.assertTrue(live_player.release()["released"])
                    with self.assertRaises(CapabilityError): session.call("fake.physics")
                self.assertTrue((session.directory / "report.json").exists())
                self.assertIsNotNone(session.owned.process.poll())
            finally: lab.close()


@unittest.skipUnless((DIST / "EnsWright-MethodRuntime.jar").exists(), "Build dist first")
class MethodIntegration(unittest.TestCase):
    def test_static_method_real_bytecode_executes(self):
        with tempfile.TemporaryDirectory() as root:
            lab = Lab(root, os.environ.get("ENSWRIGHT_JAVA", "java"))
            try:
                with lab.method(DIST / "EnsWright-MethodRuntime.jar", DIST / "EnsWright-Benchmark.jar") as session:
                    methods = session.call("method.list", **{"class": "dev.ensisdev.enswright.benchmark.SampleTarget"})
                    self.assertEqual(methods[0]["name"], "calculate")
                    result = session.call("method.invoke", **{"class": "dev.ensisdev.enswright.benchmark.SampleTarget",
                        "method": "calculate", "parameterTypes": ["long"], "arguments": [100]})
                    self.assertEqual(result["value"], 4950)
                    self.assertGreater(result["elapsedNs"], 0)
            finally: lab.close()


if __name__ == "__main__": unittest.main()
