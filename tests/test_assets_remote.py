import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from enswright import assets_remote
from enswright.diagnostics import doctor
from enswright.errors import LabError
from enswright.provision import sha256_file


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeFetch:
    """Stand-in for provision.fetch honoring its digest contract."""

    def __init__(self, payloads):
        self.payloads = payloads  # url -> bytes
        self.calls = []

    def __call__(self, url, path, digest=None, algorithm="sha256"):
        self.calls.append((url, Path(path), digest))
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.payloads[url]
        if digest is not None and _sha(data) != digest:
            raise LabError("CHECKSUM_FAILED", path.name)
        path.write_bytes(data)
        return path


class AssetsRemoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "cache"
        self.bridge_bytes = b"PK bridge jar fixture"
        self.fabric_bytes = b"PK fabric-api jar fixture"
        manifest = assets_remote.ASSET_MANIFEST["1.21.4"]
        self.payloads = {
            manifest["bridge"]["url"]: self.bridge_bytes,
            manifest["fabric_api"]["url"]: self.fabric_bytes,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def _digests(self, url):
        return _sha(self.payloads[url])

    def test_download_then_second_call_is_cached(self):
        fake = FakeFetch(self.payloads)
        with patch("enswright.provision.fetch", side_effect=fake), \
                patch.object(assets_remote, "_remote_digest", side_effect=self._digests):
            result = assets_remote.ensure_assets(self.cache)
            self.assertEqual(result["status"], "ready")
            self.assertTrue(result["bridge"]["downloaded"])
            self.assertTrue(result["fabric_api"]["downloaded"])
            self.assertEqual(result["bridge"]["sha256"], _sha(self.bridge_bytes))
            self.assertEqual(result["fabric_api"]["sha256"], _sha(self.fabric_bytes))
            self.assertTrue(Path(result["bridge"]["path"]).is_file())
            self.assertEqual(Path(result["bridge"]["path"]).parent,
                             self.cache / "assets-remote" / "1.21.4")
            # .sha256 markers recorded next to both jars
            for entry in (result["bridge"], result["fabric_api"]):
                marker = Path(entry["path"]).with_suffix(".jar.sha256")
                self.assertEqual(marker.read_text().strip(), entry["sha256"])
            again = assets_remote.ensure_assets(self.cache)
            self.assertEqual(again["status"], "ready")
            self.assertTrue(again["bridge"]["cached"])
            self.assertTrue(again["fabric_api"]["cached"])
            self.assertEqual(len(fake.calls), 2)  # nothing re-downloaded

    def test_missing_without_download_is_reported_not_raised(self):
        result = assets_remote.ensure_assets(self.cache, download=False)
        self.assertEqual(result["status"], "missing")
        for key in ("bridge", "fabric_api"):
            self.assertEqual(result[key]["state"], "missing")
            self.assertIsNone(result[key]["sha256"])
            self.assertIn("not in cache", result[key]["error"])

    def test_asset_status_never_touches_network(self):
        with patch("enswright.provision.fetch", side_effect=AssertionError("network")):
            status = assets_remote.asset_status(self.cache)
        self.assertEqual(status["status"], "missing")
        self.assertFalse(status["bridge"]["exists"])
        fake = FakeFetch(self.payloads)
        with patch("enswright.provision.fetch", side_effect=fake), \
                patch.object(assets_remote, "_remote_digest", side_effect=self._digests):
            assets_remote.ensure_assets(self.cache)
        with patch("enswright.provision.fetch", side_effect=AssertionError("network")):
            status = assets_remote.asset_status(self.cache)
        self.assertEqual(status["status"], "ready")
        self.assertTrue(status["fabric_api"]["cached"])
        self.assertEqual(status["fabric_api"]["sha256"], sha256_file(status["fabric_api"]["path"]))

    def test_hash_mismatch_is_reported_and_file_dropped(self):
        # Remote sidecar claims a digest that does not match the payload.
        wrong = _sha(b"not the bridge")
        fake = FakeFetch(self.payloads)
        digests = lambda url: wrong if "ClientBridge" in url else self._digests(url)
        with patch("enswright.provision.fetch", side_effect=fake), \
                patch.object(assets_remote, "_remote_digest", side_effect=digests):
            result = assets_remote.ensure_assets(self.cache)
        self.assertEqual(result["status"], "checksum_failed")
        self.assertEqual(result["bridge"]["state"], "checksum_failed")
        self.assertFalse(Path(result["bridge"]["path"]).exists())
        self.assertTrue(result["fabric_api"]["downloaded"])

    def test_tampered_cache_is_invalid_offline_and_redownloaded(self):
        fake = FakeFetch(self.payloads)
        with patch("enswright.provision.fetch", side_effect=fake), \
                patch.object(assets_remote, "_remote_digest", side_effect=self._digests):
            assets_remote.ensure_assets(self.cache)
        bridge = Path(assets_remote.asset_status(self.cache)["bridge"]["path"])
        bridge.write_bytes(b"tampered")
        self.assertEqual(assets_remote.asset_status(self.cache)["status"], "invalid")
        offline = assets_remote.ensure_assets(self.cache, download=False)
        self.assertEqual(offline["status"], "invalid")
        self.assertEqual(offline["bridge"]["state"], "invalid")
        with patch("enswright.provision.fetch", side_effect=fake), \
                patch.object(assets_remote, "_remote_digest", side_effect=self._digests):
            fixed = assets_remote.ensure_assets(self.cache)
        self.assertEqual(fixed["status"], "ready")
        self.assertTrue(fixed["bridge"]["downloaded"])
        self.assertEqual(sha256_file(bridge), _sha(self.bridge_bytes))

    def test_explicit_jars_bypass_download(self):
        bridge = Path(self.tmp.name) / "my-bridge.jar"
        bridge.write_bytes(self.bridge_bytes)
        fabric = Path(self.tmp.name) / "my-fabric.jar"
        fabric.write_bytes(self.fabric_bytes)
        with patch("enswright.provision.fetch", side_effect=AssertionError("network")):
            result = assets_remote.ensure_assets(
                self.cache, bridge_jar=str(bridge), fabric_api=str(fabric), download=False)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["bridge"]["state"], "provided")
        self.assertEqual(result["bridge"]["path"], str(bridge.resolve()))

    def test_doctor_reports_assets_and_client_bridge_without_raising(self):
        java21 = subprocess.CompletedProcess([], 0, "", 'openjdk version "21.0.5"')
        with patch("enswright.diagnostics.subprocess.run", return_value=java21):
            report = doctor("java", cache=str(self.cache))
        self.assertTrue(report["passed"])  # existing fields preserved
        self.assertIn("assets", report)
        self.assertIn("client_bridge", report)
        self.assertEqual(report["assets"]["cache"], str(self.cache.resolve()))
        self.assertEqual(report["assets"]["status"], "missing")
        self.assertFalse(report["assets"]["fabric_client_ready"])
        self.assertIn("dist_jar", report["client_bridge"])
        self.assertIsInstance(report["client_bridge"]["dist_exists"], bool)
        # Once client-launch.json exists, doctor reports the client cache ready.
        self.cache.mkdir(parents=True, exist_ok=True)
        (self.cache / "client-launch.json").write_text("{}", encoding="utf-8")
        with patch("enswright.diagnostics.subprocess.run", return_value=java21):
            report = doctor("java", cache=str(self.cache))
        self.assertTrue(report["assets"]["fabric_client_ready"])
        self.assertTrue(report["client_bridge"]["fabric_client_ready"])

    def test_unsupported_version_raises_value_error(self):
        with self.assertRaises(ValueError):
            assets_remote.ensure_assets(self.cache, version="9.9.9")


if __name__ == "__main__":
    unittest.main()
