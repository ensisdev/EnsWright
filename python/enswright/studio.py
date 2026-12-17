"""EnsWright Studio — local live web panel with SSE agent stream, 3D viewer, matrix & audit UI."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit
from .live import LiveCaptureService
from .profiler_store import ProfileStore
from .runtimes import FAMILIES
from .server_ctl import list_servers
from .telemetry_bus import StudioBus


def _allowed_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"127.0.0.1", "localhost"}


class StudioServer:
    def __init__(self, root: str | Path = ".enswright", port: int = 4173, host: str = "127.0.0.1"):
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("EnsWright Studio binds strictly to loopback (127.0.0.1)")
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.bus = StudioBus(self.root)
        self.profile_store = ProfileStore(self.root / "profiler")
        self.live_service = LiveCaptureService(self.bus, self.root)
        # Simple registry of live client sessions keyed by run_id. Callers
        # (e.g. a shot rig) register here or via live_service.register_client().
        self.live_clients: dict[str, object] = {}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _origin_ok(self) -> bool:
                host_hdr = (self.headers.get("Host") or "").strip()
                if host_hdr and host_hdr not in _allowed_hosts(owner.port):
                    return False
                origin = self.headers.get("Origin")
                if origin is not None:
                    allowed_origins = {f"http://127.0.0.1:{owner.port}", f"http://localhost:{owner.port}"}
                    if origin not in allowed_origins:
                        return False
                return True

            def _respond(self, status: int, payload, content_type: str = "application/json"):
                if isinstance(payload, bytes):
                    data = payload
                elif isinstance(payload, str):
                    data = payload.encode("utf-8")
                else:
                    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                self.send_response(status)
                if content_type.startswith("text/") or content_type == "application/json":
                    self.send_header("Content-Type", f"{content_type}; charset=utf-8")
                else:
                    self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'",
                )
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def do_GET(self):
                if not self._origin_ok():
                    self._respond(403, {"error": "Forbidden host/origin"})
                    return
                parsed = urlsplit(self.path)
                path = parsed.path
                try:
                    studio_dist = (Path(__file__).parent / "assets" / "studio-dist").resolve()
                    if path == "/":
                        dist_index = studio_dist / "index.html"
                        html = dist_index.read_text(encoding="utf-8") if dist_index.is_file() else (Path(__file__).parent / "assets" / "studio.html").read_text(encoding="utf-8")
                        self._respond(200, html, "text/html")
                        return
                    if not path.startswith("/api/") and studio_dist.is_dir():
                        rel = unquote(path).lstrip("/")
                        cand = (studio_dist / rel).resolve()
                        if cand.is_relative_to(studio_dist) and cand.is_file():
                            ctype, _ = mimetypes.guess_type(str(cand))
                            self._respond(200, cand.read_bytes(), ctype or "application/octet-stream")
                            return
                    if path == "/api/overview":
                        runs = owner.bus.list_runs(limit=100)
                        scenes = owner.bus.list_scenes3d(limit=50)
                        events = owner.bus.read_events(after_seq=0, limit=50)
                        self._respond(200, {
                            "name": "EnsWright Studio",
                            "version": "1.0.0",
                            "root": str(owner.root),
                            "families": sorted(FAMILIES.keys()),
                            "servers": list_servers(owner.root),
                            "runs": runs,
                            "scenes3d": scenes,
                            "recent_events": events,
                            "counts": {
                                "runs": len(runs),
                                "passed": sum(1 for r in runs if r.get("status") == "passed"),
                                "failed": sum(1 for r in runs if r.get("status") == "failed"),
                                "scenes3d": len(scenes),
                            },
                        })
                        return
                    if path == "/api/runs":
                        self._respond(200, {"runs": owner.bus.list_runs(limit=200)})
                        return
                    if path.startswith("/api/runs/"):
                        ident = unquote(path[len("/api/runs/"):])
                        self._respond(200, owner.bus.get_run(ident))
                        return
                    if path == "/api/scenes3d":
                        self._respond(200, {"scenes": owner.bus.list_scenes3d(limit=100)})
                        return
                    if path.startswith("/api/scenes3d/"):
                        ident = unquote(path[len("/api/scenes3d/"):])
                        self._respond(200, owner.bus.get_scene3d(ident))
                        return
                    if path == "/api/events":
                        qs = parse_qs(parsed.query)
                        after = int(qs.get("after", ["0"])[0])
                        self._respond(200, {"events": owner.bus.read_events(after_seq=after, limit=500)})
                        return
                    if path == "/api/events/stream":
                        qs = parse_qs(parsed.query)
                        after = int(qs.get("after", ["0"])[0])
                        once = qs.get("once", ["0"])[0] == "1"
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Connection", "keep-alive")
                        self.end_headers()
                        for ev in owner.bus.read_events(after_seq=after, limit=100):
                            after = max(after, int(ev.get("seq", 0)))
                            msg = f"id: {ev['seq']}\nevent: message\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                            self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                        if once:
                            self.close_connection = True
                            return
                        ticks = 0
                        while not owner.closed and ticks < 120:
                            events = owner.bus.read_events(after_seq=after, limit=100)
                            for ev in events:
                                after = max(after, int(ev.get("seq", 0)))
                                msg = f"id: {ev['seq']}\nevent: message\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                                self.wfile.write(msg.encode("utf-8"))
                            if not events and ticks % 10 == 0:
                                self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            time.sleep(0.5)
                            ticks += 1
                        return
                    if path.startswith("/api/mc-texture/"):
                        from .blockdisplay_engine import get_mc_texture_png
                        from .fastboot import default_cache
                        mat_name = unquote(path[len("/api/mc-texture/"):]).removesuffix(".png")
                        png_bytes = get_mc_texture_png(mat_name, default_cache())
                        self._respond(200, png_bytes, "image/png")
                        return
                    if path == "/api/live/frames":
                        qs = parse_qs(parsed.query)
                        run_id = qs.get("run_id", [None])[0]
                        if not run_id:
                            self._respond(400, {"error": "run_id query parameter is required"})
                            return
                        frames = owner.live_service.list_frames(unquote(run_id))
                        self._respond(200, {"run_id": run_id, "frames": frames, "count": len(frames)})
                        return
                    if path == "/api/live/status":
                        qs = parse_qs(parsed.query)
                        run_id = qs.get("run_id", [None])[0]
                        self._respond(200, owner.live_service.status(unquote(run_id) if run_id else None))
                        return
                    if path.startswith("/api/live/frame/"):
                        parts = path[len("/api/live/frame/"):].split("/")
                        if len(parts) != 2:
                            self._respond(404, {"error": "Frame not found"})
                            return
                        try:
                            target = owner.live_service.frame_path(unquote(parts[0]), unquote(parts[1]))
                        except (ValueError, FileNotFoundError):
                            self._respond(404, {"error": "Frame not found"})
                            return
                        self._respond(200, target.read_bytes(), "image/png")
                        return
                    if path.startswith("/api/artifacts/"):
                        rel = unquote(path[len("/api/artifacts/"):]).lstrip("/")
                        target = (owner.root / rel).resolve()
                        if not target.is_relative_to(owner.root) or not target.is_file():
                            self._respond(404, {"error": "Artifact not found"})
                            return
                        ctype, _ = mimetypes.guess_type(str(target))
                        self._respond(200, target.read_bytes(), ctype or "application/octet-stream")
                        return
                    if path == "/api/profiles":
                        self._respond(200, owner.profile_store.list())
                        return
                    if path == "/api/profiles/spark":
                        runs = [r for r in owner.bus.list_runs(limit=200) if r.get("kind") == "profile"]
                        self._respond(200, {"profiles": runs})
                        return
                    if path == "/api/traces":
                        runs = [r for r in owner.bus.list_runs(limit=200) if r.get("kind") == "trace"]
                        self._respond(200, {"traces": runs})
                        return
                    if path.startswith("/api/profile/"):
                        ident = unquote(path[len("/api/profile/"):])
                        self._respond(200, owner.profile_store.get(ident))
                        return
                    self._respond(404, {"error": "Unknown endpoint"})
                except KeyError as exc:
                    self._respond(404, {"error": str(exc)})
                except (ValueError, OSError) as exc:
                    self._respond(400, {"error": str(exc)})

            def do_POST(self):
                if not self._origin_ok():
                    self._respond(403, {"error": "Forbidden host/origin"})
                    return
                parsed = urlsplit(self.path)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= 8 * 1024 * 1024:
                        self._respond(413, {"error": "Payload too large"})
                        return
                    body = json.loads(self.rfile.read(size).decode("utf-8") or "{}")
                    if parsed.path == "/api/actions/lint":
                        from .content import lint
                        res = lint(body["path"], version=body.get("version"), family=body.get("family"))
                        owner.bus.save_run(None, {"kind": "lint", "title": f"Lint {Path(body['path']).name}", "status": "passed" if res.get("passed") else "failed", "summary": res.get("counts", {}), "lint": [res]})
                        self._respond(200, res)
                        return
                    if parsed.path == "/api/actions/live-capture":
                        run_id = body.get("run_id")
                        if not run_id or not isinstance(run_id, str):
                            self._respond(400, {"error": "run_id is required"})
                            return
                        label = str(body.get("label") or "")
                        client = owner.live_clients.get(run_id)
                        if client is None:
                            try:
                                client = owner.live_service.get_client(run_id)
                            except ValueError as exc:
                                self._respond(400, {"error": str(exc)})
                                return
                        if client is None:
                            owner.bus.emit("live.capture.request", {"run_id": run_id, "label": label}, run_id=run_id, level="error")
                            self._respond(409, {"error": f"No live client registered for run {run_id!r}; start a shot rig / live poller first"})
                            return
                        result = owner.live_service.request_capture(client, run_id, label)
                        self._respond(200, {"ok": True, "run_id": run_id, "frame": result.get("frame"), "request": result})
                        return
                    if parsed.path == "/api/actions/preview3d":
                        from .preview3d import render_preview
                        out_dir = owner.root / "studio" / "preview-renders" / f"live-{int(time.time() * 1000)}"
                        res = render_preview(body["source"], out=out_dir, render_png=True, studio_root=owner.root, title=body.get("title"))
                        self._respond(200, res)
                        return
                    self._respond(404, {"error": "Unknown endpoint"})
                except Exception as exc:
                    self._respond(400, {"error": str(exc)})

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://{host}:{self.port}/"
        self.closed = False
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def register_live_client(self, run_id: str, client) -> None:
        self.live_clients[str(run_id)] = client
        self.live_service.register_client(run_id, client)

    def unregister_live_client(self, run_id: str) -> None:
        self.live_clients.pop(str(run_id), None)
        self.live_service.unregister_client(run_id)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.live_service.stop()
        except Exception:
            pass
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
