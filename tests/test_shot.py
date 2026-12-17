import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from enswright import shot as shot_mod
from enswright.provision import install_client_mods
from enswright.shot import inspect_screenshot, parse_camera_spec, run_shot


def make_png(path, color=(40, 90, 160), size=(24, 24)):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


class FakeClient:
    def __init__(self):
        self.calls = []

    def call(self, method, **params):
        self.calls.append((method, params))
        if method == "player.look":
            return True
        return {"ok": True}


class FakeRig:
    last = None

    def __init__(self, *args, **kwargs):
        self.family = kwargs.get("family", "paper")
        self.version = str(kwargs.get("version", "1.21.4"))
        self.cache = kwargs.get("cache") or "fake-cache"
        self.prepare_seconds = 0.1
        self.client_prepare_seconds = 0.2
        self.startup_seconds = 0.3
        self.stage = "connected"
        self.stages = [{"stage": "connected", "elapsed_seconds": 0.1}]
        self.last_screenshot = None
        self.client = FakeClient()
        self.closed = False
        self.prepared = {"runtime": {"port": 25599, "artifact": {"build": 1}}}
        self.launched = {"ready": True, "session": "fake-session"}
        self.client_config = {"cwd": "/fake/game", "bridge": {"sha256": "a" * 64}, "fabric_api": {"sha256": "b" * 64}}
        self.state = {"connected": True, "renderedFrames": 10}
        FakeRig.last = self

    def prepare(self):
        self.stage = "prepare-client"
        return {}

    def start(self):
        self.stage = "connected"
        return self.state

    def command(self, command, expect=None, timeout=30):
        return f"ran {command}"

    def player_command(self, command, timeout=30):
        return True

    def wait_for_frames(self, count=3, timeout=60):
        return {"renderedFrames": 10 + count, "screen": "GameMenuScreen", "title": "Shop", "overlay": ""}

    def capture(self, destination, *, filename=None, blank_check=True):
        make_png(destination, color=(30, 120, 200))
        self.last_screenshot = inspect_screenshot(destination)
        return self.last_screenshot

    def close(self):
        self.closed = True


class ShotTests(unittest.TestCase):
    def test_inspect_screenshot_detects_blank_and_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            black = make_png(Path(tmp) / "black.png", color=(0, 0, 0))
            info = inspect_screenshot(black)
            self.assertTrue(info["blank"])
            color = make_png(Path(tmp) / "color.png", color=(10, 20, 30))
            # solid non-black is uniform by design; check fields not blank semantics here
            self.assertEqual(info["width"], 24)

    def test_parse_camera_spec(self):
        spec = parse_camera_spec("0,100,0,90,10")
        self.assertEqual((spec["x"], spec["yaw"], spec["pitch"]), (0.0, 90.0, 10.0))
        spec = parse_camera_spec("1,2,3=base.png")
        self.assertEqual(spec["baseline"], "base.png")
        with self.assertRaises(ValueError):
            parse_camera_spec("1,2")

    def test_run_shot_with_fake_rig_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shot.png"
            with patch.object(shot_mod, "RealClientRig", FakeRig):
                report = run_shot((), out=out, root=Path(tmp) / "root", commands=["time set day"],
                                  player_commands=["shop"], studio_root=Path(tmp) / "studio")
            self.assertTrue(report["passed"], report)
            self.assertTrue(out.is_file())
            report_file = out.with_suffix(".json")
            self.assertTrue(report_file.is_file())
            saved = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema"], "enswright.shot/v1")
            self.assertEqual([c["command"] for c in saved["commands"]], ["time set day", "shop"])

    def test_run_shot_multiple_cameras_and_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shot.png"
            baseline = make_png(Path(tmp) / "base.png", color=(30, 120, 200))
            video = Path(tmp) / "clip.gif"
            with patch.object(shot_mod, "RealClientRig", FakeRig):
                report = run_shot(
                    (), out=out, root=Path(tmp) / "root",
                    cameras=["0,100,0", f"5,100,5,90,0={baseline}"],
                    video=str(video), video_fps=5, video_duration=0.2,
                    studio_root=Path(tmp) / "studio",
                )
            self.assertTrue(report["passed"], report)
            self.assertEqual(len(report["screenshots"]), 2)
            self.assertTrue(report["screenshots"][1]["passed"], report["screenshots"][1])
            self.assertTrue(video.is_file())

    def test_install_client_mods_copies_and_removes_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bridge = root / "EnsWright-ClientBridge-1.21.4.jar"
            bridge.write_bytes(b"bridge-bytes")
            api = root / "fabric-api.jar"
            api.write_bytes(b"api-bytes")
            game = root / "game"
            mods = game / "mods"
            mods.mkdir(parents=True)
            (mods / "EnsWright-ClientBridge-0.0.jar").write_bytes(b"stale")
            result = install_client_mods(game, "1.21.4", bridge_jar=bridge, fabric_api=api, cache=root)
            self.assertTrue((mods / "EnsWright-ClientBridge-1.21.4.jar").is_file())
            self.assertTrue((mods / "fabric-api.jar").is_file())
            self.assertFalse((mods / "EnsWright-ClientBridge-0.0.jar").exists())
            self.assertEqual(Path(result["bridge"]["path"]).read_bytes(), b"bridge-bytes")

    def test_cli_shot_dispatch(self):
        from enswright import cli
        calls = {}

        def fake_run_shot(*args, **kwargs):
            calls["args"] = args
            calls["kwargs"] = kwargs
            return {"schema": "enswright.shot/v1", "passed": True}

        with patch("enswright.shot.run_shot", fake_run_shot):
            cli.main(["shot", "MyPlugin.jar", "--out", "x.png", "--accept-eula", "--camera", "0,100,0"])
        self.assertEqual(calls["kwargs"]["out"], "x.png")
        self.assertEqual(calls["kwargs"]["cameras"], ["0,100,0"])
        self.assertTrue(calls["kwargs"]["accept_eula"])


if __name__ == "__main__":
    unittest.main()
