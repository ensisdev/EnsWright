"""Real Minecraft client capture: prepare a server, launch a Fabric client, return a framebuffer PNG.

One call owns a fresh server directory and a fresh client game directory. The shared `RealClientRig`
lifecycle is reused by the Python DSL (`EnsWright.client`).
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

from .errors import LabError
from .fastboot import default_cache, default_java


class ServerConsole:
    """Read and send to the console-mode server process started by `runtimes.start`."""

    def __init__(self, lab, capture):
        self.lab, self.capture = lab, capture
        status = lab.profiler.call("process.status", capture=capture)
        self.log = Path(status["directory"]) / "process.log"

    def text(self):
        return self.log.read_text(encoding="utf-8", errors="replace") if self.log.exists() else ""

    def run(self, command, expect=None, timeout=20):
        start = len(self.text())
        self.lab.profiler.call("process.send", capture=self.capture, text=command)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            output = self.text()[start:]
            if expect is None and time.monotonic() > deadline - timeout + 2:
                return True, output
            if expect and re.search(expect, output, re.M):
                return True, output
            time.sleep(0.2)
        return expect is None, self.text()[start:]


class RealClientRig:
    """Server + real Fabric client lifecycle shared by `enswright shot` and the Python DSL."""

    def __init__(self, plugins=(), *, mods=(), family="paper", version="1.21.4", cache=None, run_dir=None,
                 accept_eula=False, fast=True, memory="2G", width=1280, height=720, username="EnsWrightTest",
                 java=None, bridge_jar=None, fabric_api=None, assets="visual", ready_timeout=240,
                 launch_timeout=180, connect_timeout=120, server_options=None):
        if isinstance(width, bool) or isinstance(height, bool) or not isinstance(width, int) or not isinstance(height, int) \
                or not 320 <= width <= 4096 or not 320 <= height <= 4096:
            raise ValueError("Client window dimensions must be 320..4096")
        if isinstance(ready_timeout, bool) or not isinstance(ready_timeout, int) or not 1 <= ready_timeout <= 300:
            raise ValueError("ready_timeout must be 1..300 seconds")
        for name, value in (("launch_timeout", launch_timeout), ("connect_timeout", connect_timeout)):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 600:
                raise ValueError(f"{name} must be 1..600 seconds")
        self.plugins = tuple(Path(p).resolve() for p in plugins)
        self.mods = tuple(Path(m).resolve() for m in mods)
        self.family, self.version = family, str(version)
        self.cache = cache
        self.run_dir = Path(run_dir).resolve() if run_dir else None
        self.accept_eula, self.fast, self.memory = bool(accept_eula), bool(fast), memory
        self.width, self.height, self.username = width, height, username
        self.java, self.bridge_jar, self.fabric_api = java, bridge_jar, fabric_api
        self.assets = assets
        self.ready_timeout, self.launch_timeout, self.connect_timeout = ready_timeout, launch_timeout, connect_timeout
        self.server_options = server_options
        self.stages = []
        self.stage = "init"
        self._t0 = time.monotonic()
        self.prepared = None
        self.client_config = None
        self.launched = None
        self.console = None
        self.client = None
        self.lab = None
        self.last_screenshot = None
        self.closed = False
        self.jdk_root = None

    def _mark(self, stage):
        self.stage = stage
        self.stages.append({"stage": stage, "elapsed_seconds": round(time.monotonic() - self._t0, 3)})

    def prepare(self):
        from . import jdks
        from .provision import fabric_client
        from .runtimes import canonical_family, java_policy, prepare
        self._mark("prepare")
        self.cache = default_cache(self.cache)
        self.family = canonical_family(self.family)
        if self.run_dir is None:
            self.run_dir = Path(f".enswright/shot-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}").resolve()
        needed = java_policy(self.family, self.version)
        self.jdk_root = self.cache
        from . import jdks as _jdks
        self.runtimes_map = _jdks.cached_runtimes(self.cache)
        self.java_path = self.java or self.runtimes_map.get(str(needed)) or default_java(self.cache, needed)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        options = {"installer_java": self.java_path} if self.family in ("forge", "neoforge", "quilt") else {}
        started = time.monotonic()
        self.prepared = prepare(
            self.family, self.version, self.cache, self.run_dir / "server", accept_eula=self.accept_eula,
            plugins=self.plugins, mods=self.mods, memory=self.memory, server_options=self.server_options,
            fast=self.fast, **options,
        )
        self.prepare_seconds = round(time.monotonic() - started, 2)
        self.port = self.prepared["runtime"]["port"]
        self._mark("prepare-client")
        client_started = time.monotonic()
        self.client_config = fabric_client(
            self.cache, java=self.java_path, version=self.version, username=self.username, assets=self.assets,
            install_bridge=True, bridge_jar=self.bridge_jar, fabric_api=self.fabric_api,
            game_dir=self.run_dir / "client-game", width=self.width, height=self.height,
        )
        self.client_prepare_seconds = round(time.monotonic() - client_started, 2)
        return {"server": self.prepared["runtime"], "client": self.client_config}

    def _check_display(self):
        if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise LabError("CLIENT_DISPLAY_MISSING",
                "No X11/Wayland display found for the real Minecraft client. Run under `xvfb-run -a enswright shot ...` "
                "or start Xvfb and set DISPLAY.")

    def start(self):
        if self.prepared is None:
            self.prepare()
        from .lab import Lab
        from .runtimes import start
        self._mark("start-server")
        self.lab = Lab(self.run_dir / "lab", self.java_path)
        boot = time.monotonic()
        self.launched = start(
            self.lab, self.prepared["manifest"], mode="console", java=self.java_path,
            ready_timeout=self.ready_timeout, java_runtimes=self.runtimes_map, fast=self.fast,
        )
        self.startup_seconds = round(time.monotonic() - boot, 2)
        self.console = ServerConsole(self.lab, self.launched["capture"])
        self._check_display()
        self._mark("launch-client")
        self.client = self.lab.launch_client(
            self.client_config["argv"], self.client_config["cwd"], timeout=self.launch_timeout
        )
        self._mark("client-ready")
        self.client.wait_for(
            "client.state", lambda s: s.get("overlay") == "" and s.get("screen") != "",
            timeout=self.ready_timeout,
        )
        self._mark("client-connect")
        self.client.call("client.connect", host="127.0.0.1", port=self.port)
        self.state = self.client.wait_for("client.state", lambda s: s.get("connected"), timeout=self.connect_timeout)
        self._mark("connected")
        return self.state

    def _require_client(self):
        if self.client is None:
            raise LabError("RIG_NOT_STARTED", "Real client has not been launched; call start() first")
        return self.client

    def command(self, command, expect=None, timeout=30):
        if self.console is None:
            raise LabError("RIG_NOT_STARTED", "Server console is not available; call start() first")
        self._mark("command")
        ok, output = self.console.run(command, expect, timeout)
        if not ok:
            raise LabError("COMMAND_TIMEOUT", f"Console command did not match /{expect}/ within {timeout}s: {command}",
                           {"command": command, "expect": expect, "output": output[-1200:]})
        return output

    def player_command(self, command, timeout=30):
        client = self._require_client()
        self._mark("player-command")
        return client.call("player.command", command=str(command).lstrip("/"))

    def wait_for_frames(self, count=3, timeout=60):
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 600:
            raise ValueError("frames must be 0..600")
        client = self._require_client()
        state = client.call("client.state")
        target = int(state.get("renderedFrames", 0)) + count
        if count == 0:
            return state
        self._mark("wait-frames")
        return client.wait_for(
            "client.state",
            lambda s: s.get("overlay", "") == "" and int(s.get("renderedFrames", 0)) >= target,
            timeout=timeout,
        )

    def wait_for(self, method, predicate, timeout=30, interval=.1, **params):
        return self._require_client().wait_for(method, predicate, timeout=timeout, interval=interval, **params)

    def capture(self, destination, *, filename=None, blank_check=True):
        client = self._require_client()
        destination = Path(destination).resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        name = filename or f"enswright-{int(time.time() * 1000)}.png"
        self._mark("screenshot")
        shot = client.call("client.screenshot", filename=name)
        source = Path(shot["path"])
        if not source.is_file():
            raise LabError("SCREENSHOT_MISSING", f"Client reported a screenshot that does not exist: {source}")
        shutil.copy2(source, destination)
        self._mark("verify-screenshot")
        info = inspect_screenshot(destination, check_blank=blank_check)
        info.update(path=str(destination), source=str(source), renderedFrames=client.call("client.state").get("renderedFrames"))
        self.last_screenshot = info
        if blank_check and info.get("blank"):
            raise LabError("SCREENSHOT_BLANK", "Captured framebuffer is blank/black", info)
        return info

    def close(self):
        if self.closed:
            return
        self.closed = True
        errors = []
        if self.console is not None and self.lab is not None:
            try:
                self.lab.profiler.call("process.stop", capture=self.console.capture)
            except Exception as error:
                errors.append(f"server-stop: {error}")
        client, lab = self.client, self.lab
        self.client, self.console, self.lab = None, None, None
        if client is not None:
            try:
                client.close()
            except Exception as error:
                errors.append(f"client-close: {error}")
        if lab is not None:
            try:
                lab.close()
            except Exception as error:
                errors.append(f"lab-close: {error}")
        self.close_errors = errors
        if errors:
            raise LabError("CLEANUP_FAILED", "Owned client/server resources did not close cleanly", errors)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def inspect_screenshot(path, *, check_blank=True):
    """Validate PNG bytes and, when Pillow is available, detect black/uniform frames."""
    path = Path(path)
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise LabError("SCREENSHOT_INVALID", f"Not a PNG file: {path}", {"path": str(path)})
    info = {"path": str(path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "pillow": False, "blank": None}
    try:
        from PIL import Image
    except ImportError:
        if check_blank:
            info["pillow_note"] = "Pillow is not installed; blank/black detection skipped (pip install Pillow)"
        return info
    info["pillow"] = True
    try:
        with Image.open(path) as image:
            if image.format != "PNG":
                raise LabError("SCREENSHOT_INVALID", f"Expected PNG data, found {image.format}", {"path": str(path)})
            rgb = image.convert("RGB")
            width, height = rgb.size
            black = all(high == 0 for _, high in rgb.getextrema())
            colors = rgb.getcolors(maxcolors=min(width * height, 262144))
            if colors is None:
                info.update(width=width, height=height, unique_colors=None, dominant_ratio=None,
                            black=black, uniform=False, blank=black)
                return info
            unique = len(colors)
            dominant = max(count for count, _ in colors) / float(width * height)
            uniform = dominant >= 0.999
            info.update(width=width, height=height, unique_colors=unique, dominant_ratio=round(dominant, 6),
                        black=black, uniform=uniform, blank=black or uniform)
    except LabError:
        raise
    except Exception as error:
        raise LabError("SCREENSHOT_INVALID", f"Unreadable PNG: {error}", {"path": str(path)}) from error
    return info


def parse_camera_spec(spec):
    """Parse `--camera x,y,z[,yaw[,pitch]][=baseline.png]` into a dict."""
    if isinstance(spec, dict):
        parts = spec
        baseline = parts.get("baseline")
        coords = [parts.get("x"), parts.get("y"), parts.get("z"), parts.get("yaw", 0), parts.get("pitch", 0)]
    else:
        text = str(spec).strip()
        baseline = None
        if "=" in text:
            text, _, baseline = text.partition("=")
            baseline = baseline.strip() or None
        raw = [p.strip() for p in text.split(",") if p.strip() != ""]
        if not 3 <= len(raw) <= 5:
            raise ValueError(f"--camera must be x,y,z[,yaw[,pitch]], got: {spec!r}")
        coords = raw + [0] * (5 - len(raw))
    try:
        values = [float(c) for c in coords]
    except (TypeError, ValueError):
        raise ValueError(f"--camera coordinates must be numeric: {spec!r}")
    return {"x": values[0], "y": values[1], "z": values[2], "yaw": values[3], "pitch": values[4],
            "baseline": baseline}


def _fmt_num(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def _compare(screenshot, baseline, *, threshold, pixel_threshold, diff_path):
    from .visual import compare_images
    return compare_images(baseline, screenshot, threshold=pixel_threshold,
                          max_changed_ratio=threshold, output=diff_path or None)


def _assemble_video(frame_paths, destination, fps=10):
    """GIF via Pillow; MP4 via ffmpeg when available, GIF fallback otherwise."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    frames = [Path(p) for p in frame_paths if Path(p).is_file()]
    if not frames:
        raise LabError("VIDEO_NO_FRAMES", "No frames were captured for video output")
    if destination.suffix.lower() == ".mp4":
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            pattern = str(frames[0].parent / "frame-%05d.png")
            cmd = [ffmpeg, "-y", "-framerate", str(fps), "-i", pattern, "-c:v", "libx264",
                   "-pix_fmt", "yuv420p", str(destination)]
            import subprocess
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode == 0 and destination.is_file():
                return {"path": str(destination), "format": "mp4", "frames": len(frames), "fps": fps}
            gif_path = destination.with_suffix(".gif")
            return _write_gif(frames, gif_path, fps, note=f"ffmpeg failed, fell back to GIF: {proc.stderr[-400:]}")
    return _write_gif(frames, destination, fps)


def _write_gif(frames, destination, fps, note=None):
    from PIL import Image
    images = []
    for path in frames:
        with Image.open(path) as im:
            images.append(im.convert("RGB").copy())
    duration_ms = int(1000 / max(1, fps))
    images[0].save(destination, save_all=True, append_images=images[1:], duration=duration_ms, loop=0)
    result = {"path": str(destination), "format": "gif", "frames": len(frames), "fps": fps}
    if note:
        result["note"] = note
    return result


def capture_video_frames(rig, directory, *, fps=10, duration=5, frames_wait=1):
    """Poll `rig.capture` for `duration` seconds at roughly `fps`, returning frame paths."""
    if isinstance(fps, bool) or not isinstance(fps, (int, float)) or not 1 <= fps <= 30:
        raise ValueError("video fps must be 1..30")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not (0 < duration <= 120):
        raise ValueError("video duration must be 0..120 seconds")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + duration
    interval = 1.0 / fps
    paths = []
    index = 0
    while time.monotonic() < deadline:
        tick = time.monotonic()
        target = directory / f"frame-{index:05d}.png"
        rig.capture(target, filename=f"video-{index:05d}.png", blank_check=False)
        paths.append(target)
        index += 1
        if frames_wait:
            try:
                rig.wait_for_frames(frames_wait, timeout=10)
            except Exception:
                pass
        remaining = tick + interval - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
    return paths


def _normalize_commands(commands):
    output = []
    for raw in commands or ():
        if isinstance(raw, str):
            output.append({"command": raw})
        elif isinstance(raw, dict) and isinstance(raw.get("command"), str):
            output.append(dict(raw))
        else:
            raise ValueError("Commands must be strings or {'command': ...} dicts")
    return output


def run_shot(plugins=(), *, mods=(), family="paper", version="1.21.4", cache=None, out=".enswright/shot.png",
             run_dir=None, root=".enswright", accept_eula=False, fast=True, memory="2G", commands=(),
             player_commands=(), username="EnsWrightTest", width=1280, height=720, bridge_jar=None,
             fabric_api=None, frames=3, frame_timeout=60, ready_timeout=240, keep_open=False, java=None,
             studio_root=None, assets="visual", server_options=None, cameras=(), baseline=None,
             threshold=0.02, pixel_threshold=16, diff=None, video=None, video_fps=10, video_duration=5):
    """Run one real server + real Fabric client capture. Always writes a JSON report next to `out`."""
    if isinstance(frames, bool) or not isinstance(frames, int) or not 0 <= frames <= 600:
        raise ValueError("frames must be 0..600")
    destination = Path(out).resolve()
    report_path = destination.with_suffix(".json")
    root_dir = Path(root).resolve()
    if run_dir is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        run_dir = root_dir / f"shot-{stamp}-{uuid.uuid4().hex[:6]}"
    run_dir = Path(run_dir).resolve()
    console_commands = _normalize_commands(commands)
    player_commands = [str(c).lstrip("/") for c in (player_commands or ())]
    report = {
        "schema": "enswright.shot/v1",
        "passed": False,
        "family": family,
        "version": str(version),
        "out": str(destination),
        "report": str(report_path),
        "run_dir": str(run_dir),
        "stage": "init",
        "stages": [],
        "commands": [],
        "limits": [
            "One framebuffer capture proves this client rendered and returned a PNG for this run; plugin behaviour is not graded without a baseline",
            "The local client bridge connects only to loopback offline lab servers",
        ],
    }
    rig = None
    interrupted = None
    started = time.monotonic()
    try:
        rig = RealClientRig(
            plugins=plugins, mods=mods, family=family, version=version, cache=cache, run_dir=run_dir,
            accept_eula=accept_eula, fast=fast, memory=memory, width=width, height=height, username=username,
            java=java, bridge_jar=bridge_jar, fabric_api=fabric_api, assets=assets,
            ready_timeout=ready_timeout, server_options=server_options,
        )
        rig.prepare()
        report.update(family=rig.family, version=rig.version, cache=str(rig.cache),
                      prepare_seconds=getattr(rig, "prepare_seconds", None),
                      client_prepare_seconds=getattr(rig, "client_prepare_seconds", None))
        rig.start()
        report["server"] = {
            "port": rig.prepared["runtime"]["port"],
            "ready": bool(rig.launched.get("ready")),
            "build": rig.prepared["runtime"]["artifact"].get("build"),
            "session": rig.launched.get("session"),
            "prepare_seconds": rig.prepare_seconds,
            "startup_seconds": rig.startup_seconds,
        }
        report["client"] = {
            "username": username,
            "width": width,
            "height": height,
            "cwd": rig.client_config.get("cwd"),
            "bridge": rig.client_config.get("bridge"),
            "fabric_api": rig.client_config.get("fabric_api"),
            "state": getattr(rig, "state", None),
        }
        for spec in console_commands:
            entry = {"scope": "console", **spec, "ok": False}
            report["commands"].append(entry)
            output = rig.command(spec["command"], spec.get("expect"), spec.get("timeout", 30))
            entry.update(ok=True, output=output[-600:])
        for command in player_commands:
            entry = {"scope": "player", "command": command, "ok": False}
            report["commands"].append(entry)
            rig.player_command(command)
            entry["ok"] = True
        report["stage"] = "wait-frames" if hasattr(rig, "_mark") else report.get("stage", "wait-frames")
        state = rig.wait_for_frames(frames, timeout=frame_timeout)
        report["client"].update(
            renderedFrames=state.get("renderedFrames"),
            screen=state.get("screen"),
            title=state.get("title"),
            overlay=state.get("overlay"),
        )
        camera_specs = [parse_camera_spec(c) for c in (cameras or ())]
        shots = []
        if camera_specs:
            for index, spec in enumerate(camera_specs):
                rig.player_command(
                    f"tp {_fmt_num(spec['x'])} {_fmt_num(spec['y'])} {_fmt_num(spec['z'])}")
                try:
                    rig.client.call("player.look", yaw=spec["yaw"], pitch=spec["pitch"])
                except Exception:
                    pass
                rig.wait_for_frames(2, timeout=frame_timeout)
                dest = destination if index == 0 else destination.with_name(
                    f"{destination.stem}-camera{index}{destination.suffix or '.png'}")
                info = rig.capture(dest)
                entry = {"camera": spec, "screenshot": info, "passed": True}
                chosen_baseline = spec.get("baseline") or baseline
                if chosen_baseline:
                    diff_path = None
                    if diff:
                        diff_path = Path(diff).resolve() if index == 0 else Path(diff).with_name(
                            f"{Path(diff).stem}-camera{index}{Path(diff).suffix or '.png'}")
                    elif index:
                        diff_path = dest.with_name(f"{dest.stem}-diff.png")
                    comparison = _compare(dest, chosen_baseline, threshold=threshold,
                                          pixel_threshold=pixel_threshold, diff_path=diff_path)
                    entry["comparison"] = comparison
                    entry["passed"] = bool(comparison.get("passed", comparison.get("ok", False)))
                shots.append(entry)
            report["screenshots"] = shots
            report["screenshot"] = shots[0]["screenshot"]
            report["passed"] = all(s["passed"] for s in shots)
        else:
            report["screenshot"] = rig.capture(destination)
            report["passed"] = True
            if baseline:
                comparison = _compare(destination, baseline, threshold=threshold,
                                      pixel_threshold=pixel_threshold,
                                      diff_path=Path(diff).resolve() if diff else None)
                report["comparison"] = comparison
                report["passed"] = bool(comparison.get("passed", comparison.get("ok", False)))
        if video:
            frames_dir = run_dir / "video-frames"
            frame_paths = capture_video_frames(rig, frames_dir, fps=video_fps, duration=video_duration)
            video_info = _assemble_video(frame_paths, Path(video).resolve(), fps=video_fps)
            video_info["frames_dir"] = str(frames_dir)
            report["video"] = video_info
            report["passed"] = bool(report["passed"] and video_info.get("path"))
        report["stage"] = "done"
    except KeyboardInterrupt as error:
        interrupted = error
        report["error"] = {"type": "KeyboardInterrupt", "message": "Interrupted"}
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)}
        if isinstance(error, LabError):
            report["error"]["code"] = error.code
            if error.details is not None:
                report["error"]["details"] = error.details
    finally:
        report["duration_seconds"] = round(time.monotonic() - started, 2)
        if rig is not None:
            if report.get("passed"):
                report["stage"] = "done"
            elif getattr(rig, "stage", None):
                report["stage"] = rig.stage
            report["stages"] = list(getattr(rig, "stages", []))
            if getattr(rig, "last_screenshot", None) is not None and "screenshot" not in report:
                report["screenshot"] = rig.last_screenshot
            if keep_open and report["passed"]:
                report["kept_open"] = True
                atexit.register(rig.close)
            else:
                try:
                    rig.close()
                except Exception as error:
                    report["close_error"] = str(error)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        from .telemetry_bus import StudioBus
        bus_root = Path(studio_root) if studio_root else root_dir
        StudioBus(bus_root).save_run(
            f"shot-{run_dir.name}",
            {
                "kind": "shot",
                "title": f"Shot {report.get('family', family)} {version}",
                "status": "passed" if report["passed"] else "failed",
                "duration_ms": round(report["duration_seconds"] * 1000, 1),
                "screenshot": report.get("screenshot"),
                "commands": report["commands"],
                "summary": {"family": report.get("family", family), "version": str(version),
                            "stage": report.get("stage"),
                            "renderedFrames": (report.get("client") or {}).get("renderedFrames")},
            },
        )
    except (OSError, ValueError):
        pass
    if interrupted is not None:
        raise interrupted
    return report
