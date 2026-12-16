import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from enswright.discovery import inspect_jar
from enswright.errors import LabError, CapabilityError
from enswright.artifacts import render_inventory
from enswright.scenario import execute
from enswright.transport import decode_response, StdioTransport
from enswright.performance import budget_score, compare_jmh


class ControllerTests(unittest.TestCase):
    def test_jar_inspection_never_runs_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plugin.jar"
            with zipfile.ZipFile(path, "w") as jar:
                jar.writestr("plugin.yml", "name: Example\nmain: dev.Example\n")
                jar.writestr("dev/Example.class", b"invalid bytecode is fine for static discovery")
            value = inspect_jar(path)
            self.assertEqual(value["name_hint"], "Example")
            self.assertEqual(value["classes"], ["dev.Example"])
            self.assertEqual(len(value["sha256"]), 64)

    def test_render_escapes_plugin_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "menu.html"
            render_inventory({"title": "<script>alert(1)</script>", "size": 9,
                "items": [{"slot": 0, "name": "<img onerror=bad>", "material": "STONE"}]}, path)
            text = path.read_text()
            self.assertNotIn("<script>", text)
            self.assertNotIn("<img", text)
            self.assertIn("&lt;script&gt;", text)

    def test_protocol_rejects_wrong_response(self):
        with self.assertRaises(LabError):
            decode_response({"id": 2, "ok": True}, 1)

    def test_unsupported_never_passes(self):
        with self.assertRaises(CapabilityError):
            decode_response({"id": 1, "ok": False, "error": {"code": "UNSUPPORTED", "message": "NMS"}}, 1)

    def test_scenario_failure_keeps_evidence(self):
        class Fake:
            def call(self, *_args, **_kwargs): return {"title": "Wrong"}
        result = execute(Fake(), {"schema": "enswright.scenario/v1", "steps": [
            {"method": "inventory.snapshot", "save": "menu"},
            {"assert": {"actual": "$menu.title", "equals": "Expected"}}]})
        self.assertFalse(result["passed"])
        self.assertEqual(result["steps"][-1]["error"]["code"], "ASSERTION_FAILED")

    def test_unmeasured_does_not_receive_score(self):
        report = budget_score({"ns": 20}, {"ns": 10, "bytes": 100})
        self.assertEqual(report["metrics"]["ns"]["score"], 50)
        self.assertIsNone(report["metrics"]["bytes"]["score"])

    def test_jmh_overlapping_confidence_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.json", Path(tmp) / "b.json"
            def row(value, confidence): return [{"benchmark": "method", "mode": "avgt", "params": {"size": "100"},
                "primaryMetric": {"score": value, "scoreUnit": "ns/op", "scoreConfidence": confidence}}]
            a.write_text(json.dumps(row(100, [50, 150])))
            b.write_text(json.dumps(row(70, [40, 100])))
            self.assertEqual(compare_jmh(a, b)["results"][0]["status"], "inconclusive")

    def test_stdio_ignores_unframed_plugin_logs(self):
        script = "import sys,json\nfor s in sys.stdin:\n r=json.loads(s); print('plugin log',flush=True); print('@enswright '+json.dumps({'id':r['id'],'ok':True,'result':42}),flush=True)"
        p = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            logs = []
            transport = StdioTransport(p, timeout=2, log=logs.append)
            self.assertEqual(transport.request("anything"), 42)
            self.assertEqual(logs, ["plugin log"])
        finally:
            p.terminate(); p.wait(timeout=3); p.stdin.close(); p.stdout.close()

    def test_timeout_poisoning_prevents_misattribution(self):
        script = "import time;time.sleep(5)"
        p = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            transport = StdioTransport(p, timeout=.05)
            with self.assertRaises(LabError) as error: transport.request("hang")
            self.assertEqual(error.exception.code, "TRANSPORT_FAILURE")
            with self.assertRaises(LabError) as error: transport.request("later")
            self.assertEqual(error.exception.code, "SESSION_BROKEN")
        finally:
            p.terminate(); p.wait(timeout=3); p.stdin.close(); p.stdout.close()

    def test_mcp_initialize_and_unknown_tool(self):
        data = '\n'.join(json.dumps(r) for r in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "missing"}}]) + '\n'
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, "-m", "enswright", "--root", tmp, "mcp"], input=data, text=True, capture_output=True, timeout=10)
        results = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(results[0]["result"]["serverInfo"]["name"], "EnsWright")
        self.assertTrue(results[1]["result"]["isError"])


if __name__ == "__main__": unittest.main()
