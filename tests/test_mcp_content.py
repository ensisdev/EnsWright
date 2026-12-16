import json, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class McpContentTests(unittest.TestCase):
    def test_lint_smoke_and_java_tools_are_exposed_and_lint_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar = Path(tmp) / "plugin.jar"
            with zipfile.ZipFile(jar, "w") as z:
                z.writestr("plugin.yml", "name: Demo\nversion: 1\nmain: a.Main\napi-version: '1.21'\n")
            requests = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "enswright_lint", "arguments": {"path": str(jar), "version": "1.20.4"}}}]
            result = subprocess.run([sys.executable, "-m", "enswright", "--root", str(Path(tmp) / "root"), "mcp"], input="\n".join(map(json.dumps, requests)) + "\n",
                                    capture_output=True, text=True, timeout=60, cwd=ROOT, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "python")})
            replies = {r["id"]: r for r in map(json.loads, result.stdout.strip().splitlines())}
            names = {t["name"] for t in replies[1]["result"]["tools"]}
            self.assertLessEqual({"enswright_lint", "enswright_smoke", "enswright_java"}, names)
            lint = json.loads(replies[2]["result"]["content"][0]["text"])
            self.assertFalse(lint["passed"])
            self.assertEqual({"MAIN_CLASS_MISSING", "API_VERSION_TOO_NEW"}, {f["code"] for f in lint["findings"] if f["severity"] == "error"})


if __name__ == "__main__":
    unittest.main()
