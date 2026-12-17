"""Live frame capture for EnsWright Studio.

Captures PNG frames from a *client session* (any object with a
``call(method, **params)`` method, e.g. ``RealClientRig.client`` from
:mod:`enswright.shot`) into ``<root>/live/<run_id>/frames/`` and announces
each frame on the Studio bus as a ``live.frame`` event so the web panel can
follow along over SSE.

The poller is deliberately forgiving: a failing capture is logged (and
counted) instead of killing the thread, and ``stop()`` guarantees no further
captures happen afterwards.
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

MAX_FPS = 10.0
DEFAULT_FPS = 2.0


def _coerce_fps(fps) -> float:
    try:
        value = float(DEFAULT_FPS if fps is None else fps)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"fps must be a number, got {fps!r}") from exc
    if value <= 0:
        raise ValueError("fps must be > 0")
    return min(value, MAX_FPS)


def _validate_run_id(run_id) -> str:
    run_id = "" if run_id is None else str(run_id)
    if not run_id or run_id in (".", "..") or "/" in run_id or "\\" in run_id or "\x00" in run_id:
        raise ValueError(f"Invalid run_id: {run_id!r}")
    return run_id


class _Poller:
    def __init__(self, service, client_session, run_id, fps, label):
        self.service = service
        self.client = client_session
        self.run_id = run_id
        self.fps = fps
        self.label = label
        self.stop_event = threading.Event()
        self.thread = threading.Thread(
            target=self._run, name=f"enswright-live-{run_id}", daemon=True
        )
        self.captures = 0
        self.errors = 0
        self.last_error = None
        self.last_frame = None

    def _run(self):
        interval = 1.0 / self.fps
        while not self.stop_event.is_set():
            try:
                frame = self.service.capture_once(self.client, self.run_id, self.label)
                self.captures += 1
                self.last_frame = frame
                self.last_error = None
            except Exception as exc:  # poller must survive transient client errors
                self.errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("live poller capture failed for run %s: %s", self.run_id, exc)
            # wait() returns True when stopped -> loop condition exits, no fetch after stop
            self.stop_event.wait(interval)

    def start(self):
        self.thread.start()
        return self

    def stop(self, timeout=5.0):
        self.stop_event.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=timeout)


class LiveCaptureService:
    """Synchronous capture, a per-run polling capture, and guarded frame access."""

    def __init__(self, bus=None, root=None, **kwargs):
        # Flexible construction: LiveCaptureService(bus, root),
        # LiveCaptureService(bus=..., root=...), LiveCaptureService(root, bus)
        # (positional swap), or LiveCaptureService(bus) deriving root from bus.root.
        if "client" in kwargs and bus is None:
            bus = kwargs.pop("client")
        if bus is not None and root is not None and hasattr(root, "emit") and not hasattr(bus, "emit"):
            bus, root = root, bus
        if bus is None:
            raise ValueError("LiveCaptureService requires a StudioBus")
        self.bus = bus
        self.root = Path(root).resolve() if root is not None else Path(bus.root).resolve()
        self._lock = threading.RLock()
        self._clients: dict[str, object] = {}
        self._pollers: dict[str, _Poller] = {}
        self._counter = 0

    # -- paths -------------------------------------------------------------

    def frames_dir(self, run_id) -> Path:
        return (self.root / "live" / _validate_run_id(run_id) / "frames").resolve()

    def _relative(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def frame_path(self, run_id, name) -> Path:
        """Resolve a frame file with a traversal guard (resolve + is_relative_to)."""
        base = self.frames_dir(run_id)
        raw = "" if name is None else str(name)
        if not raw or "\x00" in raw:
            raise ValueError(f"Invalid frame name: {name!r}")
        target = (base / raw).resolve()
        if not target.is_relative_to(base) or target == base:
            raise ValueError(f"Frame path escapes frames directory: {name!r}")
        if not target.is_file():
            raise FileNotFoundError(f"Frame not found: {name!r}")
        return target

    def list_frames(self, run_id) -> list[dict]:
        directory = self.frames_dir(run_id)
        if not directory.is_dir():
            return []
        frames = []
        for path in sorted(directory.glob("*.png"), key=lambda p: p.name):
            if not path.is_file():
                continue
            stat = path.stat()
            frames.append({
                "name": path.name,
                "run_id": _validate_run_id(run_id),
                "path": self._relative(path),
                "url": f"/api/live/frame/{_validate_run_id(run_id)}/{path.name}",
                "ts_ms": int(stat.st_mtime * 1000),
                "bytes": stat.st_size,
            })
        return frames

    # -- client registry -----------------------------------------------------

    def register_client(self, run_id, client_session) -> None:
        run_id = _validate_run_id(run_id)
        if client_session is None:
            raise ValueError("client_session is required")
        with self._lock:
            self._clients[run_id] = client_session

    def unregister_client(self, run_id) -> bool:
        with self._lock:
            return self._clients.pop(_validate_run_id(run_id), None) is not None

    def get_client(self, run_id):
        with self._lock:
            client = self._clients.get(_validate_run_id(run_id))
            if client is not None:
                return client
            poller = self._pollers.get(_validate_run_id(run_id))
            return poller.client if poller is not None else None

    def client_for(self, run_id):
        return self.get_client(run_id)

    # -- capture -------------------------------------------------------------

    def capture_once(self, client_session=None, run_id=None, label=None, **kwargs) -> dict:
        client = client_session or kwargs.get("client") or kwargs.get("session")
        run_id = _validate_run_id(run_id if run_id is not None else kwargs.get("run"))
        if client is None:
            raise ValueError("capture_once requires a client session (call client.call first)")
        label = "" if label is None else str(label)

        with self._lock:
            self._counter += 1
            seq = self._counter
        ts_ms = int(time.time() * 1000)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(ts_ms / 1000))
        name = f"{stamp}-{ts_ms}-{seq:06d}.png"

        directory = self.frames_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / name

        result = client.call("client.screenshot", filename=name)
        if isinstance(result, (bytes, bytearray)):
            destination.write_bytes(bytes(result))
        else:
            raw_path = result.get("path") if isinstance(result, dict) else result
            if raw_path is None:
                raise ValueError(f"client.screenshot returned no path: {result!r}")
            source = Path(raw_path)
            if not source.is_file():
                raise FileNotFoundError(f"Screenshot source does not exist: {source}")
            shutil.copy2(source, destination)

        frame = {
            "name": name,
            "run_id": run_id,
            "label": label,
            "ts_ms": ts_ms,
            "ts": ts_ms / 1000.0,
            "path": self._relative(destination),
            "url": f"/api/live/frame/{run_id}/{name}",
            "bytes": destination.stat().st_size,
        }
        self.bus.emit("live.frame", dict(frame), run_id=run_id)
        return frame

    def request_capture(self, client_session=None, run_id=None, label=None, **kwargs) -> dict:
        """Emit ``live.capture.request`` and, when a client is available, capture now."""
        client = client_session or kwargs.get("client") or kwargs.get("session")
        run_id = _validate_run_id(run_id if run_id is not None else kwargs.get("run"))
        label = "" if label is None else str(label)
        request = {"run_id": run_id, "label": label, "ts_ms": int(time.time() * 1000)}
        event = self.bus.emit("live.capture.request", dict(request), run_id=run_id)
        request["seq"] = event.get("seq")
        if client is None:
            client = self.get_client(run_id)
        if client is not None:
            request["frame"] = self.capture_once(client, run_id, label)
            request["ok"] = True
        else:
            request["ok"] = False
            request["error"] = "No live client registered for this run"
        return request

    # -- poller --------------------------------------------------------------

    def start(self, client_session=None, run_id=None, fps=DEFAULT_FPS, label="live", **kwargs) -> dict:
        client = client_session or kwargs.get("client") or kwargs.get("session")
        run_id = _validate_run_id(run_id if run_id is not None else kwargs.get("run"))
        if client is None:
            raise ValueError("start requires a client session")
        fps = _coerce_fps(fps if fps is not None else kwargs.get("rate"))
        label = "" if label is None else str(label)
        with self._lock:
            existing = self._pollers.get(run_id)
            if existing is not None and existing.thread.is_alive():
                raise RuntimeError(f"Live poller already running for run {run_id!r}")
            self._clients[run_id] = client
            poller = _Poller(self, client, run_id, fps, label)
            self._pollers[run_id] = poller
        poller.start()
        return self.status(run_id)

    # aliases that read naturally at call sites
    start_poller = start

    def stop(self, run_id=None, **kwargs) -> bool:
        if run_id is None:
            run_id = kwargs.get("run")
        with self._lock:
            if run_id is None:
                pollers = list(self._pollers.values())
                self._pollers.clear()
            else:
                poller = self._pollers.pop(_validate_run_id(run_id), None)
                pollers = [poller] if poller is not None else []
        for poller in pollers:
            poller.stop()
        return bool(pollers)

    stop_poller = stop

    def stop_all(self) -> None:
        self.stop()

    def is_polling(self, run_id) -> bool:
        with self._lock:
            poller = self._pollers.get(_validate_run_id(run_id))
            return bool(poller is not None and poller.thread.is_alive())

    def status(self, run_id=None) -> dict:
        if run_id is not None:
            run_id = _validate_run_id(run_id)
            with self._lock:
                poller = self._pollers.get(run_id)
                has_client = run_id in self._clients or poller is not None
            result = {
                "run_id": run_id,
                "running": bool(poller is not None and poller.thread.is_alive()),
                "polling": bool(poller is not None and poller.thread.is_alive()),
                "has_client": has_client,
                "fps": poller.fps if poller else None,
                "frames": len(self.list_frames(run_id)),
            }
            if poller is not None:
                result.update({
                    "captures": poller.captures,
                    "errors": poller.errors,
                    "last_error": poller.last_error,
                    "last_frame": poller.last_frame,
                })
            return result
        with self._lock:
            run_ids = sorted(set(self._clients) | set(self._pollers))
        return {"pollers": [self.status(rid) for rid in run_ids], "running": any(self.is_polling(r) for r in run_ids)}

    def close(self) -> None:
        self.stop()
