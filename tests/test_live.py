import base64
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from enswright.live import LiveCaptureService
from enswright.studio import StudioServer
from enswright.telemetry_bus import StudioBus

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 1x1 transparent PNG
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


class FakeClient:
    """Mock client session: `call("client.screenshot", filename=...)` writes a PNG."""

    def __init__(self, directory, fail_times=0):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.calls = []
        self.fail_times = fail_times

    def call(self, method, **params):
        self.calls.append((method, params))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("transient client failure")
        target = self.directory / params.get("filename", "shot.png")
        target.write_bytes(PNG_BYTES)
        return {"path": str(target)}


class LiveTests(unittest.TestCase):
    def _service(self, root):
        bus = StudioBus(root)
        return LiveCaptureService(bus, root), bus

    def test_capture_once_writes_file_and_emits_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, bus = self._service(root)
            client = FakeClient(root / "client-src")

            frame = service.capture_once(client, "r1", "first")

            self.assertTrue(frame["path"].startswith("live/r1/frames/"))
            saved = root / frame["path"]
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.read_bytes(), PNG_BYTES)
            self.assertEqual(frame["label"], "first")
            self.assertEqual(client.calls[0][0], "client.screenshot")

            events = [e for e in bus.read_events() if e["kind"] == "live.frame"]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["run_id"], "r1")
            self.assertEqual(events[0]["payload"]["name"], frame["name"])
            self.assertEqual(events[0]["payload"]["path"], frame["path"])

    def test_list_frames_and_traversal_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, _bus = self._service(root)
            client = FakeClient(root / "client-src")
            service.capture_once(client, "r1")
            service.capture_once(client, "r1")

            frames = service.list_frames("r1")
            self.assertEqual(len(frames), 2)
            self.assertTrue(frames[0]["name"].endswith(".png"))
            self.assertEqual(service.frame_path("r1", frames[0]["name"]).name, frames[0]["name"])
            self.assertEqual(service.list_frames("missing-run"), [])

            with self.assertRaises(ValueError):
                service.frame_path("r1", "../secret.png")
            with self.assertRaises(ValueError):
                service.frame_path("../escape", frames[0]["name"])
            with self.assertRaises(ValueError):
                service.list_frames("../escape")
            with self.assertRaises(FileNotFoundError):
                service.frame_path("r1", "nope.png")

    def test_request_capture_emits_request_and_captures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, bus = self._service(root)
            client = FakeClient(root / "client-src")

            result = service.request_capture(client, "r1", "manual")

            self.assertTrue(result["ok"])
            self.assertIn("frame", result)
            kinds = [e["kind"] for e in bus.read_events()]
            self.assertIn("live.capture.request", kinds)
            self.assertIn("live.frame", kinds)

    def test_poller_start_stop_and_survives_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, _bus = self._service(root)
            client = FakeClient(root / "client-src", fail_times=2)

            status = service.start(client, "r1", fps=10)
            self.assertTrue(status["running"] or status["polling"])
            self.assertTrue(service.is_polling("r1"))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and len(service.list_frames("r1")) < 1:
                time.sleep(0.05)
            self.assertGreaterEqual(len(service.list_frames("r1")), 1)

            self.assertTrue(service.stop("r1"))
            self.assertFalse(service.is_polling("r1"))
            calls_after_stop = len(client.calls)
            time.sleep(0.3)
            self.assertEqual(len(client.calls), calls_after_stop)

    def test_studio_live_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bus = StudioBus(root)
            bus.save_run("r1", {"kind": "shot", "title": "Live Run", "status": "passed"})
            client = FakeClient(root / "client-src")

            with StudioServer(root=root, port=0) as srv:
                # No client registered yet -> 409 with a clear message
                req = urllib.request.Request(
                    srv.url + "api/actions/live-capture",
                    data=json.dumps({"run_id": "r1"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(urllib.error.HTTPError) as err:
                    OPENER.open(req)
                self.assertEqual(err.exception.code, 409)

                srv.register_live_client("r1", client)
                with OPENER.open(req) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertIn("frame", body)

                with OPENER.open(srv.url + "api/live/frames?run_id=r1") as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(data["count"], 1)
                    frame = data["frames"][0]

                with OPENER.open(srv.url + "api/live/status?run_id=r1") as resp:
                    status = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(status["run_id"], "r1")
                    self.assertTrue(status["has_client"])

                with OPENER.open(srv.url + f"api/live/frame/r1/{frame['name']}") as resp:
                    self.assertEqual(resp.headers.get_content_type(), "image/png")
                    self.assertEqual(resp.read(), PNG_BYTES)

                # Traversal over HTTP is rejected
                with self.assertRaises(urllib.error.HTTPError) as err:
                    OPENER.open(srv.url + "api/live/frame/r1/..%2F..%2Fsecret.png")
                self.assertIn(err.exception.code, (400, 404))


if __name__ == "__main__":
    unittest.main()
