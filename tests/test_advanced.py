import gzip
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import urllib.request
import urllib.error
from enswright.errors import LabError, CapabilityError
from enswright.fuzz import run_properties, check_rule
from enswright.experiments import run_experiment, run_mutations, child_path
from enswright.performance import compare_jmh
from enswright.spark import read_profile, analyze
from enswright.scenario import execute
from enswright.faults import HttpFixture


def integer(value):
    out = bytearray()
    while value >= 128: out.append((value & 127) | 128); value >>= 7
    out.append(value); return bytes(out)


def field(number, value):
    return integer(number << 3 | 2) + integer(len(value)) + value


class PropertyTests(unittest.TestCase):
    def test_finds_and_shrinks_boundary_failure(self):
        result = run_properties(lambda args: args[0], [{"type": "int", "min": 0, "max": 100}], lambda result, _args: result < 5, seed=37)
        self.assertFalse(result["passed"])
        self.assertEqual(result["failure"]["minimal"], [5])

    def test_seed_replays_identical_cases(self):
        domain = [{"type": "string", "max_size": 12}]
        a = run_properties(lambda args: args[0], domain, lambda *_: True, seed=4, cases=20)
        b = run_properties(lambda args: args[0], domain, lambda *_: True, seed=4, cases=20)
        self.assertEqual(a, b)

    def test_infrastructure_is_not_a_plugin_counterexample(self):
        def invoke(_args): raise CapabilityError("UNSUPPORTED", "NMS")
        with self.assertRaises(CapabilityError): run_properties(invoke, [{"type": "int"}], lambda *_: True)

    def test_invalid_oracle_is_not_a_plugin_bug(self):
        with self.assertRaises(LabError) as error:
            run_properties(lambda _: 3, [{"type": "int"}], lambda value, _: value["wrong"])
        self.assertEqual(error.exception.code, "INVALID_ORACLE")

    def test_declared_rule(self):
        self.assertTrue(check_rule({"path": "value", "op": "gte", "value": 0}, {"value": 5}, []))


class SparkTests(unittest.TestCase):
    def test_real_wire_format_gzip_and_self_weight(self):
        # Tiny SamplerData binary fixture built from the published wire field ids.
        first = field(3, b"dev.Main") + field(4, b"outer") + field(8, struct.pack("<d", 100.0)) + field(9, integer(1))
        second = field(3, b"dev.Main") + field(4, b"inner") + field(8, struct.pack("<d", 60.0))
        thread = field(1, b"Server thread") + field(3, first) + field(3, second) + field(4, struct.pack("<d", 100.0)) + field(5, integer(0))
        data = field(2, thread)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.sparkprofile"; path.write_bytes(gzip.compress(data))
            result = analyze(read_profile(path), "dev.")
        self.assertEqual(result["hotspots"][0]["method"], "inner")
        self.assertEqual(result["hotspots"][1]["selfWeight"], 40)

    def test_bad_reference_is_not_silently_accepted(self):
        with self.assertRaises(ValueError): analyze({"threads": [{"times": [10], "children": [{"times": [10], "childrenRefs": [90]}]}]})

    def test_jmh_nan_strings_are_inconclusive(self):
        rows = [{"benchmark": "test", "mode": "avgt", "primaryMetric": {"score": 5, "scoreUnit": "ns/op", "scoreConfidence": ["NaN", "NaN"]}}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"; path.write_text(json.dumps(rows))
            self.assertEqual(compare_jmh(path, path)["results"][0]["status"], "inconclusive")


class ExperimentTests(unittest.TestCase):
    def project(self, root):
        project = root / "source"; project.mkdir()
        (project / "calc.py").write_text("def calculate(x):\n    return x * 2\n")
        (project / "check.py").write_text("from calc import calculate\nassert calculate(3) == 6\n")
        return project

    def test_bad_candidate_rejected_original_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); project = self.project(root)
            result = run_experiment({"schema": "enswright.experiment/v1", "project": str(project),
                "test": [[sys.executable, "check.py"]], "candidates": [
                    {"name": "broken", "edits": [{"path": "calc.py", "before": "x * 2", "after": "x * 3"}]},
                    {"name": "equivalent", "edits": [{"path": "calc.py", "before": "x * 2", "after": "x + x"}]}]}, root / "experiment")
            self.assertTrue(result["source_unchanged"])
            self.assertFalse(result["variants"][1]["eligible"])
            self.assertEqual(result["variants"][2]["selection"], "behavior-tests-passed-performance-unmeasured")
            self.assertEqual(result["accepted"], [])

    def test_mutation_score_distinguishes_invalid_and_surviving(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); project = self.project(root)
            result = run_mutations({"project": str(project), "test": [sys.executable, "check.py"], "mutants": [
                {"name": "wrong", "edits": [{"path": "calc.py", "before": "x * 2", "after": "x * 3"}]},
                {"name": "equivalent", "edits": [{"path": "calc.py", "before": "x * 2", "after": "x + x"}]},
                {"name": "invalid", "edits": [{"path": "calc.py", "before": "missing", "after": "x"}]}]}, root / "mutation")
            self.assertEqual([row["status"] for row in result["results"]], ["passed", "killed", "survived", "invalid"])
            self.assertEqual(result["score"], .5)

    def test_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError): child_path(Path(tmp), "../outside")


class ScenarioTests(unittest.TestCase):
    def test_expected_error_and_repeat(self):
        class Fake:
            def call(self, method, **params):
                if method == "unsupported": raise CapabilityError("UNSUPPORTED", "Expected")
                return True
        result = execute(Fake(), {"schema": "enswright.scenario/v1", "steps": [
            {"repeat": {"count": 2, "steps": [{"method": "unsupported", "expect_error": "UNSUPPORTED"}]}}]})
        self.assertTrue(result["passed"], result)

    def test_empty_scenario_does_not_pass(self):
        with self.assertRaises(LabError): execute(None, {"schema": "enswright.scenario/v1", "steps": []})

    def test_local_http_failure_then_recovery(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with HttpFixture([{"status": 503, "body": {"retry": True}}, {"body": {"ok": True}}]) as fixture:
            with self.assertRaises(urllib.error.HTTPError) as error: opener.open(fixture.url)
            self.assertEqual(error.exception.code, 503)
            with opener.open(fixture.url) as response: self.assertTrue(json.load(response)["ok"])
            self.assertEqual(len(fixture.requests), 2)

    def test_visual_difference_and_mask(self):
        try: from PIL import Image
        except ImportError: self.skipTest("Install the visual extra")
        from enswright.visual import compare_images
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); a, b = root / "a.png", root / "b.png"
            Image.new("RGB", (10, 10)).save(a)
            image = Image.new("RGB", (10, 10)); image.putpixel((1, 1), (255, 255, 255)); image.save(b)
            self.assertFalse(compare_images(a, b, max_changed_ratio=0)["passed"])
            self.assertTrue(compare_images(a, b, masks=[(1, 1, 1, 1)], max_changed_ratio=0)["passed"])


if __name__ == "__main__": unittest.main()
