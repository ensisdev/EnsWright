from pathlib import Path
import tempfile
import unittest
import zipfile
from enswright.audit import audit_artifact, scan_jar_security

PROJECT = Path(__file__).resolve().parents[1]
DIST = PROJECT / "dist"


class AuditTests(unittest.TestCase):
    def test_scan_jar_security_detects_missing_permissions_and_folia_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar = Path(tmp) / "unsafe.jar"
            with zipfile.ZipFile(jar, "w") as z:
                z.writestr("plugin.yml", "name: UnsafeDemo\nversion: 1.0\nmain: demo.Main\napi-version: '1.21'\ncommands:\n  adminop:\n    description: dangerous\n")
                z.writestr("demo/Main.class", b"\xca\xfe\xba\xbe...java/lang/Runtime...getScheduler...sk-1234567890abcdef1234567890")
            findings = scan_jar_security(jar)
            codes = {f["code"] for f in findings}
            self.assertIn("COMMAND_WITHOUT_PERMISSION", codes)
            self.assertIn("SHELL_EXEC", codes)
            self.assertIn("FOLIA_SCHEDULER_RISK", codes)
            self.assertIn("HARDCODED_SECRET", codes)

    @unittest.skipUnless((DIST / "EnsWright-Reference.jar").is_file(), "Build dist first")
    def test_audit_artifact_on_reference_plugin(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            rep = audit_artifact(
                DIST / "EnsWright-Reference.jar",
                output=root / "audit-out",
                studio_root=root / "studio",
                mock_probe=True,
            )
            self.assertIn(rep["verdict"], ("PASS", "WARN"))
            self.assertTrue(rep["lint"]["passed"])
            self.assertTrue(rep["mock_probe"]["ran"])
            self.assertEqual(rep["mock_probe"]["crash_count"], 0)
            self.assertTrue((root / "audit-out" / "audit-report.json").is_file())
